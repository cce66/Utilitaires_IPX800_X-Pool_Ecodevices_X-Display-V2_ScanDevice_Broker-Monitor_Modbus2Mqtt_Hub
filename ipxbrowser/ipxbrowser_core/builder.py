"""Construction du modèle à partir d’une configuration lue (port de LoadIpxConfig d’IpxBrowser 5.6.2)."""
from __future__ import annotations

import datetime
import time

from .model import (Config, ConfigError, Connector, Container, Group, Pair, Rule, Scene, Share, Tag, Variable,
                    ref_of, type_of)
from .rawconfig import RawConfig
from .tables import Instruction, Tables, load_tables

VARIABLE_APIS = {"io": ("io", "IO"), "ana8": ("ana", "Analog 8"), "ana16": ("ana", "Analog 16"),
                 "ana32": ("ana", "Analog 32"), "str32": ("str", "String 32"), "str64": ("str", "String 64"),
                 "str128": ("str", "String 128"), "str256": ("str", "String 256"), "str512": ("str", "String 512")}
RULE_0_ID = 10616832                      # identifiant de la règle de référence 0
DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
SET_VAL = 5
IO_ACTIONS = {1: "on", 2: "off", 3: "n/f", 4: "sw"}
TYPE_NAMES = {131071: "io", 262143: "ana8", 327679: "ana16", 393215: "ana32", 589823: "str32",
              655359: "str64", 720895: "str128", 786431: "str256", 851967: "str512"}


def _items(v) -> list:
    return list(v) if isinstance(v, list) else [v]


def _int(x):
    try:
        return int(x)
    except (TypeError, ValueError):
        return None


def decode_value(ins: Instruction, v):
    """Décodage d’un paramètre ou d’un status : énumération ou décodeur de la table des consignes."""
    def one(x):
        n = _int(x)
        if n is None:
            return x
        if ins.enum_kind == "map" and "," in ins.enum_raw:
            return next((label for value, label in ins.enum_map if value == n), str(n))
        if ins.enum_kind == "list":
            parts = [p.strip() for p in ins.enum_raw.split(",")]
            return parts[n] if 0 <= n < len(parts) else str(n)
        if ins.enum_kind == "decoder":
            if ins.enum_raw == "Decoder_PlanningTime":
                if n > 61439:
                    return "_"
                return "%s %02d:%02d" % (DAYS[(n // 10000) % 7], (n % 10000) // 60, (n % 10000) % 60)
            if ins.enum_raw == "Decoder_PlanningDate":
                if n <= 0:
                    return "_"
                return datetime.datetime.fromtimestamp(n, datetime.timezone.utc).strftime("%Y-%m-%d %H:%M")
            if ins.enum_raw == "Decoder_VariableTypeName":
                return TYPE_NAMES.get(n, x)
        return x
    if ins.enum_kind in ("", "flag", "text") or (ins.enum_kind == "map" and "," not in ins.enum_raw):
        return v
    return [one(x) for x in v] if isinstance(v, list) else one(v)


EVENT_ERRORS = ("incomplete configuration", "io/ana mixed", "ana operator missing", "variable(s) missing",
                "more than 3 items in ana events list", "AND or OR missing")
ACTION_ERRORS = ("incomplete configuration", "io/ana mixed", "action missing", "variable(s) missing")
IO_OPERATORS, ANA_OPERATORS = (10, 20), (40, 50, 60, 70, 80, 90)


def check_rule_events(variables: dict, items: list) -> list:
    """Syntaxe de l’interpréteur d’évènements (Rule_EventsChecking) : liste des erreurs, vide si correct."""
    if not items:
        return ["events list empty"]
    flags, etype, need = set(), 0, False
    for idx, tok in enumerate(items):
        v = variables.get(tok)
        if v is not None:
            if v.category == "io":
                if need:
                    flags.add(5)
                etype = etype or 1
                if etype != 1:
                    flags.add(1)
            elif v.category == "ana":
                if idx > 2:
                    flags.add(4)
                else:
                    if need:
                        flags.add(2)
                    etype = etype or 2
                if etype != 2:
                    flags.add(1)
            need = True
        elif tok == 1:                                  # not : préfixe de la variable suivante
            if need:
                flags.add(5)
            etype = etype or 1
            if etype != 1:
                flags.add(1)
            need = False
        elif tok in IO_OPERATORS + ANA_OPERATORS:
            kind = 1 if tok in IO_OPERATORS else 2
            if not need:
                flags.add(3)
            etype = etype or kind
            if etype != kind:
                flags.add(1)
            need = False
        else:                                           # élément supprimé ou configuration incomplète
            if need:
                flags.add(5 if etype == 1 else 2)
            flags.add(0)
            need = True
    if not need and etype == 1:
        flags.add(3)
    return ["events list : " + ", ".join(EVENT_ERRORS[i] for i in sorted(flags))] if flags else []


def check_rule_actions(variables: dict, items: list) -> list:
    """Syntaxe du générateur d’actions (Rule_ActionsChecking)."""
    if not items:
        return []
    flags, atype, index = set(), 0, 0
    for tok in items:
        v = variables.get(tok)
        if v is not None:
            kind = {"io": 1, "ana": 2}.get(v.category)
            if kind:
                if atype == 0:
                    atype, index = kind, 1
                    flags.add(2)
                if atype != kind:
                    flags.add(1)
            index += 1
        elif tok in (1, 2, 3, 4, 5):
            if (atype == 1 and index < 2) or (atype == 2 and index < 3):
                flags.add(3)
            index, atype = 1, (2 if tok == 5 else 1)
        else:
            if atype == 0:
                flags.add(2)
            index += 1
            flags.add(0)
    if (atype == 1 and index < 2) or (atype == 2 and index < 3):
        flags.add(3)
    return ["action list : " + ", ".join(ACTION_ERRORS[i] for i in sorted(flags))] if flags else []


class _NoApi:
    def __init__(self, key, api_path, api_name, type_name, func, name):
        self.key, self.api_path, self.api_name, self.type_name, self.func, self.name = \
            key, api_path, api_name, type_name, func, name
        self.vars: dict = {}


class Builder:
    def __init__(self, raw: RawConfig, tables: "Tables | None" = None):
        self.raw, self.t = raw, tables or load_tables()
        self.cfg = Config(raw.header)
        self.instr = dict(self.t.instructions)
        self.tag_strings: dict = {}
        self.unparented: list = []

    # ------------------------------------------------------------------ orchestration
    def build(self) -> Config:
        t0 = time.time()
        cfg, orphans_done = self.cfg, False
        for api in sorted(self.raw.apis, key=lambda a: a.path in ("x-link", "rule-engine")):      # tri stable : les API ajoutées en fin de fichier passent avant les connecteurs
            items = api.response if isinstance(api.response, list) else ([api.response] if isinstance(api.response, dict) else [])
            if api.name == "connector" and not orphans_done:
                self.orphan_variables()
                orphans_done = True
            if items:
                cfg.apis.append((api.path, api.name, api.option))
                if api.name == "info":
                    cfg.info = items[0]
                else:
                    root = "core" if api.path.startswith("core") else api.path
                    if root == "core":
                        self.load_variables(api.name, items)
                    elif root == "x-link":
                        self.load_connectors(items)
                    elif root == "rule-engine":
                        self.load_scene_rule(api.name, items)
                    elif root not in ("ihm", "widget", ""):
                        self.load_resources(api.path, api.name, items)
                if api.upgrade:
                    self.error("collection", "ipx collection", "1", api.path, api.name)
        if not orphans_done:
            self.orphan_variables()
        self.load_tags()
        self.refresh_connected()
        self.scene_rule_interconnection()
        self.refresh_connected()
        for c in cfg.containers.values():
            self.group_interconnections(c)
        cfg.load_seconds = round(time.time() - t0, 3)
        cfg.unparented_variables = list(self.unparented)
        return cfg

    def refresh_connected(self):
        """Une variable est interconnectée si elle a un lien, une règle, un partage ou une étiquette."""
        for v in self.cfg.variables.values():
            if (v.in_link or v.out_link or v.rule_events or v.rule_src or v.rule_dst or v.share_in or v.share_out
                    or v.tag_key or v.tag_ids):
                v.connected = True

    def error(self, level, kind, key, name, api="", child_value="", child_name=""):
        self.cfg.errors.append(ConfigError(level, kind, str(key), name, api, child_value, child_name))

    # ------------------------------------------------------------------ variables
    def load_variables(self, api_name, items):
        cfg = self.cfg
        if api_name == "unit":
            for o in items:
                cfg.units[o.get("_num")] = o.get("unit", "")
            return
        if api_name not in VARIABLE_APIS:
            return
        category, type_name = VARIABLE_APIS[api_name]
        for o in items:
            v = Variable(id=o["_id"], api=api_name, category=category, type_name=type_name, name=o.get("name", ""),
                         link0=o.get("link0", 0), link1=o.get("link1", 0), value=o.get("on", o.get("value")))
            cfg.variables[v.id] = v
            lt = type_of(v.link0)
            if lt in (0, 160):
                v.in_access = True
            else:
                v.parent_id, v.parent_type_id = str(v.link0), lt
                if lt == 162:                              # Result d’une règle
                    v.parent_key, v.function, v.parent_type_name = "%d_rl" % ref_of(v.link0), "Result", "rule"
            lt = type_of(v.link1)
            if lt in (0, 160):
                v.out_access = True
            else:
                v.parent_id, v.parent_type_id = str(v.link1), lt
                if lt in (161, 162):                       # Enable d’une scène ou d’une règle
                    suffix = "rl" if lt == 162 else "sc"
                    v.parent_key, v.function = "%d_%s" % (ref_of(v.link1), suffix), "Enabled"
                    v.parent_type_name = "rule" if lt == 162 else "scene"
            if category == "io":
                v.virtual = bool(o.get("virtual"))
            elif category == "ana":
                v.unit, v.nb_decimal, v.virtual = o.get("unit", ""), o.get("nbdecimal"), bool(o.get("virtual"))
            else:
                v.virtual = v.link0 == 0 and v.link1 == 0
                param = v.link0 == 0 or type_of(v.link0) == 16     # entrée ou Formula
                if param and v.parent_type_id in (16, 17, 18) and str(v.value).count("$") > 1:
                    self.variable_tag(v)
            if v.virtual:
                v.parent_key, v.parent_id, v.parent_type_name, v.function = "%d_1_0" % v.id, str(v.id), type_name, "virtual"
                self.add_virtual(v)

    def variable_tag(self, v: Variable):
        """Étiquettes : $<id>$ dans une variable string de Function, Push ou Mail (5 ou 6 chiffres)."""
        ids = []
        for piece in str(v.value).split("$")[1:]:
            if len(piece) in (5, 6) and piece.isdigit() and int(piece) >= 65536 and int(piece) not in ids:
                ids.append(int(piece))
        if ids:
            v.tag_ids, v.connected = ids, True
            self.tag_strings[v.id] = ids

    def add_virtual(self, v: Variable):
        c = Container(key=str(v.id), name=v.name, type_name=v.type_name, category="virtual")
        g = Group(key="1", mode="all")
        g.variables["virtual"] = Pair("virtual", v.id)
        c.groups["1"] = g
        self.cfg.containers.setdefault(c.key, c)
        if v.type_name not in self.cfg.interface_types:
            self.cfg.interface_types.append(v.type_name)

    # ------------------------------------------------------------------ ressources
    def instruction(self, api_name, func, key, val, items):
        """Port de LoadOrCreateInstructionObject : renvoie (consigne, erreur_d_identification)."""
        k = "%s_%s" % (api_name, key)
        if k in self.instr:
            ins = self.instr[k]
            if ins.func_flag and func:
                ins = self.instr.get("%s %s_%s" % (api_name, func, key), ins)
            return ins, ins.display.startswith("->")
        et = 0
        first = _int(items[0]) if items else None
        if key.endswith("_id") and first is not None and first >= 65536:
            et = 1 if type_of(first) < 13 else (4 if "evel2_id" in key else 2)
        ins = Instruction(api=api_name, name=key, element_type=et, display="->" + key)
        self.instr[k] = ins
        self.cfg.unknown_instructions[k] = ins
        return ins, True

    def type_name_of(self, element_id: int, api_name: str, func: str) -> str:
        if func:
            m = self.t.by_name.get("%s %s" % (api_name, func))
            return m.name if m else "%s %s" % (api_name, func)
        m = self.t.mapping.get(type_of(element_id))
        return m.name if m and m.name else "!%d" % type_of(element_id)

    def group_of(self, c: Container, ins: Instruction) -> Group:
        g = c.groups.get(ins.group_id)
        if g is None:
            g = c.groups[ins.group_id] = Group(key=ins.group_id, mode=ins.group_mode, name=ins.group_name)
        return g

    def load_resources(self, api_path, api_name, items, no_api=False):
        cfg = self.cfg
        category = "object" if api_path == "object" else "interface"
        for o in items:
            key = str(o["_id"])
            name = o.get("name") or ""
            if not name:
                name = "%s.%d" % (api_name, ref_of(o["_id"])) if api_name in ("parsing", "sending") else api_name
            func = o.get("func") or ""
            c = Container(key=key, name=name, type_name=self.type_name_of(o["_id"], api_name, func),
                          category=category, api_path=api_path, api_name=api_name)
            known = cfg.object_types if category == "object" else cfg.interface_types
            if c.type_name not in known:
                known.append(c.type_name)
            self.fill_container(c, api_path, api_name, key, name, o, no_api)
            cfg.containers.setdefault(key, c)

    def fill_container(self, c, api_path, api_name, key, name, o, no_api):
        """Applique les consignes aux composants d’un élément d’API (paramètres, états, variables, ressources enfants)."""
        cfg = self.cfg
        func = o.get("func") or ""
        for pk, val in o.items():
            if pk in ("_id", "func", "errorStatus") or (pk == "name" and "%s_name" % api_name not in self.instr):
                continue
            if val is None or val == "":
                continue
            items_l = _items(val)
            ins, err = self.instruction(api_name, func, pk, val, items_l)
            if err:
                if no_api:
                    self.error("identification", "API missing", key, name, api_name, val, pk)
                else:
                    self.error("identification", "Instruction missing", key, name, api_name, val, pk)
            if ins.element_type >= 9:
                continue
            g = self.group_of(c, ins)
            if ins.list_limit != "":
                i = len(items_l) - 1
                while i >= 0 and (str(items_l[i]) == ins.list_limit or str(items_l[i]) == ""):
                    i -= 1
                g.ubound_limit = i
            if ins.extern == "":
                pname = ins.display
            else:
                pname = ins.display + ("_in ." if ins.extern == "in" else "_out.")
                if g.ubound_limit == 0:
                    g.ubound_limit = 1
            if ins.element_type == 0:
                g.parameters[pname] = Pair(pname, decode_value(ins, val))
            elif ins.element_type == 5:
                g.status[pname] = Pair(pname, decode_value(ins, val))
                cfg.status_refs.append((api_path, api_name, key, ins.group_id, pname, pk, ins))
            elif ins.element_type == 1:
                g.variables[pname] = Pair(pname, val)
                self.update_links(ins, c, g, pname, items_l, "1", api_name)
            elif ins.element_type == 2:
                g.children[pname] = Pair(pname, val)
                c.child = True
                self.update_links(ins, c, g, pname, items_l, "2", api_name)
        for g in c.groups.values():                        # limitation des listes
            if g.ubound_limit is not None:
                for coll in (g.parameters, g.variables, g.children):
                    for p in coll.values():
                        if isinstance(p.value, list):
                            p.value = p.value[:g.ubound_limit + 1] if g.ubound_limit >= 0 else []
        last = list(c.groups.values())[-1] if c.groups else None
        c.multi = len(c.groups) > 1 or (last is not None and last.mode != "all")

    def update_links(self, ins, c, g, pname, items, kind, api_name):
        """Affecte les variables (ou ressources enfants) de la paire à leur ressource parente."""
        cfg = self.cfg
        no_assigned = c.type_name == "Mail" and pname == "Receiver_in ."
        for idx, item in enumerate(items):
            if item not in (0, "0", ""):
                if ins.common:
                    pkey = "%s_0_0" % c.key
                elif g.mode == "id":
                    pkey = "%s_%s_%s" % (c.key, ins.group_id, item)
                elif g.mode == "idx":
                    pkey = "%s_%s_%d" % (c.key, ins.group_id, idx + 1)
                else:
                    pkey = "%s_%s_0" % (c.key, ins.group_id)
                if kind == "1":
                    v = cfg.variables.get(item)
                    if v is not None:
                        if ins.extern == "":
                            v.function, v.parent_key, v.parent_type_name = ins.display, pkey, c.type_name
                        else:
                            self.create_share(v, ins.extern, pkey)
                            no_assigned = False
                        if ins.enum_kind == "map" and "," in ins.enum_raw:
                            v.enumeration = ins.enum_map
                    elif ins.extern:
                        self.error("configuration", "Assigned variable missing", c.key, c.name, api_name, item, ins.display)
                    else:
                        self.error("configuration", "Variable missing", c.key, c.name, api_name, item, ins.display)
                else:
                    child = cfg.containers.get(str(item))
                    if child is not None:
                        child.parent_key = pkey
            elif idx == 0 and ins.extern and kind == "1" and c.type_name != "Mail":
                self.error("configuration", "No assigned variable", c.key, c.name, api_name, item, ins.display)
        if no_assigned:
            self.error("configuration", "No assigned variable", c.key, c.name, api_name, 0, ins.display)

    def create_share(self, v: Variable, in_out: str, host_key: str):
        cfg, key = self.cfg, "%dshr" % v.id
        s = cfg.shares.get(key)
        if s is None:
            s = Share(key=str(len(cfg.shares) + 1), variable_id=v.id, name=v.name, mode="shr", hosts_in_out=in_out)
            cfg.shares[key] = s
            v.connected = True
        elif host_key in s.hosts:
            return
        s.hosts.append(host_key)
        if s.hosts_in_out == "out":
            v.share_in = s.key
        else:
            v.share_out = s.key

    # ------------------------------------------------------------------ variables orphelines
    def parent_container_id(self, parent_id: int, parent_type_id: int) -> int:
        """Identifiant de la ressource (API) qui correspond à l’élément parent indiqué par link0/link1.
        Éléments des API génériques et drivers : (type de l’API << 16) + référence (interprétation de GetParentIdOfVariable)."""
        m = self.t.mapping.get(parent_type_id)
        if m and m.func:
            return m.api_type_id * 65536 + ref_of(parent_id)
        if m and m.driver and m.api_type_id:
            return m.api_type_id * 65536 + ref_of(parent_id) // max(m.type_count, 1)
        return parent_id

    def orphan_variables(self):
        cfg, no_api = self.cfg, {}
        for v in cfg.variables.values():
            if v.parent_key:
                continue
            pid = _int(v.parent_id)
            if not pid:
                self.unparented.append(v.id)
                continue
            m = self.t.mapping.get(v.parent_type_id)
            parts = v.name.split("]")
            name, fname = (parts[0][1:], parts[1]) if len(parts) > 1 else (parts[0], parts[0])
            v.function = fname
            v.parent_type_name = m.name if m and m.api_type_id else "!%d" % v.parent_type_id
            key = str(self.parent_container_id(pid, v.parent_type_id))
            rec = no_api.get(key)
            if rec is None:
                rec = no_api[key] = _NoApi(key, m.api_path if m else "", (m.api_name if m and m.api_name else v.parent_type_name),
                                           v.parent_type_name, m.func if m else "", name)
            rec.vars.setdefault(fname, []).append(v.id)
        for rec in no_api.values():
            c = cfg.containers.get(rec.key)
            if c is not None:                              # ressource connue : variables « fantômes »
                by_name = {}
                for fname, ids in rec.vars.items():        # API sans identifiants (Ecodevice3) : rattachement par nom de fonction
                    ins = self.instr.get("%s_%s_id" % (rec.api_name, fname))
                    if ins is not None and ins.by_name:
                        by_name[fname] = ids
                if by_name:
                    self.fill_container(c, c.api_path, c.api_name, c.key, c.name,
                                        {f + "_id": (ids if len(ids) > 1 else ids[0]) for f, ids in by_name.items()}, False)
                    rec.vars = {f: ids for f, ids in rec.vars.items() if f not in by_name}
                    if not rec.vars:
                        continue
                if c.multi:
                    gk = str(len(c.groups)) if "0" in c.groups else str(len(c.groups) + 1)
                    g = c.groups[gk] = Group(key=gk, mode="id", name="ghost")
                else:
                    g = c.groups.get("1") or c.groups.setdefault("1", Group(key="1", mode="all"))
                for fname, ids in rec.vars.items():
                    ins, err = self.instruction(rec.api_name, "", fname + "_id", ids[0], ids)
                    if not err:
                        err = not (rec.api_name == "function" and fname == "Formula")
                    pname = "->" + fname if err else fname
                    for i, vid in enumerate(ids):
                        if err:
                            self.error("identification", "ghost variable", rec.key, c.name, rec.api_name, vid, pname)
                        pn = "%s %d" % (pname, i + 1) if len(ids) > 1 else pname
                        g.variables[pn] = Pair(pn, vid)
                        cfg.variables[vid].parent_key = ("%s_1_0" % c.key if g.mode == "all"
                                                         else "%s_%s_%d" % (c.key, g.key, vid))
            else:                                          # aucune ressource : élément d’une API inconnue
                obj = {"_id": int(rec.key), "name": rec.name, "func": rec.func}
                for fname, ids in rec.vars.items():
                    obj[fname + "_id"] = ids if len(ids) > 1 else ids[0]
                self.load_resources(rec.api_path, rec.api_name, [obj], no_api=True)

    # ------------------------------------------------------------------ connecteurs, scènes, règles
    def load_connectors(self, items):
        cfg = self.cfg
        for o in items:
            ref = str(ref_of(o["_id"]))
            srcs, dsts, acts = o.get("inputList_id", []), o.get("outputList_id", []), o.get("actionList", [])
            ltype = o.get("type", "")
            n_src, n_dst = sum(1 for x in srcs if x), sum(1 for x in dsts if x)
            err = (1 if not n_src else 0) + (2 if not n_dst else 0)
            con = Connector(ref=ref, id=o["_id"], name=o.get("name", ""), link_type=ltype,
                            sources=[x for x in srcs if x], destinations=[x for x in dsts if x], actions=[], error=err)
            cfg.connectors[ref] = con
            if err in (1, 2):
                self.error("configuration", "no source" if err == 1 else "no destination", o["_id"], "Connector " + ref)
            if err == 3:
                continue
            names = {0: "Ø", 1: "=" if ltype == "io" else "set", 5: "not"}
            src_multi = n_src > 1
            count = n_src if src_multi else n_dst
            var = lambda i: cfg.variables.get(i)
            if src_multi:
                if n_dst and var(dsts[0]):
                    var(dsts[0]).in_link = "%s -%d" % (ref, count)
            elif n_src and var(srcs[0]):
                var(srcs[0]).out_link = "%s -" % ref if n_dst == 1 else "%s -%d" % (ref, count)
            for i in range(count):
                name = names.get(acts[i] if i < len(acts) else 0, "?")
                con.actions.append(name)
                if src_multi:
                    v = var(srcs[i]) if i < len(srcs) else None
                    if v is not None and srcs[i]:
                        v.out_link = "%s -0" % ref if not n_dst else "%s %s" % (ref, name)
                        v.connected = True
                else:
                    v = var(dsts[i]) if i < len(dsts) else None
                    if v is not None and dsts[i]:
                        v.in_link = "%s -0" % ref if not n_src else "%s %s" % (ref, name)
                        v.connected = True

    def load_scene_rule(self, api_name, items):
        cfg = self.cfg
        for o in items:
            ref = str(ref_of(o["_id"]))
            enable = (o.get("ioEnable") or {}).get("_id", 0)
            if api_name == "scene":
                s = Scene(key=ref + "_sc", ref=ref, name=o.get("name", ""), enable_id=enable,
                          rule_refs=[str(ref_of(x)) for x in o.get("ruleList", [])])
                cfg.scenes[s.key] = s
                if enable in cfg.variables:
                    cfg.variables[enable].function = "Enable"
                continue
            result = (o.get("ioResult") or {}).get("_id", 0)
            r = Rule(key=ref + "_rl", ref=ref, name=o.get("name", ""), scene_ref=str(ref_of(o.get("scene", 0))),
                     enable_id=enable, result_id=result, inputs=list(o.get("inputList", [])),
                     outputs=list(o.get("outputList", [])))
            cfg.rules[r.key] = r
            ev_err, act_err = check_rule_events(cfg.variables, r.inputs), check_rule_actions(cfg.variables, r.outputs)
            r.check_errors = ev_err + act_err
            r.error = (1 if ev_err else 0) + (2 if act_err else 0)
            for msg in r.check_errors:
                self.error("configuration", msg, o["_id"], r.name)
            if enable in cfg.variables:
                cfg.variables[enable].function = "Enable"
            if result in cfg.variables:
                cfg.variables[result].function = "Result"
            index, not_op = 0, ""
            for tok in r.inputs:                           # événements
                if tok in cfg.variables:
                    index += 1
                    self.rule_ref(tok, "rule_events", "%s evt%d%s" % (ref, index, not_op))
                    not_op = ""
                elif tok == 1:
                    not_op = ".not"
            set_val = src_next = False
            action, n = "??", 0
            for tok in r.outputs:                          # actions
                if tok in cfg.variables:
                    if set_val:
                        if src_next:
                            n += 1
                            self.rule_ref(tok, "rule_src", "%s src%d" % (ref, n))
                            src_next = False
                        else:
                            self.rule_ref(tok, "rule_dst", "%s set%d" % (ref, n))
                    else:
                        n += 1
                        self.rule_ref(tok, "rule_dst", "%s %s%d" % (ref, action, n))
                elif tok == SET_VAL:
                    set_val = src_next = True
                    action = "set"
                else:
                    set_val = src_next = False
                    action = IO_ACTIONS.get(tok, action)

    def rule_ref(self, variable_id, field_name, text):
        v = self.cfg.variables[variable_id]
        getattr(v, field_name).append(text)
        v.connected = True

    def scene_rule_interconnection(self):
        cfg = self.cfg
        for s in cfg.scenes.values():
            v = cfg.variables.get(s.enable_id)
            if v is not None and v.connected:
                s.connected, v.scene_ref = True, s.ref
                for rref in s.rule_refs:
                    r = cfg.rules.get(rref + "_rl")
                    rv = cfg.variables.get(r.enable_id) if r else None
                    if rv is not None:
                        rv.scene_ref, rv.connected = s.ref, True

    # ------------------------------------------------------------------ étiquettes, groupes
    def load_tags(self):
        cfg, ref = self.cfg, 0
        for sid, tag_ids in self.tag_strings.items():
            for tid in tag_ids:
                tag = cfg.tags.get(tid)
                if tag is not None:
                    tag.string_ids.append(sid)
                elif tid in cfg.variables:
                    ref += 1
                    v = cfg.variables[tid]
                    cfg.tags[tid] = Tag(ref=str(ref), variable_id=tid, name=v.name, string_ids=[sid])
                    v.tag_key, v.connected = str(ref), True
                else:
                    sv = cfg.variables[sid]
                    c = cfg.containers.get(sv.parent_id)
                    self.error("configuration", "Tag variable missing", sv.parent_id, c.name if c else "",
                               c.type_name if c else "", tid, sv.function)

    def group_interconnections(self, c: Container):
        cfg = self.cfg
        g0 = c.groups.get("0")
        if not c.multi or g0 is None or not g0.variables:
            return
        if not any(cfg.variables[i].connected for p in g0.variables.values() for i in p.ids() if i in cfg.variables):
            return
        internals = []
        for g in c.groups.values():
            if g.key == "0":
                continue
            for p in g.variables.values():
                for i in p.ids():
                    v = cfg.variables.get(i)
                    if v is not None and v.connected:
                        parts = v.parent_key.split("_")
                        if parts[0] == c.key and len(parts) == 3 and "%s_%s" % (parts[1], parts[2]) not in internals:
                            internals.append("%s_%s" % (parts[1], parts[2]))
        c.internal_connections = ",".join(internals)
