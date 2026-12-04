"""Modèle objet d’une configuration IPX800V5 et API de consultation."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field


def type_of(element_id: int) -> int:
    """Octet de poids fort de l’identifiant : type de l’élément."""
    return element_id >> 16


def ref_of(element_id: int) -> int:
    """Deux octets de poids faible : référence dans le type."""
    return element_id & 0xFFFF


def is_type_id(element_id: int) -> bool:
    """Identifiant de type (référence 0xFFFF), ex. 131071 = « io » : ce n’est pas un élément."""
    return element_id >= 65536 and ref_of(element_id) == 0xFFFF


@dataclass
class Variable:
    id: int
    api: str                    # io, ana8, ana16, ana32, str32 … str512
    category: str               # io / ana / str
    type_name: str
    name: str
    link0: int = 0              # élément qui écrit dans la variable (0 ou 160 : accès externe / connecteur)
    link1: int = 0              # élément qui lit la variable
    value: object = None
    unit: str = ""
    nb_decimal: "int | None" = None
    virtual: bool = False
    in_access: bool = False
    out_access: bool = False
    parent_id: str = ""
    parent_type_id: int = 0
    parent_key: str = ""        # clé de la ressource : <élément>_<groupe>_<filtre>, <réf>_rl, <réf>_sc …
    parent_type_name: str = ""
    function: str = ""          # nom de la fonction de la variable dans sa ressource
    connected: bool = False     # interconnectée (lien, règle, partage ou étiquette)
    in_link: str = ""
    out_link: str = ""
    share_in: str = ""
    share_out: str = ""
    tag_key: str = ""
    tag_ids: list = field(default_factory=list)   # variables désignées par des étiquettes ($id$) dans cette string
    rule_events: list = field(default_factory=list)
    rule_src: list = field(default_factory=list)
    rule_dst: list = field(default_factory=list)
    scene_ref: str = ""
    enumeration: tuple = ()


@dataclass
class Pair:
    name: str
    value: object               # liste d’identifiants, identifiant seul ou valeur de paramètre/status

    def ids(self) -> list:
        v = self.value
        items = v if isinstance(v, list) else [v]
        return [x for x in items if isinstance(x, int) and not isinstance(x, bool) and x > 0]


@dataclass
class Group:
    key: str
    mode: str = "all"
    name: str = ""
    parameters: dict = field(default_factory=dict)
    status: dict = field(default_factory=dict)
    variables: dict = field(default_factory=dict)
    children: dict = field(default_factory=dict)
    ubound_limit: "int | None" = None


@dataclass
class Container:
    key: str
    name: str
    type_name: str
    category: str               # object / interface / virtual
    api_path: str = ""
    api_name: str = ""
    groups: dict = field(default_factory=dict)
    parent_key: str = ""
    child: bool = False
    multi: bool = False
    internal_connections: str = ""

    @property
    def id(self) -> int:
        return int(self.key)

    def variable_ids(self) -> list:
        seen = []
        for g in self.groups.values():
            for p in g.variables.values():
                for i in p.ids():
                    if i not in seen:
                        seen.append(i)
        return seen


@dataclass
class Resource:
    key: str
    container: str
    group: str
    name: str
    variables: dict = field(default_factory=dict)      # fonction -> liste d’identifiants
    parameters: dict = field(default_factory=dict)
    status: dict = field(default_factory=dict)
    children: dict = field(default_factory=dict)


@dataclass
class Share:
    key: str
    variable_id: int
    name: str
    mode: str                   # shr
    hosts_in_out: str
    hosts: list = field(default_factory=list)


@dataclass
class Tag:
    ref: str
    variable_id: int
    name: str
    string_ids: list = field(default_factory=list)


@dataclass
class Connector:
    ref: str
    id: int
    name: str
    link_type: str              # io / ana
    sources: list
    destinations: list
    actions: list               # libellés : Ø, =, not, set
    error: int = 0              # 1 sans source, 2 sans destination, 3 les deux


@dataclass
class Scene:
    key: str
    ref: str
    name: str
    enable_id: int
    rule_refs: list
    connected: bool = False


@dataclass
class Rule:
    key: str
    ref: str
    name: str
    scene_ref: str
    enable_id: int
    result_id: int
    inputs: list                # liste brute : opérateurs et identifiants de variables
    outputs: list
    error: int = 0              # 1 évènements, 2 actions, 3 les deux
    check_errors: list = field(default_factory=list)   # « events list : … », « action list : … »


@dataclass
class ConfigError:
    level: str                  # identification / configuration / collection
    kind: str                   # « Instruction missing », « ghost variable », « Variable missing » …
    element_key: str
    element_name: str
    api: str = ""
    child_value: object = ""
    child_name: str = ""


class Config:
    def __init__(self, header: dict):
        self.header = header
        self.info: dict = {}
        self.units: dict = {}
        self.variables: dict = {}
        self.containers: dict = {}
        self.shares: dict = {}
        self.tags: dict = {}
        self.connectors: dict = {}
        self.scenes: dict = {}
        self.rules: dict = {}
        self.errors: list = []
        self.object_types: list = []
        self.interface_types: list = []
        self.unknown_instructions: dict = {}
        self._res_cache: dict = {}
        self.apis: list = []             # (chemin, nom, option) des APIs présentes dans le fichier chargé
        self.status_refs: list = []      # états à actualiser : (chemin, api, id élément, groupe, nom affiché, clé JSON, consigne)

    # ------------------------------------------------------------------ consultation
    def variable(self, variable_id: int) -> "Variable | None":
        return self.variables.get(int(variable_id))

    def container(self, key) -> "Container | None":
        return self.containers.get(str(key))

    def resources(self, container_key=None) -> list:
        """Ressources fonctionnelles (une ressource = un groupe ou un rang de groupe, voir annexe 9).
        La ressource des composants communs (groupe 0, clé <id>_0_0) n’est pas listée ; resource() la retrouve."""
        out = []
        for c in ([self.container(container_key)] if container_key is not None else self.containers.values()):
            if c is not None:
                out.extend(r for g in c.groups.values() if g.key != "0" for r in self._group_resources(c, g))
        return out

    def resource(self, key: str) -> "Resource | None":
        parts = str(key).split("_")
        c = self.containers.get(parts[0]) if len(parts) == 3 else None
        if c is None:
            return None
        if c.key not in self._res_cache:
            self._res_cache[c.key] = {r.key: r for g in c.groups.values() for r in self._group_resources(c, g)}
        return self._res_cache[c.key].get(str(key))

    def chain(self, key: str):
        """Chaîne amont/aval d’une ressource (<id>_<groupe>_<filtre>), d’une règle (<réf>_rl) ou d’une scène (<réf>_sc)."""
        from .chain import discover
        return discover(self, key)

    def _group_resources(self, c: Container, g: Group) -> list:
        def build(key, name, rank=None, var_id=None):
            r = Resource(key=key, container=c.key, group=g.name or g.key, name=name)
            for p in g.variables.values():
                ids = p.ids() if var_id is None else ([var_id] if var_id in p.ids() else [])
                if rank is not None:
                    v = p.value if isinstance(p.value, list) else [p.value]
                    ids = [v[rank - 1]] if rank <= len(v) and isinstance(v[rank - 1], int) and v[rank - 1] > 0 else []
                if ids:
                    r.variables[p.name] = ids
            r.parameters = {k: p.value for k, p in g.parameters.items()}
            r.status = {k: p.value for k, p in g.status.items()}
            r.children = {k: p.ids() for k, p in g.children.items()}
            return r
        if g.mode == "id":
            ids = []
            for p in g.variables.values():
                ids += [i for i in p.ids() if i not in ids]
            return [build("%s_%s_%d" % (c.key, g.key, i), self.variables[i].name if i in self.variables else str(i), var_id=i)
                    for i in ids]
        if g.mode == "idx":
            size = 0
            for p in list(g.variables.values()) + list(g.parameters.values()) + list(g.children.values()):
                if isinstance(p.value, list):
                    size = max(size, len(p.value))
            return [build("%s_%s_%d" % (c.key, g.key, n), "%s.%d" % (g.name, n), rank=n) for n in range(1, size + 1)]
        return [build("%s_%s_0" % (c.key, g.key), c.name)]

    def is_interconnected(self, c: Container) -> bool:
        return any(self.variables[i].connected for i in c.variable_ids() if i in self.variables)

    def free_containers(self) -> list:
        """Ressources objets et variables virtuelles sans aucune interconnexion (pavé « Free » de IpxBrowser)."""
        return [c for c in self.containers.values()
                if c.category in ("object", "virtual") and not self.is_interconnected(c)]

    def search(self, text: str) -> dict:
        """Recherche par fragments de nom (ordre et casse ignorés) dans les ressources, règles et scènes."""
        parts = text.lower().split()
        hit = lambda name: all(p in (name or "").lower() for p in parts)
        return {"resources": [c for c in self.containers.values() if hit(c.name)],
                "rules": [r for r in self.rules.values() if hit(r.name)],
                "scenes": [s for s in self.scenes.values() if hit(s.name)]}

    def stats(self) -> dict:
        v = Counter(x.category for x in self.variables.values())
        return {
            "firmware": self.header.get("ipxVersion", ""),
            "variables": dict(v), "variables_total": len(self.variables),
            "virtual_variables": sum(1 for x in self.variables.values() if x.virtual),
            "interconnected_variables": sum(1 for x in self.variables.values() if x.connected),
            "containers": len(self.containers),
            "containers_by_category": dict(Counter(c.category for c in self.containers.values())),
            "containers_by_type": dict(Counter(c.type_name for c in self.containers.values())),
            "free_containers": len(self.free_containers()),
            "connectors": len(self.connectors), "scenes": len(self.scenes), "rules": len(self.rules),
            "shares": len(self.shares), "tags": len(self.tags),
            "errors": dict(Counter("%s / %s" % (e.level, e.kind) for e in self.errors)),
        }
