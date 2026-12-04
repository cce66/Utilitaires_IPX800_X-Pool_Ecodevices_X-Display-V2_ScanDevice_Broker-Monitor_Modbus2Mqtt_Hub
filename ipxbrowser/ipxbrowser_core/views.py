"""Vues JSON de la configuration pour l’interface : cartes de ressources, connecteurs, règles, scènes, partages, étiquettes."""
from __future__ import annotations

import json
import time
from collections import Counter

OPERATORS = {10: "AND", 20: "OR", 40: ">", 50: ">=", 60: "<", 70: "<=", 80: "==", 90: "!="}
ACTIONS = {1: "on", 2: "off", 3: "on/off", 4: "switch"}
CATEGORY_ORDER = ("virtual", "interface", "object")


UNIX_MIN, UNIX_MAX = 946684800, 4102444800        # 2000-01-01 .. 2100-01-01 (seuil de la notice IpxBrowser)


def unix_date(v):
    """Date/heure locale si une variable analogique brute (unité RAW/REAL) contient un horodatage Unix, sinon None."""
    if v.category == "ana" and not v.enumeration and v.unit in ("RAW", "REAL", "") and isinstance(v.value, (int, float)) \
            and not isinstance(v.value, bool) and UNIX_MIN <= v.value <= UNIX_MAX:
        return time.strftime("%d/%m/%Y %H:%M:%S", time.localtime(v.value))
    return None


def value_text(v) -> str:
    """Valeur affichée : on/off, valeur numérique arrondie, libellé d’énumération ou texte."""
    if v.category == "io":
        return "on" if v.value else "off"
    if v.category == "ana":
        if v.enumeration:
            label = next((l for val, l in v.enumeration if val == v.value), None)
            if label is not None:
                return label
        date = unix_date(v)
        if date:
            return date
        if isinstance(v.value, (int, float)) and v.nb_decimal is not None:
            return str(round(v.value, v.nb_decimal) if v.nb_decimal > 0 else int(round(v.value)))
    return "" if v.value is None else str(v.value)


def container_of(cfg, key: str):
    return cfg.containers.get(str(key).split("_")[0]) if key else None


def pretty_json(v):
    """Texte JSON indenté si une variable string contient du JSON (objet ou tableau), sinon None."""
    if v.category == "str" and isinstance(v.value, str) and v.value.lstrip()[:1] in ("{", "[") and len(v.value) <= 20000:
        try:
            return json.dumps(json.loads(v.value), indent=2, ensure_ascii=False)[:6000]
        except ValueError:
            return None
    return None


def variable_ref(cfg, v) -> dict:
    p = container_of(cfg, v.parent_key)
    out = {"id": v.id, "name": v.name, "category": v.category, "text": value_text(v)[:200], "unit": v.unit,
           "parent": {"key": p.key, "name": p.name, "type": p.type_name} if p else None}
    if unix_date(v):
        out["raw"] = v.value
    return out


def pastilles(cfg, v, container_key: str) -> list:
    """Pastilles d’interconnexion d’une variable, vue depuis la ressource container_key."""
    out = [{"kind": "link", "text": t, "ref": t.split(" ")[0]} for t in (v.in_link, v.out_link) if t]
    out += [{"kind": "rule", "text": t, "ref": t.split(" ")[0]} for t in v.rule_events + v.rule_src + v.rule_dst]
    if v.scene_ref:
        out.append({"kind": "scene", "text": "scn " + v.scene_ref, "ref": v.scene_ref})
    owner = bool(v.parent_key) and v.parent_key.split("_")[0] == container_key
    share = v.share_in or v.share_out
    if share:
        out.append({"kind": "share", "text": ("*" if owner else "") + "shr " + share, "ref": share})
    if v.tag_key:
        out.append({"kind": "tag", "text": ("*" if owner else "") + "tag " + v.tag_key, "ref": v.tag_key})
    return out


def variable_entry(cfg, v, function: str, container_key: str) -> dict:
    e = {"id": v.id, "name": v.name, "function": function or v.function, "category": v.category, "type": v.type_name,
         "text": value_text(v)[:300], "unit": v.unit, "virtual": v.virtual, "pastilles": pastilles(cfg, v, container_key),
         "access": "in" if v.in_access and not v.out_access else "out" if v.out_access and not v.in_access else ""}
    if unix_date(v):
        e["raw"] = v.value                                          # valeur brute, en infobulle
    pj = pretty_json(v)
    if pj:
        e["json"] = pj
    tags = []
    for tid in v.tag_ids:
        t, tv = cfg.tags.get(tid), cfg.variables.get(tid)
        if t is not None and tv is not None:
            tags.append({"ref": t.ref, "id": tid, "name": tv.name, "text": value_text(tv)[:100], "unit": tv.unit})
    if tags:
        e["tags"] = tags
    return e


def _scalar(v):
    return ", ".join(str(x) for x in v) if isinstance(v, list) else ("" if v is None else str(v))


MAX_CHILD_DEPTH = 2                                  # imbrication maximale des ressources enfants


def resource_view(cfg, r, container, depth: int = 0) -> dict:
    variables = []
    for fname, ids in r.variables.items():
        for vid in ids:
            v = cfg.variables.get(vid)
            if v is not None:
                variables.append(variable_entry(cfg, v, fname, container.key))
    children = []
    for k, ids in r.children.items():
        keys = [str(i) for i in ids if str(i) in cfg.containers]
        item = {"name": k, "keys": keys}
        if depth < MAX_CHILD_DEPTH:                          # ressources enfants intégrées dans la carte du parent
            item["cards"] = [card_view(cfg, cfg.containers[x], depth + 1) for x in keys]
        children.append(item)
    return {"key": r.key, "name": r.name, "group": r.group, "variables": variables,
            "parameters": {k: _scalar(v) for k, v in r.parameters.items()},
            "status": {k: _scalar(v) for k, v in r.status.items()}, "children": [c for c in children if c["keys"]]}


def card_view(cfg, c, depth: int = 0) -> dict:
    resources = cfg.resources(c.key)
    common = cfg.resource("%s_0_0" % c.key) if "0" in c.groups else None
    return {"key": c.key, "name": c.name, "type": c.type_name, "category": c.category, "child": c.child,
            "interconnected": cfg.is_interconnected(c), "errors": sorted({e.kind for e in cfg.errors if e.element_key == c.key}),
            "common": resource_view(cfg, common, c, depth) if common else None,
            "resources": [resource_view(cfg, r, c, depth) for r in resources]}


def tiles(cfg) -> dict:
    by = {k: Counter() for k in CATEGORY_ORDER}
    for c in cfg.containers.values():
        by.setdefault(c.category, Counter())[c.type_name] += 1
    return {"groups": {k: [{"type": t, "count": n} for t, n in sorted(by[k].items())] for k in by},
            "special": {"variables": len(cfg.variables), "free": len(cfg.free_containers()), "connectors": len(cfg.connectors),
                        "scenes": len(cfg.scenes), "rules": len(cfg.rules), "shares": len(cfg.shares), "tags": len(cfg.tags)}}


def connector_view(cfg, con) -> dict:
    return {"ref": con.ref, "id": con.id, "name": con.name, "type": con.link_type, "error": con.error, "actions": con.actions,
            "sources": [variable_ref(cfg, cfg.variables[i]) for i in con.sources if i in cfg.variables],
            "destinations": [variable_ref(cfg, cfg.variables[i]) for i in con.destinations if i in cfg.variables]}


def rule_view(cfg, r) -> dict:
    var = lambda i: variable_ref(cfg, cfg.variables[i]) if i in cfg.variables else None
    events = []
    for tok in r.inputs:
        if tok in cfg.variables:
            events.append({"kind": "variable", "variable": var(tok)})
        elif tok == 1:
            events.append({"kind": "not", "text": "not"})
        elif tok in OPERATORS:
            events.append({"kind": "operator", "text": OPERATORS[tok]})
        else:
            events.append({"kind": "unknown", "text": "élément supprimé ou incomplet (%s)" % tok})
    actions, cur = [], None
    for tok in r.outputs:
        if tok in cfg.variables:
            if cur is None:
                cur = {"action": "?", "variables": []}
                actions.append(cur)
            cur["variables"].append(var(tok))
        elif tok == 5:
            cur = {"action": "set", "variables": []}
            actions.append(cur)
        elif tok in ACTIONS:
            cur = {"action": ACTIONS[tok], "variables": []}
            actions.append(cur)
        else:
            actions.append({"action": "?", "variables": [], "text": "élément supprimé ou incomplet (%s)" % tok})
            cur = None
    for a in actions:
        if a["action"] == "set" and a["variables"]:
            a["source"], a["destinations"] = a["variables"][0], a["variables"][1:]
    scene = cfg.scenes.get(r.scene_ref + "_sc")
    return {"ref": r.ref, "name": r.name, "scene": {"ref": scene.ref, "name": scene.name} if scene else None,
            "enable": var(r.enable_id), "result": var(r.result_id), "errors": r.check_errors, "events": events, "actions": actions}


def scene_view(cfg, s) -> dict:
    rules = [cfg.rules.get(ref + "_rl") for ref in s.rule_refs]
    return {"ref": s.ref, "name": s.name, "connected": s.connected,
            "enable": variable_ref(cfg, cfg.variables[s.enable_id]) if s.enable_id in cfg.variables else None,
            "rules": [{"ref": r.ref, "name": r.name, "errors": r.check_errors,
                       "enable": variable_ref(cfg, cfg.variables[r.enable_id]) if r.enable_id in cfg.variables else None}
                      for r in rules if r is not None]}


def share_view(cfg, s) -> dict:
    v = cfg.variables.get(s.variable_id)
    hosts = [container_of(cfg, h) for h in s.hosts]
    return {"key": s.key, "kind": "share", "mode": s.mode, "direction": s.hosts_in_out,
            "variable": variable_ref(cfg, v) if v else None,
            "hosts": [{"key": h.key, "name": h.name, "type": h.type_name} for h in hosts if h is not None]}


def tag_view(cfg, t) -> dict:
    v = cfg.variables.get(t.variable_id)
    return {"ref": t.ref, "variable": variable_ref(cfg, v) if v else None,
            "strings": [variable_ref(cfg, cfg.variables[i]) for i in t.string_ids if i in cfg.variables]}


def node_card(cfg, node) -> dict:
    """Contenu complet d’un élément de chaîne (même structure que les cartes du sélecteur)."""
    if node.category == "resource":
        r = cfg.resource(node.key)
        c = cfg.container(r.container)
        return {"kind": "resource", "card": {"key": node.key, "name": r.name, "type": c.type_name, "category": c.category, "child": c.child,
                "interconnected": cfg.is_interconnected(c), "errors": sorted({e.kind for e in cfg.errors if e.element_key == c.key}),
                "common": None, "resources": [resource_view(cfg, r, c)]}}
    if node.category == "rule":
        return {"kind": "rule", "rule": rule_view(cfg, cfg.rules[node.key])}
    if node.category == "scene":
        return {"kind": "scene", "scene": scene_view(cfg, cfg.scenes[node.key])}
    if node.category == "connector":
        return {"kind": "connector", "connector": connector_view(cfg, cfg.connectors[node.key[:-3]])}
    if node.category == "share":
        return {"kind": "share", "share": share_view(cfg, next(x for x in cfg.shares.values() if x.key == node.key[:-4]))}
    return {"kind": "tag", "tag": tag_view(cfg, next(t for t in cfg.tags.values() if t.ref == node.key[:-4]))}


def chain_view(cfg, chain, limit: int = 30) -> dict:
    """Chaîne limitée à `limit` éléments de chaque côté du focus (les plus proches d’abord), avec le contenu de chaque élément."""
    order = {k: i for i, k in enumerate(chain.nodes)}
    up = sorted((n for n in chain.nodes.values() if n.rank < 0), key=lambda n: (-n.rank, order[n.key]))
    down = sorted((n for n in chain.nodes.values() if n.rank > 0), key=lambda n: (n.rank, order[n.key]))
    keep = {chain.focus} | {n.key for n in up[:limit]} | {n.key for n in down[:limit]}
    nodes = [n for n in sorted(chain.nodes.values(), key=lambda n: (n.rank, order[n.key])) if n.key in keep]
    loops = [l for l in chain.loops if l.start in keep and l.end in keep]
    return {"focus": chain.focus, "limit": limit, "limited": len(keep) < len(chain.nodes),
            "counts": {"upstream": len(up), "downstream": len(down), "loops": len(chain.loops)},
            "truncated": {"before": chain.truncated.get("<", False), "after": chain.truncated.get(">", False)},
            "nodes": [{"key": n.key, "name": n.name, "type": n.type_name, "category": n.category, "rank": n.rank, "way": n.way,
                       "loops": {str(k): v for k, v in n.loops.items() if any(l.key == k for l in loops)}, **node_card(cfg, n)} for n in nodes],
            "edges": [{"from": a, "to": b, "refs": r} for (a, b), r in chain.edges.items() if a in keep and b in keep],
            "loops": [{"key": l.key, "start": l.start, "end": l.end, "ref": l.ref, "members": [m for m in l.members if m in keep]} for l in loops]}
