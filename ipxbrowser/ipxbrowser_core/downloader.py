#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Module downloader : télécharge la configuration d’un IPX800V5 (LECTURE SEULE) et
l’enregistre dans un fichier séquentiel (une ligne JSON par requête), au format
de IpxBrowser 5.6.2 (annexe 2 de la notice), anonymisé par défaut.

  python -m ipxbrowser_core.downloader 192.168.1.50            (la clé API est demandée, saisie masquée)
  python -m ipxbrowser_core.downloader 192.168.1.50:8080 -o export
  set IPX_API_KEY=xxxx & python -m ipxbrowser_core.downloader 192.168.1.50

  python -m ipxbrowser_core.downloader 192.168.1.50 --probe     (cherche l’API d’un plugin inconnu, ex. Ecodevice3 ; n’affiche que les NOMS des clés)
  python -m ipxbrowser_core.downloader 192.168.1.50 --extra plugin/ecodevice3?option=filter_id    (ajoute une requête au téléchargement)

Bibliothèque standard uniquement (Python 3.7+). Seules des requêtes HTTP GET sont
envoyées : rien n’est écrit sur l’IPX800V5. La clé API n’est jamais écrite sur disque.
Le fichier non anonymisé n’est jamais écrit sauf avec --no-anonymize.

Les règles d’anonymisation, la liste des requêtes et leur ordre proviennent des tables
requests, instructions et filters de IpxBrowser 5.6.2 (auteur : @michel94).
Limite connue : les requêtes complémentaires du X-Display (boutons 3 et 4 des écrans
« 4 boutons ») ne sont pas gérées dans cette version.
"""
import argparse
import datetime
import getpass
import json
import os
import re
import socket
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter

VERSION = "0.4.0"

# [apiPath, apiName, option] dans l’ordre d’envoi (table requests de IpxBrowser)
REQUESTS = [
    ["system", "info", ""],
    ["core", "io", ""],
    ["core/ana", "ana8", ""],
    ["core/ana", "ana16", ""],
    ["core/ana", "ana32", ""],
    ["core/ana", "unit", ""],
    ["core/str", "str32", ""],
    ["core/str", "str64", ""],
    ["core/str", "str128", ""],
    ["core/str", "str256", ""],
    ["core/str", "str512", ""],
    ["system", "ipx", "filter_id"],
    ["object", "calendar", "filter_id"],
    ["object", "comparator", "filter_id"],
    ["object", "counter", "filter_id"],
    ["object", "fader", "filter_id"],
    ["object", "function", "filter_id"],
    ["object", "mail", "filter_id"],
    ["object", "modbus", "filter_id"],
    ["object", "mqtt", "filter_id"],
    ["object", "parserjson", "filter_id"],
    ["object", "pingwd", "filter_id"],
    ["object", "planning", "filter_id"],
    ["object", "preset", "filter_id"],
    ["object", "push", "filter_id"],
    ["object", "switch", "filter_id"],
    ["object", "thermostat", "filter_id"],
    ["object", "access_control", "filter_id"],
    ["object", "timer", "filter_id"],
    ["ebx", "x010v", "filter_id"],
    ["ebx", "x200", "filter_id"],
    ["ebx", "x24d", "filter_id"],
    ["ebx", "x400", "filter_id"],
    ["ebx", "x4fp", "filter_id"],
    ["ebx", "x4vr", "filter_id"],
    ["ebx", "x8d", "filter_id"],
    ["ebx", "x8r", "filter_id"],
    ["ebx", "xdimmer", "filter_id"],
    ["ext", "xdmx", "filter_id"],
    ["ext", "parsing", "filter_id"],
    ["ext", "sending", "filter_id"],
    ["ext", "xgsm", "filter_id"],
    ["ebx", "xpwm", "filter_id"],
    ["ebx", "xthl", "filter_id"],
    ["ebx", "switchebx", "filter_id"],
    ["ebx", "wiegand", "filter_id"],
    ["plugin", "ipx800v4", "filter_id"],
    ["plugin", "weather", "filter_id"],
    ["plugin", "hue/light", "filter_id"],
    ["ext", "eno/eep", "filter_id"],
    ["plugin", "player", "filter_id"],
    ["plugin", "ecodevice3", ""],
    ["xdevice", "xpool", "filter_id"],
    ["ebx", "xdisplay", "filter_id"],
    ["x-link", "connector", ""],
    ["rule-engine", "scene", ""],
    ["rule-engine", "rule", ""],
]
# [apiName, nameInApi, elementType, valeur de substitution] (table instructions, colonne Anonym.)
# elementType 1 = variable string (l’id est dans la réponse de l’API), sinon paramètre
ANON_RULES = [
    ["access_control", "bindCurrentCode_id", 1, "xxxx"],
    ["access_control", "strPoolCode_id", 1, "xxxx"],
    ["ecodevice3", "apikey", 0, "xxx"],
    ["ecodevice3", "port", 0, "xx"],
    ["ecodevice3", "serverName", 0, "xx.xx.xx.xx"],
    ["info", "macAdress", 0, "xx-xx-xx-xx-xx-xx"],
    ["ipx800v4", "apikey", 0, "xxx"],
    ["ipx800v4", "port", 0, "xx"],
    ["ipx800v4", "serverName", 0, "xx.xx.xx.xx"],
    ["modbus", "ip", 0, "xx.xx.xx.xx"],
    ["modbus", "port", 0, "xx"],
    ["mqtt", "strUrl_id", 1, "§pattern§"],
    ["pingwd", "ipDestination", 0, "xx.xx.xx.xx"],
    ["player", "serverName", 0, "xxx"],
    ["push", "address_id", 1, "xx.xx.xx.xx"],
    ["push", "offBody_id", 1, "§pattern§"],
    ["push", "offUri_id", 1, "§pattern§"],
    ["push", "onBody_id", 1, "§pattern§"],
    ["push", "onUri_id", 1, "§pattern§"],
    ["push", "password", 0, "xxxxx"],
    ["push", "port", 0, "xx"],
    ["push", "username", 0, "xxxx"],
    ["sending", "strRecept_id", 1, "+xxx xx xx xx"],
    ["switchebx", "codeExt", 0, "xx"],
    ["weather", "apiKey", 0, "xxxx"],
    ["weather", "strPosition_id", 1, "xxxxx,xxxxx"],
    ["wiegand", "codeExt", 0, "xx"],
    ["wiegand", "strCurrentCode_id", 1, "xxxx"],
    ["x010v", "codeExt", 0, "xx"],
    ["x24d", "codeExt", 0, "xx"],
    ["x4fp", "codeExt", 0, "xx"],
    ["x4vr", "codeExt", 0, "xx"],
    ["x8d", "codeExt", 0, "xx"],
    ["x8r", "codeExt", 0, "xx"],
    ["xdimmer", "codeExt", 0, "xx"],
    ["xdisplay", "codeExt", 0, "xx"],
    ["xgsm", "codePin", 0, "xxxx"],
    ["xgsm", "codePuk", 0, "xxxx"],
    ["xgsm", "networkName", 5, "xxxx"],
    ["xgsm", "listePhone", 0, "+xxx xx xx xx"],
    ["xpool", "codeExt", 0, "xx"],
    ["xpwm", "codeExt", 0, "xx"],
    ["xthl", "codeExt", 0, "xx"],
]
# [début, fin, remplacement] pour les variables string « §pattern§ » (table filters)
PATTERNS = [
    ["user=", "&", "xxx"],
    ["pwd=", "&", "xxx"],
    ["key=", "&", "xxx"],
    ["ip=", "&", "xx.xx.xx.xx"],
    ["account=\"", "\"", "xxx"],
    ["password=\"", "\"", "xxx"],
    ["ApiKey=", "&", "xxx"],
]

PATTERN_FLAG = "§pattern§"
NO_USAGE_APIS = ("weather", "parsing", "sending")
STR_APIS = ("str32", "str64", "str128", "str256", "str512")
STR_MIN, STR_MAX = 524288, 851967      # identifiants des variables string (types 8 à 12)
CONTACT_LINK = 14680064                # variables « contacts mail »


PROBE_CANDIDATES = ["plugin/ecodevice3", "plugin/ecodevice", "plugin/ed3", "plugin/ecodevices3", "plugin/rt3",
                    "ebx/ecodevice3", "ebx/ed3", "ebx/rt3", "xdevice/ecodevice3", "xdevice/ed3", "xdevice/rt3",
                    "object/ecodevice3", "object/ed3", "object/rt3", "ext/ecodevice3", "system/ecodevice3"]


class IpxError(Exception):
    def __init__(self, kind, msg, status=None):
        super().__init__(msg)
        self.kind, self.status = kind, status


_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))   # pas de proxy pour le LAN


def build_url(addr, path, name, key, option="", usage=False):
    url = "http://%s/api/%s/%s%s?ApiKey=%s" % (addr, path, name, "/usage" if usage else "",
                                                urllib.parse.quote(key, safe=""))
    return url + ("&option=" + option if option else "")


def http_get(url, timeout, key):
    req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "ipxbrowser/" + VERSION})
    try:
        with _OPENER.open(req, timeout=timeout) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        raise IpxError("http", "HTTP %d" % e.code, e.code)
    except (urllib.error.URLError, socket.timeout, TimeoutError, OSError) as e:
        reason = str(getattr(e, "reason", e))
        kind = "timeout" if "timed out" in reason or isinstance(e, (socket.timeout, TimeoutError)) else "network"
        raise IpxError(kind, reason.replace(key, "****") if key else reason)


def get_retry(url, timeout, retries, key):
    last = None
    for _ in range(retries + 1):
        try:
            return http_get(url, timeout, key)
        except IpxError as e:
            last = e
            if e.kind == "http":
                break
            time.sleep(0.5)
    raise last


def truthy(v):
    return v is True or str(v).strip().lower() in ("true", "vrai", "1")


def parse_extra(spec):
    """« chemin/nom » ou « chemin/nom?option=valeur » -> [apiPath, apiName, option]"""
    base, _, qs = spec.strip().partition("?")
    m = re.fullmatch(r"option=([A-Za-z0-9_]+)", qs) if qs else None
    path, _, name = base.strip("/").rpartition("/")
    if (qs and not m) or not path or not re.fullmatch(r"[A-Za-z0-9_/]+", base.strip("/")):
        sys.exit("--extra : format attendu chemin/nom ou chemin/nom?option=valeur (reçu : %s)" % spec)
    return [path, name, m.group(1) if m else ""]


def describe(v):
    if isinstance(v, bool):
        return "bool"
    if isinstance(v, list):
        return "liste[%d]" % len(v)
    return {dict: "objet", int: "entier", float: "nombre", str: "texte"}.get(type(v), type(v).__name__)


def probe(addr, key, timeout):
    """Teste en GET des chemins candidats. N’affiche que les NOMS et types des clés, jamais les valeurs."""
    found = []
    print("Sonde (GET, lecture seule) sur %s\n" % addr)
    for cand in PROBE_CANDIDATES:
        path, _, name = cand.rpartition("/")
        for opt in ("", "filter_id"):
            label = "%-20s %-18s" % (cand, "?option=" + opt if opt else "(sans option)")
            try:
                text = http_get(build_url(addr, path, name, key, opt), timeout, key)[1]
            except IpxError as e:
                print(label, "HTTP %s" % e.status if e.kind == "http" else e.kind)
                continue
            try:
                data = json.loads(text)
            except ValueError:
                print(label, "réponse non JSON")
                continue
            if len(text.strip()) <= 2:
                print(label, "vide")
                continue
            first = data[0] if isinstance(data, list) and data else data
            keys = ", ".join("%s:%s" % (k, describe(v)) for k, v in list(first.items())[:40]) if isinstance(first, dict) else describe(first)
            print(label, "OK")
            print("      clés : " + keys)
            found.append((cand, opt))
    print()
    if found:
        cand, opt = found[0]
        print("API trouvée. Pour l’ajouter au téléchargement :\n  python -m ipxbrowser_core.downloader %s --extra %s%s" % (
            addr, cand, "?option=" + opt if opt else ""))
        print("Vous pouvez me coller les lignes « clés » ci-dessus (noms et types uniquement, aucune valeur).")
    else:
        print("Aucun candidat n’a répondu. Essayez un autre chemin avec --extra, ou consultez la documentation de l’IPX800V5.")
    return found


def download(addr, key, timeout, retries, requests, log=print):
    entries, results = [], []
    for n, (path, name, opt) in enumerate(requests, 1):
        label = "%s/%s" % (path, name)
        t0 = time.time()
        prefix = "[%2d/%d] %-26s" % (n, len(requests), label)
        try:
            _, text = get_retry(build_url(addr, path, name, key, opt), timeout, retries, key)
        except IpxError as e:
            if name == "info":
                raise
            if e.kind == "http" and e.status == 404:
                log(prefix, "absente (404), ignorée")
                results.append((label, "absente", "HTTP 404"))
            else:
                log(prefix, "ERREUR :", e)
                results.append((label, "erreur", str(e)))
            continue
        if len(text.strip()) <= 2:
            log(prefix, "vide, omise")
            results.append((label, "vide", ""))
            continue
        try:
            response = json.loads(text)
        except ValueError:
            log(prefix, "ERREUR : réponse non JSON")
            results.append((label, "erreur", "réponse non JSON"))
            continue
        entry = {"apiPath": path, "apiName": name, "apiOption": opt}
        if path != "system" and name not in NO_USAGE_APIS:
            usage = None
            for o in ([opt, ""] if opt else [""]):
                try:
                    usage = json.loads(get_retry(build_url(addr, path, name, key, o, True), timeout, retries, key)[1])
                    break
                except (IpxError, ValueError):
                    continue
            if isinstance(usage, dict) and "capacity" in usage:
                entry.update(capacity=usage.get("capacity"), used=usage.get("used"),
                             upgrade=truthy(usage.get("bUpgrade")))
        entry["response"] = response
        entries.append(entry)
        count = len(response) if isinstance(response, list) else 1
        log(prefix, "OK, %d élément(s), %.1f s" % (count, time.time() - t0))
        results.append((label, "ok", "%d élément(s)" % count))
    return entries, results


# --------------------------------------------------------------------------- anonymisation
def walk(obj):
    if isinstance(obj, dict):
        yield obj
        for v in obj.values():
            yield from walk(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from walk(v)


def apply_patterns(s, counts):
    for start, end, rep in PATTERNS:
        i, guard = 0, 0
        while guard < 1000:
            guard += 1
            p = s.find(start, i)
            if p < 0:
                break
            p += len(start)
            e = s.find(end, p)
            if e >= 0:
                s = s[:p] + rep + s[e:]
                i = p + len(rep)
                counts["motif « %s »" % start.replace('"', "\u201d")] += 1
            else:
                if end == "&":                       # fin de chaîne (ex. clé API en dernier)
                    s = s[:p] + rep
                    counts["motif « %s »" % start.replace('"', "\u201d")] += 1
                break
    return s


def anonymize(entries, mask_names):
    counts = Counter()
    by_name = {e["apiName"]: e for e in entries}
    idmap = {}                                        # id de variable string -> (remplacement, règle)
    for api, key, etype, rep in ANON_RULES:
        entry = by_name.get(api)
        if not entry:
            continue
        rule = "%s.%s" % (api, key)
        for d in walk(entry["response"]):
            if key not in d:
                continue
            v = d[key]
            if etype == 1:                            # variable string : on retient les identifiants
                for x in (v if isinstance(v, list) else [v]):
                    if isinstance(x, int) and not isinstance(x, bool) and STR_MIN <= x <= STR_MAX:
                        idmap.setdefault(x, (rep, rule))
            elif v not in (None, ""):                 # paramètre : valeur remplacée
                d[key] = [rep] * len(v) if isinstance(v, list) else rep
                counts[rule] += 1
    for sname in STR_APIS:                            # valeurs des variables string concernées
        entry = by_name.get(sname)
        if not entry or not isinstance(entry["response"], list):
            continue
        contact = 0
        for d in entry["response"]:
            if not isinstance(d, dict) or not isinstance(d.get("value"), str):
                continue
            if sname == "str64" and d.get("link1") == CONTACT_LINK:
                contact += 1
                if d["value"]:
                    d["value"] = "xxxx%d@xx" % contact
                    counts["contacts mail"] += 1
            elif d.get("_id") in idmap and d["value"]:
                rep, rule = idmap[d["_id"]]
                new = apply_patterns(d["value"], counts) if rep == PATTERN_FLAG else rep
                if new != d["value"]:
                    counts[rule] += 1
                d["value"] = new
    if mask_names:
        for entry in entries:
            if entry["apiName"] == "info":
                continue
            for d in walk(entry["response"]):
                if isinstance(d.get("name"), str) and "_id" in d:
                    d["name"] = "%s#%s" % (entry["apiName"], d["_id"])
                    counts["noms d’éléments (--mask-names)"] += 1
    return counts


RESIDUAL = [
    ("adresse IPv4", re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")),
    ("adresse MAC", re.compile(r"\b[0-9A-Fa-f]{2}([-:])(?:[0-9A-Fa-f]{2}\1){4}[0-9A-Fa-f]{2}\b")),
    ("adresse e-mail", re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")),
    ("numéro de téléphone", re.compile(r"\+\d[\d ]{7,}")),
    ("URL / nom de domaine", re.compile(r"https?://(?:[^/\s\"'@]*@)?[A-Za-z][A-Za-z0-9.-]*\.[A-Za-z]{2,}")),
    ("paramètre secret", re.compile(r"(?i)\b(?:api[_-]?key|token|pwd|pass(?:word)?|secret)\s*[=:]\s*(?!xxx\b)[^&\s\"']{3,}")),
]


def residual_scan(entries):
    found = Counter()
    for entry in entries:
        for d in walk(entry["response"]):
            for k, v in d.items():
                if isinstance(v, str):
                    for kind, rx in RESIDUAL:
                        n = len(rx.findall(v))
                        if n:
                            found[(kind, entry["apiName"], k, d.get("_id"))] += n
    return found


# --------------------------------------------------------------------------- export
def export_config(addr, key, timeout=20, retries=1, extras=(), anonymize_data=True, mask_names=False,
                  output_dir="ipx_export", log=print):
    """Télécharge (GET uniquement), anonymise, écrit le fichier de configuration et son rapport.
    Lève IpxError si l’IPX est injoignable ou refuse la clé. Renvoie un dict (chemins, rapport, compteurs)."""
    requests = [list(r) for r in REQUESTS]
    for x in extras:
        if list(x) not in requests:
            requests.append(list(x))
    log("Téléchargement depuis %s : %d requêtes GET (lecture seule)\n" % (addr, len(requests)))
    started = time.time()
    entries, results = download(addr, key, timeout, retries, requests, log)
    info = next((e["response"] for e in entries if e["apiName"] == "info"), {})
    version = str(info.get("firmwareVersion", "inconnue")) if isinstance(info, dict) else "inconnue"
    anonymized = bool(anonymize_data)
    counts, residual = Counter(), Counter()
    if anonymized:
        counts = anonymize(entries, mask_names)
        residual = residual_scan(entries)

    now = datetime.datetime.now()
    upgrades = [e["apiName"] for e in entries if e.get("upgrade")]
    header = {"ipxVersion": version, "IpxBrowserVersion": "ipxbrowser downloader " + VERSION,
              "date": now.strftime("%d-%m-%Y %H:%M"), "lastFile": "", "upgradeList": ",".join(upgrades),
              "anonymized": anonymized}
    if extras:
        header["extraApis"] = ["%s/%s" % (x[0], x[1]) for x in extras]
    os.makedirs(output_dir, exist_ok=True)
    stem = re.sub(r'[\\/:*?"<>|]', "_", ("xxx_v%s %s" if anonymized else "Ipx_v%s %s") % (version, now.strftime("%y-%m-%d (%H-%M)")))
    path = os.path.join(output_dir, stem + ".json")
    lines = [json.dumps(header, ensure_ascii=False, separators=(",", ":"))]
    lines += [json.dumps(e, ensure_ascii=False, separators=(",", ":")) for e in entries]
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines) + "\n")
    os.replace(tmp, path)

    ok = sum(1 for r in results if r[1] == "ok")
    errors = [r for r in results if r[1] == "erreur"]
    rep = ["Rapport d’export : ipxbrowser downloader %s" % VERSION, "Date : " + now.strftime("%Y-%m-%d %H:%M"),
           "Firmware IPX800V5 : " + version, "Fichier : " + os.path.basename(path),
           "Durée : %.0f s" % (time.time() - started), "",
           "Requêtes : %d envoyées, %d enregistrées, %d vides ou absentes, %d en erreur" % (
               len(requests), ok, sum(1 for r in results if r[1] in ("vide", "absente")), len(errors))]
    if extras:
        rep.append("API ajoutées avec --extra : %s. Aucune règle d’anonymisation connue pour elles : relisez-les avant tout partage." % ", ".join(
            "%s/%s" % (x[0], x[1]) for x in extras))
    for label, _, why in errors:
        rep.append("  erreur : %s (%s)" % (label, why))
    if any(e["apiName"] == "xdisplay" for e in entries):
        rep.append("Limite : requêtes complémentaires du X-Display non gérées (boutons 3 et 4 des écrans « 4 boutons » absents).")
    rep.append("")
    if anonymized:
        rep.append("ANONYMISATION (règles IpxBrowser) : %d valeur(s) masquée(s)" % sum(counts.values()))
        rep += ["  %-40s %d" % (k, v) for k, v in sorted(counts.items())] or ["  (aucune valeur à masquer)"]
        rep += ["", "NON TRAITÉ par l’anonymisation : noms des éléments et des variables, nom d’hôte de l’IPX (champ hostName),",
                "libellés et contenus de variables string hors règles. Relisez le fichier avant de le partager",
                "ou relancez avec --mask-names pour remplacer les noms."]
        rep += ["", "CONTRÔLE DES RESTES (données ressemblant à des informations sensibles, valeurs non affichées) :"]
        if residual:
            rep += ["  %-22s API %-12s champ %-14s id %s : %d" % (k[0], k[1], k[2], k[3], n)
                    for k, n in sorted(residual.items(), key=lambda x: (x[0][0], x[0][1], str(x[0][3])))]
        else:
            rep.append("  aucun")
    else:
        rep.append("FICHIER NON ANONYMISÉ : à ne pas partager.")
    rpath = os.path.join(output_dir, stem + ".report.txt")
    with open(rpath, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(rep) + "\n")
    return {"path": path, "report_path": rpath, "report": "\n".join(rep), "firmware": version, "anonymized": anonymized,
            "apis": len(entries), "counts": dict(counts), "residual": sum(residual.values()),
            "errors": [{"api": r[0], "error": r[2]} for r in errors]}


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description="Télécharge la configuration d’un IPX800V5 (lecture seule).")
    ap.add_argument("addr", nargs="?", help="adresse de l’IPX800V5, port facultatif (192.168.1.50 ou 192.168.1.50:8080) ; à défaut, variable IPX_ADDR")
    ap.add_argument("-o", "--output-dir", default="ipx_export", help="dossier de sortie (défaut : ipx_export)")
    ap.add_argument("--key", help="clé API (déconseillé : visible dans l’historique du shell). Sinon variable IPX_API_KEY, sinon saisie masquée")
    ap.add_argument("--timeout", type=float, default=20, help="délai par requête en secondes (défaut : 20)")
    ap.add_argument("--retries", type=int, default=1, help="nouvelles tentatives en cas de délai dépassé (défaut : 1)")
    ap.add_argument("--no-anonymize", action="store_true", help="écrit le fichier BRUT (ne pas le partager)")
    ap.add_argument("--mask-names", action="store_true", help="remplace aussi les noms des éléments (non traités par IpxBrowser)")
    ap.add_argument("--probe", action="store_true", help="cherche l’API d’un plugin (Ecodevice3…) puis s’arrête, sans écrire de fichier")
    ap.add_argument("--extra", action="append", default=[], metavar="CHEMIN/NOM[?option=X]",
                    help="ajoute une requête GET au téléchargement (répétable), ex. plugin/ecodevice3?option=filter_id")
    a = ap.parse_args()

    addr = (a.addr or os.environ.get("IPX_ADDR") or input("Adresse de l’IPX800V5 (ex. 192.168.1.50) : ")).strip()
    addr = re.sub(r"^https?://", "", addr, flags=re.I).rstrip("/")
    if not re.fullmatch(r"[A-Za-z0-9.-]+(:\d{1,5})?", addr):
        sys.exit("Adresse invalide. Exemple : 192.168.1.50 ou 192.168.1.50:8080")
    key = (a.key or os.environ.get("IPX_API_KEY") or getpass.getpass("Clé API (droits 1-user, saisie masquée) : ")).strip()
    if not key:
        sys.exit("Clé API manquante.")
    extras = [parse_extra(x) for x in a.extra]
    if a.probe:
        try:
            http_get(build_url(addr, "system", "info", key), a.timeout, key)
        except IpxError as e:
            sys.exit("Clé API refusée ou IPX injoignable (%s)." % e)
        probe(addr, key, a.timeout)
        sys.exit(0)
    try:
        res = export_config(addr, key, a.timeout, a.retries, extras, not a.no_anonymize, a.mask_names, a.output_dir)
    except IpxError as e:
        if e.status in (401, 403):
            sys.exit("Clé API refusée (HTTP %s). Générez une clé avec les droits « 1-user » dans l’interface GCE." % e.status)
        sys.exit("Connexion à l’IPX800V5 impossible (%s). Vérifiez l’adresse, le port et le réseau." % e)
    print("\n" + res["report"])
    print("\nFichier : %s\nRapport : %s" % (res["path"], res["report_path"]))
    sys.exit(1 if res["errors"] else 0)


if __name__ == "__main__":
    main()
