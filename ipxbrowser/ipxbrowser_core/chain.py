"""Découverte amont/aval à partir d’un élément « focus » (port de Module_Chain d’IpxBrowser 5.6.2).

Les éléments de la chaîne sont des ressources (clé <élément>_<groupe>_<filtre>), des règles (<réf>_rl) ou des scènes (<réf>_sc).
Ils sont reliés par des interconnexions : liens (connecteurs), règles (évènements, actions, sources), partages et étiquettes.
Chaque élément reçoit un rang (négatif en amont, positif en aval, 0 pour le focus) ; les boucles sont détectées et listées.
Le placement graphique de IpxBrowser n’est pas repris : seule la structure (éléments, rangs, relations, boucles) l’est.
"""
from __future__ import annotations

from dataclasses import dataclass, field

MAX_PER_SIDE = 300       # éléments découverts de chaque côté du focus
MAX_NODES = 500          # arrêt de la découverte au-delà
IO_ACTIONS = {1: "on", 2: "off", 3: "n/f", 4: "sw", 5: "src"}


@dataclass
class ChainNode:
    key: str
    name: str
    type_name: str
    category: str                      # resource / rule / scene / connector / share / tag
    way: str                           # "<" amont, ">" aval, "<>" focus
    rank: int = 0
    focus: bool = False
    discovered: bool = False
    before_same: list = field(default_factory=list)    # relations amont de même rang
    before_prev: list = field(default_factory=list)    # relations amont de rang voisin
    after_same: list = field(default_factory=list)
    after_next: list = field(default_factory=list)
    limiter: str = ""                  # règles : « Full » ou liste des actions à suivre
    path: list = field(default_factory=list)
    loops: dict = field(default_factory=dict)          # n° de boucle -> rôle (start / end / internal / member)

    @property
    def before(self) -> list:
        return _union(self.before_same, self.before_prev)

    @property
    def after(self) -> list:
        return _union(self.after_same, self.after_next)


@dataclass
class Loop:
    key: int
    start: str
    end: str
    ref: str
    members: list = field(default_factory=list)


@dataclass
class Chain:
    focus: str
    nodes: dict = field(default_factory=dict)
    loops: list = field(default_factory=list)
    edges: dict = field(default_factory=dict)          # (amont, aval) -> références des interconnexions
    truncated: dict = field(default_factory=dict)      # {"<": bool, ">": bool}
    missing: list = field(default_factory=list)        # clés d’éléments introuvables

    def upstream(self) -> list:
        return sorted((n for n in self.nodes.values() if n.rank < 0), key=lambda n: (n.rank, n.key))

    def downstream(self) -> list:
        return sorted((n for n in self.nodes.values() if n.rank > 0), key=lambda n: (n.rank, n.key))

    def to_dict(self) -> dict:
        return {"focus": self.focus,
                "nodes": [{"key": n.key, "name": n.name, "type": n.type_name, "category": n.category, "rank": n.rank,
                           "way": n.way, "before": n.before, "after": n.after, "loops": {str(k): v for k, v in n.loops.items()}}
                          for n in sorted(self.nodes.values(), key=lambda n: (n.rank, n.key))],
                "loops": [{"key": l.key, "start": l.start, "end": l.end, "ref": l.ref, "members": l.members} for l in self.loops],
                "edges": [{"from": a, "to": b, "refs": r} for (a, b), r in self.edges.items()],
                "truncated": {"before": self.truncated.get("<", False), "after": self.truncated.get(">", False)},
                "missing": self.missing}


def _union(a: list, b: list) -> list:
    return a + [x for x in b if x not in a]


def _add(lst: list, item) -> None:
    if item not in lst:
        lst.append(item)


def _add_csv(s: str, item: str) -> str:
    parts = s.split(",") if s else []
    if item not in parts:
        parts.append(item)
    return ",".join(parts)


class Discoverer:
    def __init__(self, cfg):
        self.cfg = cfg
        self.chain = Chain(focus="", truncated={"<": False, ">": False})
        self.nodes = self.chain.nodes
        self.count = {"<": 0, ">": 0}
        self.shares = {s.key: s for s in cfg.shares.values()}
        self.tags = {t.ref: t for t in cfg.tags.values()}
        self.cache = {}

    # ------------------------------------------------------------------ éléments
    def element(self, key):
        if key in self.cache:
            return self.cache[key]
        cfg, el = self.cfg, None
        if key.endswith("_lk") and key[:-3] in cfg.connectors:
            con = cfg.connectors[key[:-3]]
            el = (con.name or "Connector " + con.ref, "Connector", "connector")
        elif key.endswith("_shr") and any(x.key == key[:-4] for x in cfg.shares.values()):
            sh = next(x for x in cfg.shares.values() if x.key == key[:-4])
            el = (sh.name, "Share", "share")
        elif key.endswith("_tag") and any(t.ref == key[:-4] for t in cfg.tags.values()):
            t = next(t for t in cfg.tags.values() if t.ref == key[:-4])
            el = (t.name, "Tag", "tag")
        elif key.endswith("_rl") and key in cfg.rules:
            el = (cfg.rules[key].name, "rule", "rule")
        elif key.endswith("_sc") and key in cfg.scenes:
            el = (cfg.scenes[key].name, "scene", "scene")
        elif not key.endswith(("_rl", "_sc", "_lk", "_shr", "_tag")):
            r = cfg.resource(key)
            if r is not None:
                c = cfg.container(r.container)
                el = (r.name, c.type_name if c else "", "resource")
        self.cache[key] = el
        return el

    def common_keys(self, key: str) -> list:
        """Une variable du groupe commun (…_0_0) est rattachée aux ressources qui ont une interconnexion interne."""
        if not key or "_0_0" not in key:
            return [key] if key else []
        c = self.cfg.container(key[:-4])
        if c is not None and c.internal_connections:
            return ["%s_%s" % (c.key, x) for x in c.internal_connections.split(",")]
        return [key]

    # ------------------------------------------------------------------ création des éléments de chaîne
    def create_or_get(self, key, way, creator, ref):
        """Renvoie (élément, boucle) ou (None, False) si l’élément est introuvable ou la limite atteinte."""
        node, contain = self.nodes.get(key), False
        if node is not None:
            contain = True
        else:
            if self.count[way] >= MAX_PER_SIDE:
                self.chain.truncated[way] = True
                return None, False
            el = self.element(key)
            if el is None:
                _add(self.chain.missing, key)
                return None, False
            self.count[way] += 1
            node = ChainNode(key=key, name=el[0], type_name=el[1], category=el[2], way=way)
            self.nodes[key] = node
        return node, self.find_loops(creator, node, way, ref, contain)

    def check_loop_elements(self, keys: list) -> list:
        if len(keys) < 2:
            return []
        keep = [False] * len(keys)
        keep[0] = True
        for k in keys:
            if k and k in self.nodes:
                n = self.nodes[k]
                for y, ky in enumerate(keys):
                    if ky in n.after_same or ky in n.after_next:
                        keep[y] = True
        return [k for k, c in zip(keys, keep) if c]

    def find_loops(self, creator, node, way, ref, contain) -> bool:
        path = creator.path + [creator.key]
        loop, keys, new = False, [], None
        ref = ref.replace(".not", "")
        start, end = (creator.key, node.key) if way == "<" else (node.key, creator.key)
        if contain:
            if way != node.way:                                   # élément déjà découvert de l’autre côté du focus
                new, loop = Loop(0, start, end, ref), True
                keys = _union(creator.path, node.path)
            if not loop and node.key in path:                      # retour sur un élément du chemin de découverte
                new, loop = Loop(0, start, end, ref), True
                keys = path[path.index(node.key) + 1:-1]
        if not loop:
            node.path = _union(node.path, path)
            return False
        keys = [k for k in keys if k not in (node.key, creator.key)]
        keys = self.check_loop_elements([new.start] + keys + [new.end])
        keys = [k for k in keys if k not in (node.key, creator.key)]
        known = next((l for l in self.chain.loops if (l.ref, l.start, l.end) == (new.ref, new.start, new.end)), None)
        if known is not None:
            known.members = _union(known.members, keys)
            keys, loop_obj = known.members, known
        else:
            new.key = len(self.chain.loops) + 1
            new.members = list(keys)
            self.chain.loops.append(new)
            loop_obj = new
            s = self.nodes[new.start]
            if new.start == new.end:
                s.loops[new.key] = "internal"
            else:
                s.loops[new.key] = "start"
                self.nodes[new.end].loops[new.key] = "end"
        for k in keys:
            if k in self.nodes:
                self.nodes[k].loops.setdefault(loop_obj.key, "member")
        return True

    def link(self, node, way, offset, creator, ref=""):
        """UpdateBeforeAfterKeys : relation entre l’élément et son créateur ; le rang n’est fixé qu’à la première découverte."""
        if way == "<":
            if offset == 1:
                _add(creator.before_prev, node.key)
                _add(node.after_next, creator.key)
                rank = creator.rank - 1
            else:
                _add(creator.before_same, node.key)
                _add(node.after_same, creator.key)
                rank = creator.rank or -1
            edge = (node.key, creator.key)
        else:
            if offset == 1:
                _add(creator.after_next, node.key)
                _add(node.before_prev, creator.key)
                rank = creator.rank + 1
            else:
                _add(creator.after_same, node.key)
                _add(node.before_same, creator.key)
                rank = creator.rank or 1
            edge = (creator.key, node.key)
        if not node.discovered:
            node.rank, node.discovered = rank, True
        if ref:
            _add(self.chain.edges.setdefault(edge, []), ref)

    def by_connector(self, var, way, creator, conn_ref):
        for key in self.common_keys(var.parent_key):
            node, loop = self.create_or_get(key, way, creator, conn_ref + "_lk")
            if node is None or loop:
                continue
            if way == "<":
                _add(creator.before_prev, node.key)
                _add(node.after_next, creator.key)
                rank = creator.rank - 1
                if not node.focus and node.rank > rank:
                    node.rank = rank
                edge = (node.key, creator.key)
            else:
                _add(creator.after_next, node.key)
                _add(node.before_prev, creator.key)
                rank = creator.rank + 1
                node.limiter = "Full"
                if not node.focus and node.rank < rank:
                    node.rank = rank
                edge = (creator.key, node.key)
            _add(self.chain.edges.setdefault(edge, []), "link " + conn_ref)

    def by_rule(self, element_key, way, rule_ref, rule_type, index, var, rule_node):
        text, offset = "%s %s%s" % (rule_ref, rule_type, index), 0       # offset : valeur conservée d’un tour à l’autre (comme IpxBrowser)
        for key in self.common_keys(element_key):
            node, loop = self.create_or_get(key, way, rule_node, text)
            if node is None:
                continue
            if rule_type == "scene":
                offset = 1 if way == "<" else offset
            elif rule_type in ("evt", "src"):
                offset = 1 if way == "<" and var.out_access else offset
            else:
                offset = 1 if way == ">" and var.in_access else offset
            if not loop:
                self.link(node, way, offset, rule_node, text)

    def by_share_or_tag(self, key, way, offset, creator, text):
        node, loop = self.create_or_get(key, way, creator, text)
        if node is not None and not loop:
            self.link(node, way, offset, creator, text)

    def rule_node_by_variable(self, way, text, var, creator):
        ref, kind = text.split(" ")[0], text.split(" ")[1]
        node, loop = self.create_or_get(ref + "_rl", way, creator, text)
        if node is None:
            return
        offset = 0
        if kind[:3] == "evt":
            if way == ">":
                offset = 1 if var.out_access else 0
                if not loop:
                    self.link(node, ">", offset, creator, text.replace(".not", ""))
                node.limiter = "Full"
        elif kind[:3] == "src":
            if way == ">":
                if node.limiter != "Full":
                    node.limiter = _add_csv(node.limiter, kind)
                offset = 1 if var.out_access else 0
                if not loop:
                    self.link(node, ">", offset, creator, text)
        elif way == "<":
            if node.limiter != "Full":
                node.limiter = _add_csv(node.limiter, kind)
            offset = 1 if var.in_access else 0
            if not loop:
                self.link(node, "<", offset, creator, text)

    # ------------------------------------------------------------------ découverte
    def discover_variable(self, v, way, function, creator):
        if not v.connected:
            return
        before, after = creator.way in ("<>", "<"), creator.way in ("<>", ">")
        if function and function.endswith("."):                        # variable affichée dans une ressource hôte
            if function.endswith("_tag.") and before:
                self.discover_tag(v.tag_key, "<", True, v, creator)
            elif function.endswith("_in .") and before:
                self.discover_share(v.share_out, "<", True, v, creator)
            elif function.endswith("_out.") and after:
                self.discover_share(v.share_in, ">", True, v, creator)
            if function.endswith(("_tag.", "_in .", "_out.")):
                return
        if before:
            if v.in_link:
                self.discover_connector(v.in_link.split(" ")[0], "<", v, creator)
            for t in v.rule_dst:
                self.rule_node_by_variable("<", t, v, creator)
            if v.share_in:
                self.discover_share(v.share_in, "<", False, v, creator)
        if after:
            if v.out_link:
                self.discover_connector(v.out_link.split(" ")[0], ">", v, creator)
            for t in v.rule_events + v.rule_src:
                self.rule_node_by_variable(">", t, v, creator)
            if v.tag_key:
                self.discover_tag(v.tag_key, ">", False, v, creator)
            if v.share_out:
                self.discover_share(v.share_out, ">", False, v, creator)
        for tid in v.tag_ids:                                          # étiquettes contenues dans cette variable string
            tv = self.cfg.variables.get(tid)
            if tv is not None:
                self.discover_variable(tv, way, tv.name + "_tag.", creator)

    def discover_connector(self, ref, way, var, creator):
        con = self.cfg.connectors.get(ref)
        if con is None:
            return
        for vid in (con.sources if way == "<" else con.destinations):
            v = self.cfg.variables.get(vid)
            if v is not None:
                self.by_connector(v, way, creator, ref)

    def discover_share(self, key, way, host, var, creator):
        s = self.shares.get(key)
        if s is None:
            return
        offset = 1 if (s.hosts_in_out == "in" and var.out_access) or (s.hosts_in_out == "out" and var.in_access) else 0
        keys = []
        if host:
            if (way == "<" and s.hosts_in_out == "in") or (way == ">" and s.hosts_in_out == "out"):
                keys = [var.parent_key]
        elif (way == "<" and s.hosts_in_out == "out") or (way == ">" and s.hosts_in_out == "in"):
            keys = list(s.hosts)
        for k in keys:
            self.by_share_or_tag(k, way, offset, creator, "%s %s" % (s.mode, s.key))

    def discover_tag(self, key, way, host, var, creator):
        t = self.tags.get(key)
        if t is None:
            return
        offset, text = (1 if var.out_access else 0), "tag " + t.ref
        if host:
            if way == "<" and var.parent_key:
                self.by_share_or_tag(var.parent_key, way, offset, creator, text)
        elif way == ">":
            for sid in t.string_ids:
                sv = self.cfg.variables.get(sid)
                if sv is not None and sv.parent_key:
                    self.by_share_or_tag(sv.parent_key, way, offset, creator, text)

    def discover_resource(self, node):
        r = self.cfg.resource(node.key)
        if r is None:
            return
        for fname, ids in r.variables.items():
            for vid in ids:
                v = self.cfg.variables.get(vid)
                if v is not None:
                    self.discover_variable(v, node.way, fname, node)

    def discover_rule(self, node):
        cfg, way = self.cfg, node.way
        rule = cfg.rules[node.key]
        if way == "<>":
            node.limiter = "Full"
        scene = cfg.scenes.get(rule.scene_ref + "_sc")
        if way in ("<>", "<"):
            if scene is not None and scene.connected:
                self.by_rule(rule.scene_ref + "_sc", "<", rule.ref, "scene", "", None, node)
            ev = cfg.variables.get(rule.enable_id)
            if ev is not None:
                self.discover_variable(ev, "<", "", node)
            index = 0
            for tok in rule.inputs:
                v = cfg.variables.get(tok)
                if v is not None:
                    index += 1
                    self.by_rule(v.parent_key, "<", rule.ref, "evt", str(index), v, node)
        if way in ("<>", ">") and node.limiter == "Full":
            rv = cfg.variables.get(rule.result_id)
            if rv is not None:
                self.discover_variable(rv, ">", "", node)
        if rule.outputs:
            limiter = ""
            if (node.limiter not in ("Full", "")) or way == "<":
                limiter = node.limiter.replace("src", "")
            action, index = "", 0
            for tok in rule.outputs:
                if tok in IO_ACTIONS:
                    action = IO_ACTIONS[tok]
                    continue
                if action != "set":
                    index += 1
                v = cfg.variables.get(tok)
                if v is not None:
                    if action == "src":
                        if way == "<>" or (way == "<" and "set%d" % index in node.limiter):
                            self.by_rule(v.parent_key, "<", rule.ref, action, str(index), v, node)
                    elif action == "set":
                        if (node.limiter == "Full" or str(index) in limiter) and way in ("<>", ">"):
                            self.by_rule(v.parent_key, ">", rule.ref, action, str(index), v, node)
                    elif node.limiter == "Full" and way in ("<>", ">"):
                        self.by_rule(v.parent_key, ">", rule.ref, action, str(index), v, node)
                if action == "src":
                    action = "set"

    def discover_scene(self, node):
        cfg, way = self.cfg, node.way
        scene = cfg.scenes[node.key]
        if way in ("<>", "<"):
            ev = cfg.variables.get(scene.enable_id)
            if ev is not None:
                self.discover_variable(ev, "<", "", node)
        if way in ("<>", ">") and ((scene.connected and scene.rule_refs) or way == "<>"):
            for rref in scene.rule_refs:
                rnode, loop = self.create_or_get(rref + "_rl", ">", node, "%s_sc" % scene.ref)
                if rnode is not None:
                    rnode.limiter = "Full"
                    if not loop:
                        self.link(rnode, way, 1, node, "scn " + scene.ref)

    def discover_interconnection(self, node):
        """Focus sur un connecteur, un partage ou une étiquette : éléments reliés en amont et en aval."""
        cfg = self.cfg
        up, down, ref = [], [], ""
        if node.category == "connector":
            con = cfg.connectors[node.key[:-3]]
            ref = "link " + con.ref
            up = [v for i in con.sources for v in [cfg.variables.get(i)] if v]
            down = [v for i in con.destinations for v in [cfg.variables.get(i)] if v]
            up_keys = [k for v in up for k in self.common_keys(v.parent_key)]
            down_keys = [k for v in down for k in self.common_keys(v.parent_key)]
        elif node.category == "share":
            sh = next(x for x in cfg.shares.values() if x.key == node.key[:-4])
            v = cfg.variables.get(sh.variable_id)
            ref = "%s %s" % (sh.mode, sh.key)
            owner = self.common_keys(v.parent_key) if v is not None else []
            up_keys, down_keys = (owner, list(sh.hosts)) if sh.hosts_in_out == "in" else (list(sh.hosts), owner)
        else:
            t = next(t for t in cfg.tags.values() if t.ref == node.key[:-4])
            v = cfg.variables.get(t.variable_id)
            ref = "tag " + t.ref
            up_keys = self.common_keys(v.parent_key) if v is not None else []
            down_keys = [sv.parent_key for sid in t.string_ids for sv in [cfg.variables.get(sid)] if sv is not None and sv.parent_key]
        for keys, way in ((up_keys, "<"), (down_keys, ">")):
            for key in dict.fromkeys(keys):
                n, loop = self.create_or_get(key, way, node, ref)
                if n is not None and not loop:
                    self.link(n, way, 1, node, ref)

    def run(self, focus_key: str) -> Chain:
        el = self.element(focus_key)
        if el is None:
            raise KeyError("élément introuvable : %s" % focus_key)
        self.chain.focus = focus_key
        node = ChainNode(key=focus_key, name=el[0], type_name=el[1], category=el[2], way="<>", focus=True, discovered=True)
        self.nodes[focus_key] = node
        read = 0
        order = list(self.nodes.values())
        while read < len(self.nodes):
            order = list(self.nodes.values())
            node = order[read]
            read += 1
            if node.category in ("connector", "share", "tag"):
                self.discover_interconnection(node)
            elif node.category == "rule":
                self.discover_rule(node)
            elif node.category == "scene":
                self.discover_scene(node)
            else:
                self.discover_resource(node)
            if len(self.nodes) > MAX_NODES:
                self.chain.truncated["<"] = self.chain.truncated[">"] = True
                break
        return self.chain


def discover(cfg, focus_key: str) -> Chain:
    """Chaîne amont/aval de l’élément focus : ressource (<id>_<groupe>_<filtre>), règle (<réf>_rl), scène (<réf>_sc),
    connecteur (<réf>_lk), partage (<clé>_shr) ou étiquette (<réf>_tag)."""
    return Discoverer(cfg).run(focus_key)
