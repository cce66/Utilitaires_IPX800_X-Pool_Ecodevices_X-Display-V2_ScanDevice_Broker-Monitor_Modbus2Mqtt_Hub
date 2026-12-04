"""Lecture du fichier de configuration séquentiel (une ligne JSON par requête).

Accepte les fichiers produits par ipxbrowser (module downloader) et par IpxBrowser 5.6.x (annexe 2 de la notice) :
capacity/used peuvent être des nombres ou des chaînes, upgrade un booléen ou « Vrai »/« Faux »/« True »/« False ».
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field


@dataclass
class RawApi:
    path: str
    name: str
    option: str
    capacity: "int | None"
    used: "int | None"
    upgrade: bool
    response: object


@dataclass
class RawConfig:
    header: dict
    apis: list = field(default_factory=list)

    @property
    def firmware(self) -> str:
        return str(self.header.get("ipxVersion", ""))


def to_bool(v) -> bool:
    return v is True or str(v).strip().lower() in ("true", "vrai", "1")


def to_int(v):
    try:
        return int(str(v).strip())
    except (TypeError, ValueError):
        return None


def parse_lines(lines) -> RawConfig:
    header, apis = None, []
    for n, line in enumerate(lines, 1):
        line = line.strip()
        if not line:
            continue
        try:
            d = json.loads(line)
        except ValueError as e:
            raise ValueError("ligne %d : JSON invalide (%s)" % (n, e))
        if not isinstance(d, dict):
            raise ValueError("ligne %d : objet JSON attendu" % n)
        if "apiName" not in d:
            if header is None:
                header = d
            continue
        apis.append(RawApi(path=d.get("apiPath", ""), name=d["apiName"], option=d.get("apiOption", "") or "",
                           capacity=to_int(d.get("capacity")), used=to_int(d.get("used")),
                           upgrade=to_bool(d.get("upgrade")), response=d.get("response")))
    return RawConfig(header=header or {}, apis=apis)


def load_file(path) -> RawConfig:
    with open(path, encoding="utf-8") as f:
        return parse_lines(f)
