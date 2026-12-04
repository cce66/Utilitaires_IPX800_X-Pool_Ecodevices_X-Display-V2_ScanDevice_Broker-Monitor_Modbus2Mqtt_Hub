"""Comparaison de deux configurations IPX800V5 (principe de l’annexe 6 de la notice IpxBrowser 5.6.2).

Seul le contenu de configuration est comparé : les valeurs dynamiques (états, valeurs de variables io/ana et de variables string de sortie)
sont ignorées. Sont conservées les valeurs des variables string de paramétrage (entrées, virtuelles) et des formules.
Ordre du rapport : informations générales, variables, ressources, connecteurs, scènes, règles.
"""
from __future__ import annotations

from .model import ref_of, type_of
from .rawconfig import RawConfig
from .tables import load_tables

OPERATORS = {1: "No", 10: "And", 20: "Or", 40: ">", 50: ">=", 60: "<", 70: "<=", 80: "==", 90: "!="}
ACTIONS = {1: "On", 2: "Off", 3: "On/Off", 4: "Switch", 5: "SetVal"}
VARIABLE_KEEP = ("name", "link0", "link1", "unit", "nbdecimal", "virtual")
ALWAYS_DYNAMIC = {"errorStatus", "errorCode"}
SECTION_ORDER = ("information", "variables", "ressources", "connecteurs", "scènes", "règles")


def section_of(path: str, name: str) -> str:
    if name == "info":
        return "information"
    if path.startswith("core"):
        return "variables"
    return {"x-link": "connecteurs", "rule-engine": "scènes" if name == "scene" else "règles"}.get(path, "ressources")


def static_view(path: str, name: str, o: dict, status_keys: set) -> dict:
    """Champs de configuration d’un élément (sans valeurs ni états dynamiques)."""
    if path.startswith("core"):
        out = {k: o[k] for k in VARIABLE_KEEP if k in o}
        if name.startswith("str") and (o.get("link0", 0) == 0 or type_of(o.get("link0", 0)) == 16):
            out["value"] = o.get("value")                          # paramétrage ou formule
        return out
    out = {}
    for k, v in o.items():
        if k in ALWAYS_DYNAMIC or k in status_keys:
            continue
        out[k] = {"_id": v.get("_id")} if isinstance(v, dict) and "_id" in v else v   # ioEnable, ioResult : identifiant seulement
    return out


def _decode(path: str, name: str, key: str, value, names: dict):
    if not isinstance(value, list):
        return value
    if name == "connector" and key == "actionList":
        return [{0: "Ø", 1: "link/setVal", 5: "not"}.get(x, x) for x in value]
    if name == "scene" and key == "ruleList":
        return ["rule %d" % ref_of(x) for x in value]
    if name == "rule" and key in ("inputList", "outputList"):
        table = OPERATORS if key == "inputList" else ACTIONS
        return [table[x] if x in table else ("%s (%s)" % (x, names[x]) if x in names else x) for x in value]
    return value


def compare_configs(raw1: RawConfig, raw2: RawConfig, label1: str = "config1", label2: str = "config2") -> dict:
    t = load_tables()
    status_keys: dict = {}
    for ins in t.instructions.values():
        if ins.element_type == 5:
            status_keys.setdefault(ins.api.split(" ")[0], set()).add(ins.name)

    def index(raw):
        out, names = {}, {}
        for a in raw.apis:
            items = a.response if isinstance(a.response, list) else [a.response]
            for o in items:
                if isinstance(o, dict):
                    eid = o.get("_id")
                    if a.name == "info":
                        eid = 0
                        o = {"firmwareVersion": o.get("firmwareVersion"), "hostName": o.get("hostName")}
                    out[(a.path, a.name, eid)] = (o, status_keys.get(a.name, set()))
                    if a.path.startswith("core") and eid is not None:
                        names[eid] = o.get("name", "")
        return out, names

    i1, n1 = index(raw1)
    i2, n2 = index(raw2)
    names = {**n1, **n2}
    order = {}
    for raw in (raw1, raw2):
        for a in raw.apis:
            order.setdefault((a.path, a.name), len(order))
    sections: dict = {s: [] for s in SECTION_ORDER}
    counts = {"onlyIn1": 0, "onlyIn2": 0, "changed": 0}
    for ident in sorted(set(i1) | set(i2), key=lambda k: (order.get((k[0], k[1]), 0), k[2] if isinstance(k[2], int) else 0)):
        path, name, eid = ident
        a, b = i1.get(ident), i2.get(ident)
        item = {"api": name, "path": path, "id": eid, "name1": (a[0].get("name") if a else None), "name2": (b[0].get("name") if b else None)}
        if a and not b:
            item["status"] = "only1"
            counts["onlyIn1"] += 1
        elif b and not a:
            item["status"] = "only2"
            counts["onlyIn2"] += 1
        else:
            va, vb = static_view(path, name, a[0], a[1]), static_view(path, name, b[0], b[1])
            changes = [{"key": k, "old": _decode(path, name, k, va.get(k, "(absent)"), names), "new": _decode(path, name, k, vb.get(k, "(absent)"), names)}
                       for k in list(va) + [k for k in vb if k not in va] if va.get(k, "(absent)") != vb.get(k, "(absent)")]
            if not changes:
                continue
            item["status"], item["changes"] = "changed", changes
            counts["changed"] += 1
        sections[section_of(path, name)].append(item)
    report = {"config1": label1, "config2": label2, "identical": not any(counts.values()), "summary": counts,
              "sections": [{"section": s, "items": sections[s]} for s in SECTION_ORDER if sections[s]]}
    report["text"] = to_text(report)
    return report


def to_text(r: dict) -> str:
    lines = ["Comparaison de configurations", "  Config1 : " + r["config1"], "  Config2 : " + r["config2"], ""]
    if r["identical"]:
        return "\n".join(lines + ["Identical configurations"])
    s = r["summary"]
    lines.append("%d élément(s) seulement dans Config1, %d seulement dans Config2, %d modifié(s)" % (s["onlyIn1"], s["onlyIn2"], s["changed"]))
    for sec in r["sections"]:
        lines += ["", "== " + sec["section"]]
        for it in sec["items"]:
            lines.append("Api : %s  id : %s" % (it["api"], it["id"]))
            lines.append("  Config1 : %s" % ("no element." if it["status"] == "only2" else (it["name1"] or "")))
            lines.append("  Config2 : %s" % ("no element." if it["status"] == "only1" else (it["name2"] or "")))
            for c in it.get("changes", []):
                lines.append("    %s : %s -> %s" % (c["key"], c["old"], c["new"]))
    return "\n".join(lines)
