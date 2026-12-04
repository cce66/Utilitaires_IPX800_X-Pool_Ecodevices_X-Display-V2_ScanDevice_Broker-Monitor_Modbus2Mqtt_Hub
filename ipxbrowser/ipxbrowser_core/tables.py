"""Tables de paramétrage d’IpxBrowser 5.6.2 (données JSON embarquées dans data/)."""
from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

DATA = Path(__file__).parent / "data"


@dataclass(frozen=True)
class Instruction:
    api: str
    name: str
    element_type: int          # 0 paramètre, 1 variable, 2 ressource enfant, 3 décodeur, 4 parent, 5 status, 9 masqué
    display: str
    extern: str = ""           # "in" / "out" : variable appartenant à une autre ressource (partage)
    func_flag: bool = False    # consignes différenciées selon « func » (clé « api func »)
    group_id: str = "1"
    group_name: str = ""
    group_mode: str = "all"    # all / id / idx
    common: bool = False       # groupe 0 : composants communs à toutes les ressources de l’élément
    list_limit: str = ""
    enum_kind: str = ""        # "", "map", "list", "decoder", "flag", "text"
    enum_map: tuple = ()       # ((valeur, libellé), ...)
    enum_raw: str = ""
    by_name: bool = False      # variables identifiées par leur nom de fonction (API sans identifiants), ex. Ecodevice3


@dataclass(frozen=True)
class MapType:
    type: int
    name: str
    category: str              # V, R, G, Cn, D, unit, Ihm
    api_type_id: int = 0
    api_path: str = ""
    api_name: str = ""
    func: str = ""
    element_type_id: int = 0
    type_count: int = 0
    driver: bool = False


@dataclass
class Tables:
    instructions: dict         # "api_nomDansApi" -> Instruction
    mapping: dict              # type décimal -> MapType
    by_name: dict              # "api func" -> MapType (catégorie R)
    groups: dict               # api -> {id: (nom, mode)}
    requests: list
    patterns: list


def _instruction(i: dict) -> Instruction:
    g = i.get("group")
    kw = {}
    if g is None:
        kw.update(group_id="1", group_mode="all")
    else:
        gid = g.get("id")
        kw.update(group_id=str(gid) if gid is not None else "1", group_name=g.get("name") or "",
                  group_mode=g.get("mode") or "", common=(gid == 0))
    e = i.get("enumOrDecoder") or {}
    kind = e.get("kind", "")
    if kind == "map":
        kw.update(enum_kind="map", enum_raw=e["raw"], enum_map=tuple((m["value"], m["label"]) for m in e["map"]))
    elif kind == "decoder":
        kw.update(enum_kind="decoder", enum_raw=e["decoder"])
    elif kind == "flag":
        kw.update(enum_kind="flag", enum_raw=e["flag"])
    elif kind == "text":
        raw = e["raw"]
        kw.update(enum_kind="list" if "," in raw and "=" not in raw else "text", enum_raw=raw)
    ll = i.get("listLimit")
    return Instruction(api=i["apiName"], name=i["nameInApi"], element_type=int(i["elementType"]),
                       display=i.get("displayName") or "", extern=i.get("externMode") or "",
                       func_flag=bool(i.get("genericFunc")), list_limit="" if ll is None else str(ll), by_name=bool(i.get("byName")), **kw)


@lru_cache(maxsize=1)
def load_tables() -> Tables:
    def read(n):
        return json.loads((DATA / n).read_text(encoding="utf-8"))
    ins = {}
    for i in read("instructions.json")["instructions"]:
        ins.setdefault("%s_%s" % (i["apiName"], i["nameInApi"]), _instruction(i))
    mapping, by_name = {}, {}
    for t in read("mapping.json")["types"]:
        if not t.get("category"):
            continue
        c, e = t.get("collection") or {}, t.get("element") or {}
        m = MapType(type=t["type"], name=t.get("displayName") or "", category=t["category"],
                    api_type_id=c.get("typeId") or 0, api_path=c.get("apiPath") or "", api_name=c.get("apiName") or "",
                    func=c.get("func") or "", element_type_id=e.get("typeId") or 0,
                    type_count=e.get("capacity") or 0, driver=(t["category"] == "D"))
        mapping[m.type] = m
        if m.api_name and m.category == "R":
            by_name.setdefault((m.api_name + " " + m.func).rstrip(), m)
    groups = {g["apiName"]: {str(x["id"]): (x["name"], x["mode"]) for x in g["groups"]}
              for g in read("groups.json")["apis"]}
    return Tables(ins, mapping, by_name, groups, read("requests.json")["requests"],
                  read("filters.json")["anonymizationPatterns"])
