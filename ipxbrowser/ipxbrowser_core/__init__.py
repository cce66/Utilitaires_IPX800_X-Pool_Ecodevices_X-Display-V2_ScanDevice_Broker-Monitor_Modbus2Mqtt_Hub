"""ipxbrowser_core : moteur d’analyse des configurations IPX800V5, inspiré de IpxBrowser 5.6.2 (@michel94).

    from ipxbrowser_core import load_config
    cfg = load_config("xxx_v5.7.2 26-10-24 (10-25).json")
    cfg.stats(); cfg.search("pompe"); cfg.free_containers(); cfg.variable(65536)
"""
from .builder import Builder
from .model import Config
from .rawconfig import RawConfig, load_file, parse_lines

__version__ = "0.15.1"
__all__ = ["Config", "RawConfig", "Builder", "load_config", "build_config", "load_file", "parse_lines"]


def build_config(raw: RawConfig) -> Config:
    return Builder(raw).build()


def load_config(path) -> Config:
    """Charge un fichier de configuration (téléchargé par ipxbrowser ou produit par IpxBrowser) et construit le modèle."""
    return build_config(load_file(path))
