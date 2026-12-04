"""python -m ipxbrowser_core fichier.json [--errors] [--free] [--search TEXTE]"""
import argparse
import sys
import time

from . import load_config


def main(argv=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(prog="ipxbrowser_core", description="Rapport de synthèse d’une configuration IPX800V5.")
    ap.add_argument("file", help="fichier de configuration (téléchargé par ipxbrowser ou produit par IpxBrowser)")
    ap.add_argument("--errors", action="store_true", help="liste détaillée des erreurs")
    ap.add_argument("--free", action="store_true", help="liste des ressources non interconnectées")
    ap.add_argument("--search", metavar="TEXTE", help="recherche par fragments de nom")
    ap.add_argument("--rules", action="store_true", help="règles avec leurs erreurs de syntaxe")
    ap.add_argument("--chain", metavar="CLÉ", help="chaîne amont/aval d’une ressource (<id>_<groupe>_<filtre>), règle (<réf>_rl) ou scène (<réf>_sc)")
    a = ap.parse_args(argv)
    t0 = time.time()
    cfg = load_config(a.file)
    s = cfg.stats()
    print("Firmware : %s | chargé en %.2f s" % (s["firmware"] or "inconnu", time.time() - t0))
    v = s["variables"]
    print("Variables : %d (io %d, analogiques %d, string %d), dont %d virtuelles, %d interconnectées" % (
        s["variables_total"], v.get("io", 0), v.get("ana", 0), v.get("str", 0), s["virtual_variables"], s["interconnected_variables"]))
    print("Ressources (éléments) : %d %s" % (s["containers"], s["containers_by_category"]))
    print("Connecteurs %d | scènes %d | règles %d | partages %d | étiquettes %d" % (
        s["connectors"], s["scenes"], s["rules"], s["shares"], s["tags"]))
    print("Ressources non interconnectées (Free) : %d" % s["free_containers"])
    print("\nTypes de ressources :")
    for name, n in sorted(s["containers_by_type"].items()):
        print("  %-24s %d" % (name, n))
    print("\nErreurs : %d" % len(cfg.errors))
    for k, n in sorted(s["errors"].items()):
        print("  %-40s %d" % (k, n))
    if a.errors:
        for e in cfg.errors:
            print("  [%s] %s : %s %s (%s) %s %s" % (e.level, e.kind, e.element_key, e.element_name, e.api, e.child_name, e.child_value))
    if a.free:
        print("\nNon interconnectées :")
        for c in cfg.free_containers():
            print("  %-10s %-20s %s" % (c.key, c.type_name, c.name))
    if a.search:
        print("\nRecherche « %s » :" % a.search)
        r = cfg.search(a.search)
        for c in r["resources"]:
            print("  ressource %-10s %-20s %s" % (c.key, c.type_name, c.name))
        for x in r["rules"]:
            print("  règle %s %s" % (x.ref, x.name))
        for x in r["scenes"]:
            print("  scène %s %s" % (x.ref, x.name))
    if a.rules:
        print("\nRègles (%d) :" % len(cfg.rules))
        for r in cfg.rules.values():
            print("  %-4s %-28s %s" % (r.ref, r.name, " | ".join(r.check_errors) or "ok"))
    if a.chain:
        try:
            ch = cfg.chain(a.chain)
        except KeyError as e:
            print("\n%s" % e.args[0])
            return 1
        print("\nChaîne de %s : %s (%d éléments%s)" % (a.chain, ch.nodes[a.chain].name, len(ch.nodes),
              ", découverte tronquée" if any(ch.truncated.values()) else ""))
        for n in sorted(ch.nodes.values(), key=lambda n: (n.rank, n.key)):
            print("  %+3d  %-16s %-16s %s%s" % (n.rank, n.key, n.type_name or n.category, n.name,
                  "  <- focus" if n.focus else ""))
        for lp in ch.loops:
            print("  boucle %d : %s -> %s (%s) %s" % (lp.key, lp.start, lp.end, lp.ref, lp.members))
    return 0


if __name__ == "__main__":
    sys.exit(main())
