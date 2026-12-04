"""Actualisation des valeurs de variables et des états depuis l’IPX800V5 (lecture seule, port de VariablesRefresh d’IpxBrowser).

Requêtes GET : core/io et core/ana (option filter_state), core/str, puis les APIs qui portent des états (option filter_id).
Si des variables apparaissent ou disparaissent, ou si le contenu d’une variable string de paramétrage change, la configuration
de l’IPX a changé : le résultat l’indique (configChanged) et la configuration doit être téléchargée à nouveau.
"""
from __future__ import annotations

import time

from .builder import decode_value

VARIABLE_REQUESTS = (("core", "io", "filter_state", "io"), ("core", "ana", "filter_state", "ana"), ("core", "str", "", "str"))


def _objects(resp) -> list:
    return [o for o in (resp if isinstance(resp, list) else [resp]) if isinstance(o, dict) and "_id" in o]


def apply_variables(cfg, objects, category: str) -> dict:
    changed = params = 0
    seen, added = set(), []
    for o in objects:
        v = cfg.variables.get(o["_id"])
        if v is None or v.category != category:
            added.append(o["_id"])
            continue
        seen.add(v.id)
        new = bool(o["on"]) if "on" in o else o.get("value", v.value)
        if new != v.value:
            changed += 1
            if category == "str" and v.in_access:
                params += 1
            v.value = new
        if category == "ana":
            if o.get("unit") not in (None, v.unit):
                v.unit = o["unit"]
            if o.get("nbdecimal") is not None:
                v.nb_decimal = o["nbdecimal"]
    removed = [i for i, v in cfg.variables.items() if v.category == category and i not in seen]
    return {"changed": changed, "paramsChanged": params, "added": added, "removed": removed}


def apply_statuses(cfg, fetch, errors: list) -> dict:
    by_api: dict = {}
    for ref in cfg.status_refs:
        by_api.setdefault((ref[0], ref[1]), []).append(ref)
    changed = updated = 0
    for (path, name), refs in by_api.items():
        try:
            objs = {o["_id"]: o for o in _objects(fetch(path, name, "filter_id"))}
        except Exception as e:                            # une API en erreur n’empêche pas les autres
            errors.append("%s/%s : %s" % (path, name, e))
            continue
        for _, _, key, gid, pname, pk, ins in refs:
            o = objs.get(int(key))
            c = cfg.containers.get(key)
            pair = c.groups[gid].status.get(pname) if c is not None and gid in c.groups else None
            if o is None or pair is None or o.get(pk) in (None, ""):
                continue
            new = decode_value(ins, o[pk])
            updated += 1
            if new != pair.value:
                pair.value = new
                changed += 1
    cfg._res_cache.clear()
    return {"changed": changed, "checked": updated, "apis": len(by_api)}


def refresh(cfg, fetch) -> dict:
    """fetch(chemin, nom, option) -> JSON décodé (lève une exception en cas d’échec). Met le modèle à jour sur place."""
    t0 = time.time()
    out = {"changed": 0, "byCategory": {}, "statusChanged": 0, "added": [], "removed": [], "paramsChanged": 0, "errors": []}
    for path, name, opt, category in VARIABLE_REQUESTS:
        if not any(v.category == category for v in cfg.variables.values()):
            continue                                        # aucune variable de ce type dans la configuration
        try:
            objects = _objects(fetch(path, name, opt))
        except Exception as e:
            raise RuntimeError("%s/%s : %s" % (path, name, e))
        r = apply_variables(cfg, objects, category)
        out["byCategory"][category] = r["changed"]
        out["changed"] += r["changed"]
        out["paramsChanged"] += r["paramsChanged"]
        out["added"] += r["added"]
        out["removed"] += r["removed"]
    st = apply_statuses(cfg, fetch, out["errors"])
    out["statusChanged"], out["statusChecked"] = st["changed"], st["checked"]
    out["configChanged"] = bool(out["added"] or out["removed"] or out["paramsChanged"])
    out["seconds"] = round(time.time() - t0, 3)
    out["at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    return out
