"""Service HTTP du moteur ipxbrowser_core (bibliothèque standard uniquement).

    python -m ipxbrowser_core.server

Vis-à-vis de l’IPX800V5, le service est en lecture seule (requêtes GET) tant que l’écriture n’est pas activée explicitement
(IPXBROWSER_ALLOW_WRITE=1 et IPXBROWSER_ACCESS_KEY). Variables d’environnement : SERVICE_HOST (0.0.0.0), SERVICE_PORT (8081),
IPXBROWSER_DATA_DIR (/app/data), IPX_ADDR, IPX_API_KEY, IPXBROWSER_ACCESS_KEY (clé d’accès au service, facultative sauf pour l’écriture),
IPXBROWSER_ALLOW_RAW (1 pour autoriser un export non anonymisé), IPXBROWSER_ALLOW_WRITE, IPXBROWSER_REFRESH_MIN_INTERVAL,
IPXBROWSER_CORS_ORIGIN, IPX_TIMEOUT, LOG_LEVEL. La clé API de l’IPX n’est jamais renvoyée ni journalisée.
"""
from __future__ import annotations

import hmac
import html
import json
import logging
import os
import re
import math
import shutil
import socket
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass, is_dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from . import __version__, build_config, compare, downloader, live, views
from .downloader import IpxError, build_url, export_config, get_retry, parse_extra
from .graph import Graph, GraphError
from .rawconfig import parse_lines

log = logging.getLogger("ipxbrowser")
NAME_RE = re.compile(r"^\w[\w. ()\-]{0,118}\.json$")        # lettres (accents compris), chiffres, espace, . _ - ( ) ; jamais de séparateur de chemin
MAX_JSON_BODY, MAX_UPLOAD = 64 * 1024, 30 * 1024 * 1024


@dataclass
class Settings:
    data_dir: str = "/app/data"
    host: str = "0.0.0.0"
    port: int = 8081
    ipx_addr: str = ""
    ipx_key: str = ""
    access_key: str = ""
    allow_raw: bool = False
    cors_origin: str = ""
    timeout: float = 20.0
    refresh_min_interval: float = 1.5
    allow_write: bool = False

    @classmethod
    def from_env(cls, env=os.environ) -> "Settings":
        return cls(data_dir=env.get("IPXBROWSER_DATA_DIR", "/app/data"), host=env.get("SERVICE_HOST", "0.0.0.0"),
                   port=int(env.get("SERVICE_PORT", "8081")), ipx_addr=env.get("IPX_ADDR", "").strip(),
                   ipx_key=env.get("IPX_API_KEY", "").strip(), access_key=env.get("IPXBROWSER_ACCESS_KEY", "").strip(),
                   allow_raw=env.get("IPXBROWSER_ALLOW_RAW", "") in ("1", "true", "yes"),
                   cors_origin=env.get("IPXBROWSER_CORS_ORIGIN", "").strip(), timeout=float(env.get("IPX_TIMEOUT", "20")),
                   refresh_min_interval=float(env.get("IPXBROWSER_REFRESH_MIN_INTERVAL", "1.5")),
                   allow_write=env.get("IPXBROWSER_ALLOW_WRITE", "") in ("1", "true", "yes"))


class ApiError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status, self.message = status, message


def jsonable(o):
    if is_dataclass(o) and not isinstance(o, type):
        return asdict(o)
    if isinstance(o, (set, tuple)):
        return list(o)
    raise TypeError("non sérialisable : %s" % type(o).__name__)


class Service:
    """État du service : configuration chargée, fichiers du dossier de données."""

    def __init__(self, settings: Settings):
        self.s = settings
        self.lock = threading.RLock()
        self.download_lock = threading.Lock()
        self.refresh_lock = threading.Lock()
        self.graph = Graph(settings.data_dir)
        self.write_lock = threading.Lock()
        self.last_write_t = 0.0
        self.last_refresh = None
        self.last_refresh_t = 0.0
        self.config = None
        self.file = ""
        self.loaded_at = 0.0
        self.load_seconds = 0.0
        self.configs_dir = os.path.join(settings.data_dir, "configs")
        try:
            os.makedirs(self.configs_dir, exist_ok=True)
        except PermissionError:
            raise SystemExit("Dossier de données non accessible en écriture : %s (bind mount : chown -R 1000:1000 data)" % self.configs_dir)

    # ---- fichiers
    def list_configs(self) -> list:
        out = []
        for n in os.listdir(self.configs_dir):
            p = os.path.join(self.configs_dir, n)
            if NAME_RE.match(n) and os.path.isfile(p):
                st = os.stat(p)
                out.append({"name": n, "size": st.st_size, "modified": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(st.st_mtime)),
                            "anonymized": bool(re.match(r"^(current_|copy_)?xxx_", n)), "current": n.startswith("current_"), "loaded": n == self.file, "_t": st.st_mtime})
        out.sort(key=lambda x: x["_t"], reverse=True)
        for x in out:
            del x["_t"]
        return out

    def unique_name(self, name: str) -> str:
        base, n = name[:-5], 1
        while os.path.exists(os.path.join(self.configs_dir, name)):
            n += 1
            name = "%s (%d).json" % (base, n)
        return name

    def existing(self, name: str) -> str:
        path = self.path_of(name)
        if not os.path.isfile(path):
            raise ApiError(404, "fichier introuvable : %s" % name)
        return path

    def rename(self, old: str, new: str) -> dict:
        src, dst = self.existing(old), self.path_of(new)
        if os.path.exists(dst):
            raise ApiError(409, "un fichier porte déjà ce nom : %s" % new)
        os.rename(src, dst)
        with self.lock:
            if self.file == old:
                self.file = new
        return {"renamed": new}

    def delete(self, names) -> dict:
        if not isinstance(names, list) or not names:
            raise ApiError(400, "liste de fichiers requise")
        paths = [self.existing(n) for n in names]
        if self.file in names:
            raise ApiError(409, "impossible de supprimer la configuration chargée : chargez-en une autre d’abord")
        for p in paths:
            os.remove(p)
        return {"deleted": names}

    def save_copy(self, name=None) -> dict:
        """Conserve une copie de la configuration (préfixe copy_), qui ne sera pas écrasée par les téléchargements."""
        name = name or self.file
        if not name:
            raise ApiError(409, "aucune configuration chargée")
        src = self.existing(name)
        dst = self.unique_name("copy_" + re.sub(r"^(?:copy_|current_|xxx_|Ipx_)+", "", name))
        shutil.copy2(src, self.path_of(dst))
        return {"saved": dst}

    def anonymize_file(self, name, mask_names=False) -> dict:
        """Crée un fichier anonymisé (préfixe xxx_) à partir d’un fichier existant, avec les règles de IpxBrowser."""
        src = self.existing(name)
        try:
            with open(src, encoding="utf-8") as f:
                lines = [json.loads(l) for l in f if l.strip()]
        except ValueError as e:
            raise ApiError(422, "fichier invalide : %s" % e)
        header = lines[0] if lines and "apiName" not in lines[0] else {}
        entries = [l for l in lines if "apiName" in l]
        counts = downloader.anonymize(entries, bool(mask_names))
        residual = downloader.residual_scan(entries)
        header = dict(header, anonymized=True)
        dst = self.unique_name("xxx_" + re.sub(r"^(?:copy_|current_|Ipx_|xxx_)+", "", name))
        tmp = self.path_of(dst) + ".tmp"
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            f.write("\n".join(json.dumps(x, ensure_ascii=False, separators=(",", ":")) for x in [header] + entries) + "\n")
        os.replace(tmp, self.path_of(dst))
        return {"file": dst, "maskedValues": sum(counts.values()), "residual": sum(residual.values()), "counts": dict(counts)}

    def compare(self, f1, f2) -> dict:
        raws = []
        for n in (f1, f2):
            try:
                with open(self.existing(n), encoding="utf-8") as f:
                    raws.append(parse_lines(f))
            except ValueError as e:
                raise ApiError(422, "fichier invalide (%s) : %s" % (n, e))
        return compare.compare_configs(raws[0], raws[1], f1, f2)

    def path_of(self, name: str) -> str:
        if not isinstance(name, str) or not NAME_RE.match(name):
            raise ApiError(400, "nom de fichier invalide (lettres, chiffres, espaces, . _ - ( ) et extension .json)")
        return os.path.join(self.configs_dir, name)

    def load(self, name=None) -> dict:
        if not name:
            files = self.list_configs()
            if not files:
                raise ApiError(404, "aucun fichier de configuration dans le dossier de données")
            name = files[0]["name"]
        path = self.path_of(name)
        if not os.path.isfile(path):
            raise ApiError(404, "fichier introuvable : %s" % name)
        t0 = time.time()
        try:
            with open(path, encoding="utf-8") as f:
                raw = parse_lines(f)
            cfg = build_config(raw)
        except ValueError as e:
            raise ApiError(422, "fichier invalide : %s" % e)
        with self.lock:
            self.config, self.file, self.loaded_at = cfg, name, time.time()
            self.load_seconds = round(time.time() - t0, 3)
            self.last_refresh, self.last_refresh_t = None, 0.0
        log.info("configuration chargée : %s (%.2f s)", name, time.time() - t0)
        return {"file": name, "firmware": cfg.header.get("ipxVersion", ""), "seconds": round(time.time() - t0, 3)}

    def require_config(self):
        if self.config is None:
            raise ApiError(409, "aucune configuration chargée (POST /api/load, /api/download ou /api/configs)")
        return self.config

    def save_upload(self, name: str, data: bytes, overwrite: bool) -> dict:
        path = self.path_of(name)
        if os.path.exists(path) and not overwrite:
            raise ApiError(409, "le fichier existe déjà (ajouter overwrite=1)")
        try:
            raw = parse_lines(data.decode("utf-8").splitlines())
            build_config(raw)
        except (ValueError, UnicodeDecodeError) as e:
            raise ApiError(422, "fichier invalide : %s" % e)
        tmp = path + ".tmp"
        with open(tmp, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
        return {"saved": name, "firmware": raw.firmware, "apis": len(raw.apis)}

    def download(self, opts: dict) -> dict:
        if not (self.s.ipx_addr and self.s.ipx_key):
            raise ApiError(409, "IPX non configuré (variables IPX_ADDR et IPX_API_KEY)")
        anonymize = opts.get("anonymize", True)
        if not anonymize and not self.s.allow_raw:
            raise ApiError(403, "export non anonymisé interdit (IPXBROWSER_ALLOW_RAW=1 pour l’autoriser)")
        try:
            extras = [parse_extra(x) for x in (opts.get("extra") or [])]
        except SystemExit as e:
            raise ApiError(400, str(e))
        if not self.download_lock.acquire(blocking=False):
            raise ApiError(409, "un téléchargement est déjà en cours")
        lines = []
        tmp = tempfile.mkdtemp(prefix="dl-", dir=self.s.data_dir)
        try:
            res = export_config(self.s.ipx_addr, self.s.ipx_key, timeout=self.s.timeout, retries=1, extras=extras,
                                anonymize_data=bool(anonymize), mask_names=bool(opts.get("maskNames", False)),
                                output_dir=tmp, log=lambda *a: lines.append(" ".join(str(x) for x in a)))
            smart = self.keep_download(res)
        except IpxError as e:
            if e.status in (401, 403):
                raise ApiError(502, "clé API refusée par l’IPX (HTTP %s)" % e.status)
            raise ApiError(502, "IPX injoignable : %s" % str(e).replace(self.s.ipx_key, "****"))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
            self.download_lock.release()
        loaded = self.load(smart["file"])
        return {"file": smart["file"], "saved": smart["saved"], "changed": smart["changed"], "reference": smart["reference"],
                "summary": smart["summary"], "message": smart["message"], "firmware": res["firmware"], "apis": res["apis"],
                "anonymized": res["anonymized"], "maskedValues": sum(res["counts"].values()), "residual": res["residual"],
                "errors": res["errors"], "report": res["report"], "loaded": loaded}

    DATED_RE = re.compile(r"^(xxx|Ipx)_v\S+ \d\d-\d\d-\d\d \(\d\d-\d\d\)( \(\d+\))?\.json$")

    def keep_download(self, res) -> dict:
        """Téléchargement intelligent : le fichier current_… est toujours mis à jour ; une copie datée n’est conservée que si la
        configuration (états et valeurs exclus) diffère de la dernière copie datée de même nature (anonymisée ou brute)."""
        kind = "xxx" if res["anonymized"] else "Ipx"
        new_name = os.path.basename(res["path"])
        current = "current_%s_v%s.json" % (kind, re.sub(r'[\\/:*?"<>|]', "_", res["firmware"]))
        refs = [n for n in os.listdir(self.configs_dir) if self.DATED_RE.match(n) and n.startswith(kind + "_")]
        ref = max(refs, key=lambda n: os.stat(os.path.join(self.configs_dir, n)).st_mtime) if refs else None
        changed, summary = True, None
        if ref is not None:
            try:
                with open(res["path"], encoding="utf-8") as a, open(os.path.join(self.configs_dir, ref), encoding="utf-8") as b:
                    diff = compare.compare_configs(parse_lines(a), parse_lines(b), new_name, ref)
                changed, summary = not diff["identical"], diff["summary"]
            except (ValueError, OSError):
                changed, summary = True, None                     # copie de référence illisible : on conserve la nouvelle
        for old in os.listdir(self.configs_dir):                  # un seul fichier courant par nature
            if old.startswith("current_%s_" % kind) and old != current and old.endswith(".json"):
                os.remove(os.path.join(self.configs_dir, old))
        shutil.copyfile(res["path"], os.path.join(self.configs_dir, current))
        shutil.copyfile(res["report_path"], os.path.join(self.configs_dir, current[:-5] + ".report.txt"))
        saved = None
        if changed:
            saved = self.unique_name(new_name)
            shutil.copyfile(res["path"], self.path_of(saved))
            shutil.copyfile(res["report_path"], self.path_of(saved)[:-5] + ".report.txt")
        if ref is None:
            msg = "Première copie datée enregistrée : %s." % saved
        elif changed:
            n = sum(summary.values()) if summary else None
            msg = "Modification de la configuration détectée%s depuis %s : copie datée enregistrée (%s)." % (
                " (%d élément(s))" % n if n else "", ref, saved)
        else:
            msg = "Configuration identique à %s (valeurs et états exclus) : aucune nouvelle copie datée." % ref
        return {"file": current, "saved": saved, "changed": changed, "reference": ref, "summary": summary, "message": msg}

    def ipx_fetch(self, path, name, option):
        """GET d’une API de l’IPX (JSON décodé) ; repli sans option si l’IPX refuse filter_state."""
        last = None
        for opt in ([option, ""] if option else [""]):
            try:
                return json.loads(get_retry(build_url(self.s.ipx_addr, path, name, self.s.ipx_key, opt), self.s.timeout, 0, self.s.ipx_key)[1])
            except IpxError as e:
                last = e
                if e.kind != "http":
                    break
        raise last

    def namer(self, vid):
        v = self.config.variables.get(vid) if self.config else None
        return (v.name, v.unit if v.category == "ana" else "") if v else None

    def graph_call(self, fn, *a):
        try:
            return fn(*a)
        except GraphError as e:
            raise ApiError(e.status, e.message)

    def graph_start(self, interval) -> dict:
        self.require_config()
        if not (self.s.ipx_addr and self.s.ipx_key):
            raise ApiError(409, "IPX non configuré (variables IPX_ADDR et IPX_API_KEY)")
        try:
            interval = float(interval)
        except (TypeError, ValueError):
            raise ApiError(400, "intervalle invalide")
        self.graph_call(self.graph.start, self.ipx_fetch, interval, self.namer)
        return self.graph.state(self.namer)

    def refresh(self) -> dict:
        """Actualise les valeurs et les états depuis l’IPX (GET uniquement). Au plus une actualisation par intervalle minimal (1,5 s par défaut)."""
        cfg = self.require_config()
        if not (self.s.ipx_addr and self.s.ipx_key):
            raise ApiError(409, "IPX non configuré (variables IPX_ADDR et IPX_API_KEY)")
        if not self.refresh_lock.acquire(blocking=False):
            raise ApiError(409, "une actualisation est déjà en cours")
        try:
            if self.last_refresh and time.time() - self.last_refresh_t < self.s.refresh_min_interval:
                return dict(self.last_refresh, skipped=True)

            try:
                res = live.refresh(cfg, self.ipx_fetch)
            except (IpxError, RuntimeError) as e:
                msg = str(e).replace(self.s.ipx_key, "****")
                raise ApiError(502, "actualisation impossible : " + msg)
            self.last_refresh, self.last_refresh_t = res, time.time()
            return res
        finally:
            self.refresh_lock.release()

    # ------------------------------------------------------------------ écriture d’une variable (désactivée par défaut)
    STR_CAPACITY = {"str32": 32, "str64": 64, "str128": 128, "str256": 256, "str512": 512}

    def write_reason(self) -> str:
        if not self.s.allow_write:
            return "écriture désactivée (IPXBROWSER_ALLOW_WRITE=1 pour l’activer)"
        if not self.s.access_key:
            return "l’écriture exige une clé d’accès au service (IPXBROWSER_ACCESS_KEY)"
        if not (self.s.ipx_addr and self.s.ipx_key):
            return "IPX non configuré (IPX_ADDR et IPX_API_KEY)"
        return ""

    def ipx_put(self, path, name, body):
        url = build_url(self.s.ipx_addr, path, name, self.s.ipx_key)
        req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), method="PUT",
                                     headers={"Content-Type": "application/json", "Accept": "application/json", "User-Agent": "ipxbrowser/" + __version__})
        try:
            with downloader._OPENER.open(req, timeout=self.s.timeout) as r:
                return r.status
        except urllib.error.HTTPError as e:
            raise IpxError("http", "HTTP %d" % e.code, e.code)
        except (urllib.error.URLError, socket.timeout, OSError) as e:
            raise IpxError("network", str(getattr(e, "reason", e)).replace(self.s.ipx_key, "****"))

    def ipx_read(self, v):
        kind = {"io": "io", "ana": "ana", "str": "str"}[v.category]
        try:
            obj = json.loads(get_retry(build_url(self.s.ipx_addr, "core/" + kind, str(v.id), self.s.ipx_key), self.s.timeout, 0, self.s.ipx_key)[1])
        except (IpxError, ValueError) as e:
            raise ApiError(502, "lecture de la variable impossible : %s" % str(e).replace(self.s.ipx_key, "****"))
        return bool(obj.get("on")) if v.category == "io" else obj.get("value")

    def write_variable(self, vid, value, confirm=False, dry_run=False, client="") -> dict:
        """Envoie une valeur à l’IPX (PUT). Garde-fous : activation explicite, clé d’accès obligatoire, confirmation, relecture, journal."""
        cfg = self.require_config()
        reason = self.write_reason()
        if reason:
            raise ApiError(403, reason)
        v = cfg.variables.get(vid)
        if v is None:
            raise ApiError(404, "variable introuvable : %s" % vid)
        if v.category == "io":
            if isinstance(value, str) and value.lower() in ("on", "true", "1"):
                value = True
            elif isinstance(value, str) and value.lower() in ("off", "false", "0"):
                value = False
            elif isinstance(value, int) and not isinstance(value, bool) and value in (0, 1):
                value = bool(value)
            elif not isinstance(value, bool):
                raise ApiError(400, "valeur io attendue : on/off (true/false)")
        elif v.category == "ana":
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or abs(value) > 1e12:
                raise ApiError(400, "valeur analogique attendue : nombre fini")
        else:
            cap = self.STR_CAPACITY.get(v.api, 512)
            if not isinstance(value, str) or len(value) > cap:
                raise ApiError(400, "texte attendu, %d caractères au plus pour %s" % (cap, v.type_name))
        before = self.ipx_read(v)
        noop = v.category == "io" and value == before
        body = {"toggle": True} if v.category == "io" else {"value": value}
        path = "core/%s" % v.category
        parent = views.container_of(cfg, v.parent_key)
        effects = []
        if v.connected:
            effects.append("interconnectée : %s" % ", ".join(p["text"] for p in views.pastilles(cfg, v, parent.key if parent else "")) )
        if parent is not None and not v.virtual:
            effects.append("pilote ou reflète la ressource « %s » (%s), fonction « %s »" % (parent.name, parent.type_name, v.function))
        out = {"id": v.id, "name": v.name, "category": v.category, "before": before, "requested": value, "noop": noop,
               "request": {"method": "PUT", "path": "/api/%s/%d" % (path, v.id), "body": body},
               "isolated": bool(v.virtual and not v.connected), "effects": effects, "dryRun": bool(dry_run), "sent": False}
        if dry_run:
            return out
        if confirm is not True:
            raise ApiError(400, "confirmation requise (confirm: true)")
        if not self.write_lock.acquire(blocking=False):
            raise ApiError(409, "une écriture est déjà en cours")
        try:
            if time.time() - self.last_write_t < 0.3:
                raise ApiError(409, "écritures trop rapprochées")
            if not noop:
                try:
                    self.ipx_put(path, str(v.id), body)
                except IpxError as e:
                    raise ApiError(502, "l’IPX a refusé ou n’a pas répondu : %s" % str(e).replace(self.s.ipx_key, "****"))
                self.last_write_t = time.time()
                out["sent"] = True
            after = self.ipx_read(v)
            out["after"] = after
            out["verified"] = (after == value) if v.category != "ana" else abs(float(after) - float(value)) < 1e-6
            if out["verified"] or v.category != "str":
                v.value = after
            self.audit({"id": v.id, "name": v.name, "category": v.category, "before": before, "requested": value, "after": after,
                        "sent": out["sent"], "verified": out["verified"], "client": client})
            return out
        finally:
            self.write_lock.release()

    def audit(self, record):
        record = dict({"at": time.strftime("%Y-%m-%dT%H:%M:%S")}, **record)
        log.warning("écriture IPX : %s", json.dumps(record, ensure_ascii=False))
        try:
            with open(os.path.join(self.s.data_dir, "writes.log"), "a", encoding="utf-8") as f:
                f.write(json.dumps(record, ensure_ascii=False) + "\n")
        except OSError:
            pass

    def startup_load(self):
        """Charge au démarrage la configuration la plus récente ; un fichier inutilisable ne doit jamais empêcher le service de démarrer."""
        try:
            self.load()
        except ApiError as e:
            log.info("démarrage sans configuration chargée : %s", e.message)
        except Exception:
            log.exception("le fichier de configuration le plus récent n’a pas pu être chargé : démarrage sans configuration")

    def health(self) -> dict:
        cfg = self.config
        return {"status": "ok", "service": "ipxbrowser", "version": __version__, "configLoaded": cfg is not None,
                "file": self.file, "firmware": cfg.header.get("ipxVersion", "") if cfg else "",
                "ipxConfigured": bool(self.s.ipx_addr and self.s.ipx_key), "authRequired": bool(self.s.access_key),
                "rawExportAllowed": self.s.allow_raw, "refresh": self.last_refresh,
                "writeAllowed": not self.write_reason(), "writeReason": self.write_reason(),
                "errors": self.error_summary(), "ipx": self.ipx_info(), "loadSeconds": self.load_seconds, "fileModified": self.file_modified()}

    def error_summary(self) -> dict:
        errs = self.config.errors if self.config else []
        out = {"total": len(errs)}
        for e in errs:
            out[e.level] = out.get(e.level, 0) + 1
        return out

    def ipx_info(self) -> dict:
        info = getattr(self.config, "info", None) or {}
        return {k: info.get(k, "") for k in ("productName", "familyDevice", "hostName", "macAdress", "firmwareVersion", "compiled")}

    def file_modified(self) -> str:
        try:
            return time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(os.stat(self.path_of(self.file)).st_mtime)) if self.file else ""
        except OSError:
            return ""


def container_summary(c):
    return {"key": c.key, "name": c.name, "type": c.type_name, "category": c.category}


class Handler(BaseHTTPRequestHandler):
    server_version = "ipxbrowser/" + __version__
    svc: Service = None

    def log_message(self, fmt, *args):
        log.debug("%s %s", self.address_string(), fmt % args)

    # ---- sortie
    def send_json(self, status, obj):
        body = json.dumps(obj, ensure_ascii=False, default=jsonable).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        if self.svc.s.cors_origin:
            self.send_header("Access-Control-Allow-Origin", self.svc.s.cors_origin)
        self.end_headers()
        self.wfile.write(body)

    def send_html(self, text):
        body = text.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
                         "connect-src 'self'; img-src 'self' data:; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(body)

    def authorized(self) -> bool:
        key = self.svc.s.access_key
        if not key:
            return True
        given = self.headers.get("X-Access-Key") or re.sub(r"^Bearer\s+", "", self.headers.get("Authorization", ""))
        return hmac.compare_digest(given.encode(), key.encode())

    def read_body(self, limit) -> bytes:
        n = int(self.headers.get("Content-Length") or 0)
        if n > limit:
            raise ApiError(413, "corps trop volumineux (maximum %d octets)" % limit)
        return self.rfile.read(n) if n else b""

    def json_body(self) -> dict:
        if getattr(self, "_jb", None) is not None:
            return self._jb
        self._jb = self._parse_json_body()
        return self._jb

    def _parse_json_body(self) -> dict:
        raw = self.read_body(MAX_JSON_BODY)
        if not raw.strip():
            return {}
        try:
            d = json.loads(raw)
        except ValueError:
            raise ApiError(400, "corps JSON invalide")
        if not isinstance(d, dict):
            raise ApiError(400, "objet JSON attendu")
        return d

    # ---- routage
    def handle_request(self, method):
        self._jb = None
        try:
            u = urlparse(self.path)
            path, q = u.path.rstrip("/") or "/", parse_qs(u.query)
            if method == "OPTIONS":
                self.send_response(204)
                self.send_header("Access-Control-Allow-Origin", self.svc.s.cors_origin or "")
                self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Access-Key, Authorization")
                self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
                self.end_headers()
                return
            if path == "/api/health" and method == "GET":
                return self.send_json(200, self.svc.health())
            if path in ("/", "/index.html") and method == "GET":
                ui = Path(__file__).parent / "web" / "index.html"
                return self.send_html(ui.read_text(encoding="utf-8") if ui.is_file() else self.status_page())
            if path == "/api/graph/csv" and method == "GET" and self.authorized():
                body = self.svc.graph.to_csv(self.svc.namer).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/csv; charset=utf-8")
                self.send_header("Content-Disposition", 'attachment; filename="graph.csv"')
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            if not self.authorized():
                raise ApiError(401, "clé d’accès requise (en-tête X-Access-Key ou Authorization: Bearer)")
            routes = self.get_routes if method == "GET" else self.post_routes
            for pattern, fn in routes:
                m = re.fullmatch(pattern, path)
                if m:
                    return self.send_json(200, fn(q, *[unquote(g) for g in m.groups()]))
            raise ApiError(404, "route inconnue : %s %s" % (method, path))
        except ApiError as e:
            self.send_json(e.status, {"error": e.message})
        except Exception:
            log.exception("erreur interne")
            self.send_json(500, {"error": "erreur interne"})

    def do_GET(self):
        self.handle_request("GET")

    def do_POST(self):
        self.handle_request("POST")

    def do_OPTIONS(self):
        self.handle_request("OPTIONS")

    # ---- routes GET
    @property
    def get_routes(self):
        s = self.svc
        return [
            (r"/api/configs", lambda q: {"configs": s.list_configs(), "loaded": s.file}),
            (r"/api/stats", lambda q: s.require_config().stats()),
            (r"/api/errors", self.r_errors),
            (r"/api/free", lambda q: {"free": [container_summary(c) for c in s.require_config().free_containers()]}),
            (r"/api/search", self.r_search),
            (r"/api/containers", self.r_containers),
            (r"/api/containers/([0-9]+)", self.r_container),
            (r"/api/variables/([0-9]+)", self.r_variable),
            (r"/api/tiles", lambda q: views.tiles(s.require_config())),
            (r"/api/cards", self.r_cards),
            (r"/api/connectors", lambda q: {"connectors": [views.connector_view(s.require_config(), c) for c in s.require_config().connectors.values()]}),
            (r"/api/connectors/([0-9]+)", self.r_connector),
            (r"/api/scenes", lambda q: {"scenes": [views.scene_view(s.require_config(), x) for x in s.require_config().scenes.values()]}),
            (r"/api/scenes/([0-9]+)", self.r_scene),
            (r"/api/shares", lambda q: {"shares": [views.share_view(s.require_config(), x) for x in s.require_config().shares.values()]}),
            (r"/api/tags", lambda q: {"tags": [views.tag_view(s.require_config(), x) for x in s.require_config().tags.values()]}),
            (r"/api/graph", lambda q: s.graph.state(s.namer)),
            (r"/api/graph/data", lambda q: s.graph.data(self.int_arg((q.get("since") or ["0"])[0]))),
            (r"/api/graph/files", lambda q: s.graph.files()),
            (r"/api/rules", self.r_rules),
            (r"/api/rules/([0-9]+)", self.r_rule),
            (r"/api/chain/([0-9]+_(?:[0-9]+_[0-9]+|rl|sc|lk|shr|tag))", self.r_chain),
        ]

    @property
    def post_routes(self):
        return [(r"/api/load", self.r_load), (r"/api/download", self.r_download), (r"/api/configs", self.r_upload),
                (r"/api/refresh", lambda q: self.svc.refresh()),
                (r"/api/configs/rename", lambda q: self.svc.rename(self.arg("file"), self.arg("newName"))),
                (r"/api/configs/delete", lambda q: self.svc.delete(self.json_body().get("files"))),
                (r"/api/configs/copy", lambda q: self.svc.save_copy(self.json_body().get("file"))),
                (r"/api/configs/anonymize", self.r_anonymize),
                (r"/api/compare", lambda q: self.svc.compare(self.arg("file1"), self.arg("file2"))),
                (r"/api/variables/([0-9]+)/write", self.r_write),
                (r"/api/graph/import", self.r_graph_import),
                (r"/api/graph/add", self.r_graph_add),
                (r"/api/graph/remove", lambda q: self.svc.graph_call(self.svc.graph.remove, self.arg("slot")) or {"removed": True}),
                (r"/api/graph/clear", lambda q: self.svc.graph_call(self.svc.graph.clear) or {"cleared": True}),
                (r"/api/graph/axes", lambda q: self.svc.graph_call(self.svc.graph.set_axes, self.arg("slot"), self.json_body().get("y1"), self.json_body().get("y2")) or {"ok": True}),
                (r"/api/graph/start", lambda q: self.svc.graph_start(self.json_body().get("interval", self.svc.graph.interval))),
                (r"/api/graph/stop", lambda q: (self.svc.graph.stop(), self.svc.graph.state(self.svc.namer))[1]),
                (r"/api/graph/save", lambda q: {"saved": self.svc.graph_call(self.svc.graph.save, self.arg("name"), self.svc.namer, False)}),
                (r"/api/graph/load", lambda q: self.svc.graph_call(self.svc.graph.load, self.arg("name"), False) or self.svc.graph.state(self.svc.namer)),
                (r"/api/graph/template/save", lambda q: {"saved": self.svc.graph_call(self.svc.graph.save, self.arg("name"), self.svc.namer, True)}),
                (r"/api/graph/template/load", lambda q: self.svc.graph_call(self.svc.graph.load, self.arg("name"), True) or self.svc.graph.state(self.svc.namer)),
                (r"/api/graph/delete", lambda q: self.svc.graph_call(self.svc.graph.delete, self.json_body().get("names") or [], self.json_body().get("kind") == "template") or {"deleted": True}),
                (r"/api/graph/rename", lambda q: self.svc.graph_call(self.svc.graph.rename, self.arg("name"), self.arg("newName"), self.json_body().get("kind") == "template") or {"renamed": True})]

    def r_errors(self, q):
        errs = self.svc.require_config().errors
        for k, attr in (("level", "level"), ("kind", "kind")):
            if k in q:
                errs = [e for e in errs if getattr(e, attr) == q[k][0]]
        return {"count": len(errs), "errors": errs}

    def r_search(self, q):
        text = (q.get("q") or [""])[0].strip()
        if not text:
            raise ApiError(400, "paramètre q requis")
        r = self.svc.require_config().search(text)
        return {"resources": [container_summary(c) for c in r["resources"]],
                "rules": [{"ref": x.ref, "name": x.name} for x in r["rules"]],
                "scenes": [{"ref": x.ref, "name": x.name} for x in r["scenes"]]}

    def r_containers(self, q):
        cs = list(self.svc.require_config().containers.values())
        if "type" in q:
            cs = [c for c in cs if c.type_name == q["type"][0]]
        if "category" in q:
            cs = [c for c in cs if c.category == q["category"][0]]
        return {"count": len(cs), "containers": [container_summary(c) for c in cs]}

    def r_container(self, q, key):
        cfg = self.svc.require_config()
        c = cfg.container(key)
        if c is None:
            raise ApiError(404, "ressource introuvable : %s" % key)
        vars_ = {i: cfg.variables[i].name for i in c.variable_ids() if i in cfg.variables}
        return {"container": c, "resources": cfg.resources(key), "variables": vars_, "interconnected": cfg.is_interconnected(c)}

    def r_variable(self, q, vid):
        cfg = self.svc.require_config()
        v = cfg.variable(int(vid))
        if v is None:
            raise ApiError(404, "variable introuvable : %s" % vid)
        parent = cfg.container(v.parent_key.split("_")[0]) if v.parent_key else None
        return {"variable": v, "parent": container_summary(parent) if parent else None,
                "view": views.variable_entry(cfg, v, v.function, parent.key if parent else "")}

    def r_rules(self, q):
        cfg = self.svc.require_config()
        rules = list(cfg.rules.values())
        if (q.get("errors") or [""])[0] in ("1", "true"):
            rules = [r for r in rules if r.check_errors]
        if (q.get("full") or [""])[0] in ("1", "true"):
            return {"count": len(rules), "rules": [views.rule_view(cfg, r) for r in rules]}
        return {"count": len(rules), "rules": [{"ref": r.ref, "name": r.name, "scene": r.scene_ref, "enable_id": r.enable_id,
                                                  "result_id": r.result_id, "errors": r.check_errors} for r in rules]}

    def r_rule(self, q, ref):
        cfg = self.svc.require_config()
        r = cfg.rules.get(ref + "_rl")
        if r is None:
            raise ApiError(404, "règle introuvable : %s" % ref)
        return views.rule_view(cfg, r)

    def r_connector(self, q, ref):
        cfg = self.svc.require_config()
        if ref not in cfg.connectors:
            raise ApiError(404, "connecteur introuvable : %s" % ref)
        return views.connector_view(cfg, cfg.connectors[ref])

    def r_scene(self, q, ref):
        cfg = self.svc.require_config()
        sc = cfg.scenes.get(ref + "_sc")
        if sc is None:
            raise ApiError(404, "scène introuvable : %s" % ref)
        return views.scene_view(cfg, sc)

    def r_cards(self, q):
        cfg = self.svc.require_config()
        one = lambda k: (q.get(k) or [""])[0]
        cs = list(cfg.containers.values())
        if one("type"):
            cs = [c for c in cs if c.type_name == one("type")]
        if one("category"):
            cs = [c for c in cs if c.category == one("category")]
        if one("free") in ("1", "true"):
            free = {c.key for c in cfg.free_containers()}
            cs = [c for c in cs if c.key in free]
        if one("keys"):
            wanted = [k for k in one("keys").split(",") if k]
            cs = [cfg.containers[k] for k in wanted if k in cfg.containers]
        if one("q").strip():
            found = {c.key for c in cfg.search(one("q"))["resources"]}
            cs = [c for c in cs if c.key in found]
        try:
            limit = max(1, min(int(one("limit") or 150), 500))
        except ValueError:
            raise ApiError(400, "limit invalide")
        return {"count": len(cs), "truncated": len(cs) > limit, "cards": [views.card_view(cfg, c) for c in cs[:limit]]}

    def r_chain(self, q, key):
        cfg = self.svc.require_config()
        try:
            chain = cfg.chain(key)
        except KeyError:
            raise ApiError(404, "élément introuvable : %s" % key)
        if (q.get("cards") or [""])[0] in ("1", "true"):
            try:
                limit = max(1, min(int((q.get("limit") or ["30"])[0]), 150))
            except ValueError:
                raise ApiError(400, "limit invalide")
            return views.chain_view(cfg, chain, limit)
        return chain.to_dict()

    # ---- routes POST
    def arg(self, key):
        v = self.json_body().get(key)
        if not isinstance(v, str) or not v:
            raise ApiError(400, "champ « %s » requis" % key)
        return v

    def r_write(self, q, vid):
        b = self.json_body()
        if "value" not in b:
            raise ApiError(400, "champ « value » requis")
        return self.svc.write_variable(int(vid), b["value"], b.get("confirm") is True, b.get("dryRun") is True, self.client_address[0])

    def int_arg(self, v):
        try:
            return int(v)
        except (TypeError, ValueError):
            raise ApiError(400, "entier invalide")

    def r_graph_import(self, q):
        one = lambda k: (q.get(k) or [""])[0]
        saved = self.svc.graph_call(self.svc.graph.import_text, one("name"), self.read_body(MAX_UPLOAD), one("kind") == "template", one("overwrite") in ("1", "true"))
        return {"saved": saved}

    def r_graph_add(self, q):
        cfg = self.svc.require_config()
        vid = self.int_arg(self.json_body().get("id"))
        v = cfg.variables.get(vid)
        if v is None:
            raise ApiError(404, "variable introuvable : %s" % vid)
        return {"slot": self.svc.graph_call(self.svc.graph.add, v)}

    def r_anonymize(self, q):
        b = self.json_body()
        if not isinstance(b.get("file"), str):
            raise ApiError(400, "champ « file » requis")
        return self.svc.anonymize_file(b["file"], b.get("maskNames", False))

    def r_load(self, q):
        return self.svc.load(self.json_body().get("file"))

    def r_download(self, q):
        return self.svc.download(self.json_body())

    def r_upload(self, q):
        name = (q.get("name") or [""])[0]
        return self.svc.save_upload(name, self.read_body(MAX_UPLOAD), (q.get("overwrite") or [""])[0] in ("1", "true"))

    def status_page(self) -> str:
        h, e = self.svc.health(), html.escape
        rows = "".join("<tr><th>%s</th><td>%s</td></tr>" % (e(k), e(str(v))) for k, v in h.items())
        return ("<!doctype html><html lang=fr><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
                "<title>ipxbrowser</title><style>body{font:16px system-ui;max-width:42rem;margin:2rem auto;padding:0 1rem}"
                "th{text-align:left;padding-right:1rem}code{background:#eee;padding:0 .3rem}</style>"
                "<h1>ipxbrowser</h1><p>Moteur d’analyse des configurations IPX800V5 (lecture seule).</p><table>%s</table>"
                "<p>Points d’accès : <code>/api/health</code> <code>/api/configs</code> <code>/api/stats</code> <code>/api/errors</code> "
                "<code>/api/free</code> <code>/api/search?q=</code> <code>/api/containers</code> <code>/api/variables/&lt;id&gt;</code> "
                "<code>/api/rules</code> <code>/api/chain/&lt;clé&gt;</code></p></html>" % rows)


def make_server(settings: Settings):
    svc = Service(settings)
    handler = type("BoundHandler", (Handler,), {"svc": svc})
    srv = ThreadingHTTPServer((settings.host, settings.port), handler)
    srv.daemon_threads = True
    return srv, svc


def main():
    logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO").upper(), format="%(asctime)s %(levelname)s %(message)s")
    settings = Settings.from_env()
    try:
        srv, svc = make_server(settings)
    except PermissionError as e:
        log.critical("Dossier de données inaccessible (%s). Il doit appartenir à l’utilisateur du conteneur (uid 1000) : "
                     "sous Linux, « sudo chown -R 1000:1000 data » puis « docker compose up -d ».", e)
        sys.exit(1)
    except OSError as e:
        log.critical("Démarrage impossible : %s (port %s déjà utilisé ?)", e, settings.port)
        sys.exit(1)
    if not os.access(settings.data_dir, os.W_OK):
        log.warning("Le dossier de données %s n’est pas inscriptible : téléchargements et enregistrements échoueront "
                    "(sous Linux : sudo chown -R 1000:1000 data).", settings.data_dir)
    svc.startup_load()
    log.info("ipxbrowser %s sur %s:%d (accès protégé : %s, IPX configuré : %s)", __version__, settings.host,
             srv.server_address[1], bool(settings.access_key), bool(settings.ipx_addr and settings.ipx_key))
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()


if __name__ == "__main__":
    main()
