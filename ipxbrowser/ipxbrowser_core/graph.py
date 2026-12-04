"""Capture de courbes (page Graph de IpxBrowser) : 8 voies analogiques, 16 voies booléennes, 5000 échantillons par courbe.

La capture est faite par le service (elle continue si le navigateur est fermé). Chaque relevé interroge l’IPX en lecture seule :
core/io et/ou core/ana avec filter_state. Les fichiers sont des CSV au format de l’annexe 3 de la notice (séparateur « ; », dates Excel,
« Vrai »/« Faux »), dans <données>/graphs/ (graphiques) et <données>/graphs/Templates/ (modèles).
"""
from __future__ import annotations

import os
import re
import threading
import time

CAPACITY = 5000
MAX_ANALOG, MAX_DIGITAL = 8, 16
MIN_INTERVAL = 1.0
FILE_RE = re.compile(r"^\w[\w. ()\-]{0,115}$")
EXCEL_EPOCH = 25569.0                      # 1970-01-01 en jours Excel


class GraphError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status, self.message = status, message


def to_excel(ts: float) -> str:
    return ("%.10f" % (ts / 86400.0 + EXCEL_EPOCH)).replace(".", ",")


def from_excel(s: str) -> float:
    return (float(s.replace(",", ".")) - EXCEL_EPOCH) * 86400.0


TRUE_WORDS = {"vrai", "true", "1", "oui", "yes"}


def _decode(data: bytes) -> str:
    """UTF-8 (avec ou sans BOM), à défaut Windows-1252 : les fichiers d’Excel sont souvent en ANSI."""
    for enc in ("utf-8-sig", "cp1252"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("latin-1")


def _truthy(x: str) -> bool:
    return x.strip().lower() in TRUE_WORDS


def _float(x: str):
    return None if x.strip() == "" else float(x.replace(",", "."))


def _bit(x: str):
    x = x.strip()
    if x == "":
        return None
    if x.lower() in TRUE_WORDS:
        return 1
    if x.lower() in ("faux", "false", "non", "no"):
        return 0
    return 1 if float(x.replace(",", ".")) != 0 else 0


def _num(v) -> str:
    return "" if v is None else ("%g" % v).replace(".", ",")


class Graph:
    def __init__(self, data_dir: str):
        self.dir = os.path.join(data_dir, "graphs")
        self.tdir = os.path.join(self.dir, "Templates")                # dossiers créés à la première écriture
        self.lock = threading.RLock()
        self.analog: list = [None] * MAX_ANALOG        # {"id", "y1", "y2"}
        self.digital: list = [None] * MAX_DIGITAL      # {"id"}
        self.interval, self.template, self.loaded = 10.0, "", ""
        self.t: list = []
        self.a = [[] for _ in range(MAX_ANALOG)]
        self.d = [[] for _ in range(MAX_DIGITAL)]
        self.running = self.full = False
        self.error = ""
        self._stop = threading.Event()
        self._thread = None
        self._namer = lambda i: None

    # ------------------------------------------------------------------ configuration
    def _guard(self):
        if self.running:
            raise GraphError(409, "arrêtez la capture avant de modifier les voies")

    def _find(self, vid: int):
        for kind, chans in (("A", self.analog), ("D", self.digital)):
            for i, c in enumerate(chans):
                if c and c["id"] == vid:
                    return "%s%d" % (kind, i + 1)
        return None

    def add(self, variable) -> str:
        """Affecte la variable à la première voie libre (io -> D1..D16, ana -> A1..A8) ; renvoie la voie."""
        self._guard()
        with self.lock:
            if self._find(variable.id):
                raise GraphError(409, "variable déjà présente en %s" % self._find(variable.id))
            if variable.category not in ("io", "ana"):
                raise GraphError(400, "seules les variables io et analogiques peuvent être tracées")
            chans, series = (self.digital, self.d) if variable.category == "io" else (self.analog, self.a)
            free = next((i for i, c in enumerate(chans) if c is None), None)
            if free is None:
                raise GraphError(409, "toutes les voies %s sont utilisées" % ("booléennes" if variable.category == "io" else "analogiques"))
            chans[free] = {"id": variable.id} if variable.category == "io" else {"id": variable.id, "y1": True, "y2": False}
            series[free] = [None] * len(self.t)
            self.template = ""
            return "%s%d" % ("D" if variable.category == "io" else "A", free + 1)

    def _slot(self, slot: str):
        m = re.fullmatch(r"([AD])(\d+)", slot or "")
        n = int(m.group(2)) if m else 0
        if not m or not 1 <= n <= (MAX_ANALOG if m.group(1) == "A" else MAX_DIGITAL):
            raise GraphError(400, "voie invalide : %s" % slot)
        return (self.analog, self.a) if m.group(1) == "A" else (self.digital, self.d), n - 1

    def remove(self, slot: str):
        self._guard()
        with self.lock:
            (chans, series), i = self._slot(slot)
            chans[i], series[i] = None, []
            self.template = ""

    def clear(self):
        self._guard()
        with self.lock:
            self.analog, self.digital = [None] * MAX_ANALOG, [None] * MAX_DIGITAL
            self._reset_data()
            self.template, self.loaded = "", ""

    def set_axes(self, slot: str, y1: bool, y2: bool):
        with self.lock:
            (chans, _), i = self._slot(slot)
            if not slot.startswith("A") or chans[i] is None:
                raise GraphError(400, "voie analogique non utilisée : %s" % slot)
            chans[i]["y1"], chans[i]["y2"] = bool(y1), bool(y2)

    def _reset_data(self):
        self.t = []
        self.a = [[] for _ in range(MAX_ANALOG)]
        self.d = [[] for _ in range(MAX_DIGITAL)]
        self.full, self.error = False, ""

    # ------------------------------------------------------------------ capture
    def start(self, fetch, interval: float, namer=None):
        with self.lock:
            if self.running:
                raise GraphError(409, "une capture est déjà en cours")
            if not any(self.analog) and not any(self.digital):
                raise GraphError(409, "aucune variable à capturer : ajoutez des variables au graphique")
            if interval < MIN_INTERVAL:
                raise GraphError(400, "intervalle minimal : %g s" % MIN_INTERVAL)
            self.interval = float(interval)
            self._reset_data()
            self.loaded, self.running = "", True
            self._namer = namer or (lambda i: None)
            self._stop.clear()
            self._thread = threading.Thread(target=self._run, args=(fetch,), daemon=True)
            self._thread.start()

    def stop(self):
        self._stop.set()
        th = self._thread
        if th is not None and th is not threading.current_thread():
            th.join(timeout=5)

    def _sample(self, fetch):
        a_ids = [c["id"] for c in self.analog if c]
        d_ids = [c["id"] for c in self.digital if c]
        io = {o["_id"]: o for o in fetch("core", "io", "filter_state") if isinstance(o, dict) and "_id" in o} if d_ids else {}
        ana = {o["_id"]: o for o in fetch("core", "ana", "filter_state") if isinstance(o, dict) and "_id" in o} if a_ids else {}
        now = time.time()
        with self.lock:
            self.t.append(now)
            for i, c in enumerate(self.analog):
                if c:
                    o = ana.get(c["id"])
                    try:
                        self.a[i].append(float(o["value"]) if o is not None and o.get("value") is not None else None)
                    except (TypeError, ValueError):
                        self.a[i].append(None)
            for i, c in enumerate(self.digital):
                if c:
                    o = io.get(c["id"])
                    self.d[i].append(None if o is None or "on" not in o else (1 if o["on"] else 0))

    def _run(self, fetch):
        fails, nxt = 0, time.time()
        try:
            while not self._stop.is_set():
                try:
                    self._sample(fetch)
                    fails, self.error = 0, ""
                except Exception as e:                     # trois échecs consécutifs interrompent la capture
                    fails += 1
                    self.error = str(e)
                    if fails >= 3:
                        break
                with self.lock:
                    if len(self.t) >= CAPACITY:
                        self.full = True
                        break
                nxt += self.interval
                delay = nxt - time.time()
                if delay < 0:
                    nxt, delay = time.time(), 0
                if self._stop.wait(delay):
                    break
        finally:
            with self.lock:
                self.running = False
            try:
                if self.t:
                    self.write("current_Graph.csv", self.dir, self._namer)
            except OSError:
                pass

    # ------------------------------------------------------------------ lecture
    def state(self, namer) -> dict:
        """namer(id) -> (nom, unité) ou None si la variable n’existe plus."""
        with self.lock:
            def chan(kind, i, c):
                info = namer(c["id"])
                return {"slot": "%s%d" % (kind, i + 1), "id": c["id"], "name": info[0] if info else "", "unit": info[1] if info else "",
                        "missing": info is None, "y1": c.get("y1", False), "y2": c.get("y2", False)}
            return {"analog": [chan("A", i, c) for i, c in enumerate(self.analog) if c], "digital": [chan("D", i, c) for i, c in enumerate(self.digital) if c],
                    "interval": self.interval, "template": self.template, "loaded": self.loaded, "running": self.running, "full": self.full, "error": self.error,
                    "count": len(self.t), "capacity": CAPACITY, "start": self.t[0] if self.t else None, "last": self.t[-1] if self.t else None}

    def data(self, since: int = 0) -> dict:
        with self.lock:
            n = len(self.t)
            since = max(0, min(since, n))
            return {"count": n, "since": since, "t": self.t[since:],
                    "analog": {"A%d" % (i + 1): self.a[i][since:] for i, c in enumerate(self.analog) if c},
                    "digital": {"D%d" % (i + 1): self.d[i][since:] for i, c in enumerate(self.digital) if c}}

    # ------------------------------------------------------------------ fichiers CSV
    def _path(self, name: str, directory: str) -> str:
        base = name[:-4] if name.lower().endswith(".csv") else name
        if not FILE_RE.match(base):
            raise GraphError(400, "nom invalide (lettres, chiffres, espaces, . _ - ( ))")
        return os.path.join(directory, base + ".csv")

    def to_csv(self, namer, template=False) -> str:
        with self.lock:
            head = ["%g" % self.interval, self.template, "", "", ""] + ([] if template else [to_excel(x) for x in self.t])
            lines = [";".join(head)]
            for i in range(MAX_ANALOG):
                c = self.analog[i]
                if c is None:
                    lines.append(";".join(["", "Faux", "Faux", "", ""] + ([] if template else [""] * len(self.t))))
                    continue
                info = namer(c["id"]) or ("", "")
                row = [info[1], "Vrai" if c["y1"] else "Faux", "Vrai" if c["y2"] else "Faux", str(c["id"]), info[0]]
                lines.append(";".join(row + ([] if template else [_num(v) for v in self.a[i]])))
            for i in range(MAX_DIGITAL):
                c = self.digital[i]
                if c is None:
                    lines.append(";".join(["", "", "", "", ""] + ([] if template else [""] * len(self.t))))
                    continue
                info = namer(c["id"]) or ("", "")
                lines.append(";".join(["", "", "", str(c["id"]), info[0]] + ([] if template else ["" if v is None else str(v) for v in self.d[i]])))
        return "\n".join(lines) + "\n"

    def write(self, name: str, directory: str, namer, template=False) -> str:
        path = self._path(name, directory)
        os.makedirs(directory, exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            f.write(self.to_csv(namer, template))
        os.replace(tmp, path)
        return os.path.basename(path)

    def save(self, name: str, namer, template=False) -> str:
        with self.lock:
            if not template and (self.running or not self.t):
                raise GraphError(409, "aucune capture terminée à sauvegarder" if not self.running else "arrêtez la capture avant de la sauvegarder")
            if template and not (any(self.analog) or any(self.digital)):
                raise GraphError(409, "aucune voie à enregistrer dans le modèle")
            if template:
                self.template = os.path.splitext(os.path.basename(self._path(name, self.tdir)))[0]
            return self.write(name, self.tdir if template else self.dir, namer, template)

    @staticmethod
    def _rows(text: str) -> list:
        return [l.split(";") for l in text.splitlines() if l.strip()]

    def _parse(self, rows: list, template: bool):
        """Interprète les lignes d’un CSV de graphique (le nôtre ou celui de IpxBrowser) : renvoie
        (voies analogiques, voies booléennes, valeurs analogiques, valeurs booléennes, dates, intervalle, nom du modèle)."""
        try:
            analog, digital = [None] * MAX_ANALOG, [None] * MAX_DIGITAL
            a, d = [[] for _ in range(MAX_ANALOG)], [[] for _ in range(MAX_DIGITAL)]
            head = rows[0]
            t = [from_excel(x) for x in head[5:] if x.strip() != ""]
            if len(t) > CAPACITY:
                raise ValueError("plus de %d relevés" % CAPACITY)
            for i, r in enumerate(rows[1:1 + MAX_ANALOG]):
                if len(r) > 3 and r[3].strip() != "":
                    analog[i] = {"id": int(r[3]), "y1": _truthy(r[1]), "y2": _truthy(r[2])}
                    a[i] = [] if template else [_float(x) for x in r[5:]]
            for i, r in enumerate(rows[1 + MAX_ANALOG:1 + MAX_ANALOG + MAX_DIGITAL]):
                if len(r) > 3 and r[3].strip() != "":
                    digital[i] = {"id": int(r[3])}
                    d[i] = [] if template else [_bit(x) for x in r[5:]]
            interval = float(head[0].replace(",", ".")) if head[0].strip() else self.interval
        except (ValueError, IndexError) as e:
            raise GraphError(422, "fichier de graphique invalide : %s" % e)
        if not any(analog) and not any(digital):
            raise GraphError(422, "fichier de graphique invalide : aucune voie")
        if not template:                                              # séries ramenées à la longueur de la liste des dates
            n = len(t)
            a = [(x + [None] * n)[:n] for x in a]
            d = [(x + [None] * n)[:n] for x in d]
        return analog, digital, a, d, t, interval, (head[1].strip() if len(head) > 1 else "")

    def load(self, name: str, template=False):
        self._guard()
        path = self._path(name, self.tdir if template else self.dir)
        if not os.path.isfile(path):
            raise GraphError(404, "fichier introuvable : %s" % name)
        with open(path, "rb") as f:
            rows = self._rows(_decode(f.read()))
        analog, digital, a, d, t, interval, tname = self._parse(rows, template)
        with self.lock:
            self.analog, self.digital, self.interval = analog, digital, max(MIN_INTERVAL, interval)
            if template:
                self._reset_data()
                self.template, self.loaded = os.path.splitext(os.path.basename(path))[0], ""
            else:
                self.t, self.a, self.d, self.full, self.error = t, a, d, len(t) >= CAPACITY, ""
                self.template, self.loaded = tname, os.path.basename(path)

    def import_text(self, name: str, data: bytes, template=False, overwrite=False) -> str:
        """Enregistre un fichier de graphique ou de modèle produit ailleurs (par exemple par IpxBrowser) après l’avoir validé."""
        path = self._path(name, self.tdir if template else self.dir)
        text = _decode(data)
        self._parse(self._rows(text), template)                       # validation seule : lève GraphError si le fichier est invalide
        if os.path.exists(path) and not overwrite:
            raise GraphError(409, "un fichier porte déjà ce nom")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            f.write("\n".join(text.splitlines()) + "\n")
        os.replace(tmp, path)
        return os.path.basename(path)

    def files(self) -> dict:
        def listing(directory):
            out = []
            if not os.path.isdir(directory):
                return out
            for n in sorted(os.listdir(directory)):
                p = os.path.join(directory, n)
                if n.endswith(".csv") and os.path.isfile(p):
                    st = os.stat(p)
                    out.append({"name": n[:-4], "size": st.st_size, "modified": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(st.st_mtime)), "_t": st.st_mtime})
            out.sort(key=lambda x: x["_t"], reverse=True)
            for x in out:
                del x["_t"]
            return out
        return {"graphs": listing(self.dir), "templates": listing(self.tdir)}

    def rename(self, name: str, new: str, template=False):
        directory = self.tdir if template else self.dir
        src, dst = self._path(name, directory), self._path(new, directory)
        if not os.path.isfile(src):
            raise GraphError(404, "fichier introuvable : %s" % name)
        if os.path.exists(dst):
            raise GraphError(409, "un fichier porte déjà ce nom")
        os.rename(src, dst)

    def delete(self, names, template=False):
        directory = self.tdir if template else self.dir
        paths = [self._path(n, directory) for n in names]
        for p in paths:
            if not os.path.isfile(p):
                raise GraphError(404, "fichier introuvable : %s" % os.path.basename(p))
        for p in paths:
            os.remove(p)
