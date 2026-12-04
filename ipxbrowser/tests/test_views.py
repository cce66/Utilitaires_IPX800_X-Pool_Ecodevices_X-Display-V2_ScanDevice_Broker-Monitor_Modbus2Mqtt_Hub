"""Tests des vues JSON du sélecteur (cartes, pastilles, règles, connecteurs, scènes, partages, étiquettes)."""
import json

import pytest

from ipxbrowser_core import views
from tests.test_chain import con, virtual
from tests.test_core import IPX, MAIL, PUSH, io, make


def pt(entry):
    return [(p["kind"], p["text"]) for p in entry["pastilles"]]


def test_value_text_formats():
    cfg = make(("core/ana/ana8", "ana8", [{"_id": 196608, "name": "t", "link0": 0, "link1": 0, "unit": "°C", "nbdecimal": 1, "virtual": True, "value": 21.456},
                                           {"_id": 196609, "name": "n", "link0": 0, "link1": 0, "unit": "RAW", "nbdecimal": 0, "virtual": True, "value": 7.0}]),
               ("core", "io", [io(65536, "a", virtual=True)]))
    assert views.value_text(cfg.variable(196608)) == "21.5" and views.value_text(cfg.variable(196609)) == "7"
    assert views.value_text(cfg.variable(65536)) == "off"


def test_card_has_variables_and_link_pastilles_with_owner_marker():
    cfg = make(virtual(65536, 65537), ("x-link", "connector", [con(0, [65536], [65537])]))
    c = views.card_view(cfg, cfg.container(65536))
    var = c["resources"][0]["variables"][0]
    assert c["type"] == "IO" and c["category"] == "virtual" and var["text"] == "off" and pt(var) == [("link", "0 -")]
    assert pt(views.card_view(cfg, cfg.container(65537))["resources"][0]["variables"][0]) == [("link", "0 =")]
    assert c["interconnected"] is True and cfg.container(65536).key == c["key"]


def test_share_pastille_marks_the_owner_with_a_star():
    cfg = make(("core/str", "str32", [{"_id": 524288, "name": "dest", "link0": 0, "link1": 0, "value": "a"}]),
               ("object", "mail", [{"_id": MAIL, "name": "M", "strRecipient_id": [524288]}]))
    owner = views.card_view(cfg, cfg.container(524288))["resources"][0]["variables"][0]
    host = views.card_view(cfg, cfg.container(MAIL))
    host_vars = [v for r in host["resources"] for v in r["variables"]]
    assert ("share", "*shr 1") in pt(owner) and any(("share", "shr 1") in pt(v) for v in host_vars)


def test_tags_are_listed_under_the_string_variable():
    cfg = make(virtual(65536), ("core/str", "str256", [{"_id": 720896, "name": "[Push]On URL", "link0": 0, "link1": PUSH, "value": "/s?a=$65536$"}]),
               ("object", "push", [{"_id": PUSH, "name": "P", "onUri_id": 720896}]))
    push = views.card_view(cfg, cfg.container(PUSH))
    v = next(x for r in push["resources"] for x in r["variables"] if x["id"] == 720896)
    assert v["tags"][0]["ref"] == "1" and v["tags"][0]["id"] == 65536
    assert ("tag", "*tag 1") in pt(views.card_view(cfg, cfg.container(65536))["resources"][0]["variables"][0])
    assert views.tag_view(cfg, cfg.tags[65536])["strings"][0]["id"] == 720896


def test_connector_view_sources_destinations_and_errors():
    cfg = make(virtual(65536, 65537), ("x-link", "connector", [con(0, [65536], [65537]), con(1, [65536], [0])]))
    c = views.connector_view(cfg, cfg.connectors["0"])
    assert [x["id"] for x in c["sources"]] == [65536] and [x["id"] for x in c["destinations"]] == [65537] and c["actions"] == ["="]
    assert views.connector_view(cfg, cfg.connectors["1"])["error"] == 2


def rule_config():
    en, res = {"_id": 65700}, {"_id": 65701}
    return make(("core", "io", [io(65536, "a", virtual=True), io(65537, "b", virtual=True), io(65700, "en"), io(65701, "res")]),
                ("core/ana/ana8", "ana8", [{"_id": 196608, "name": "s", "link0": 0, "link1": 0, "virtual": True, "value": 1},
                                           {"_id": 196609, "name": "d", "link0": 0, "link1": 0, "virtual": True, "value": 2}]),
                ("rule-engine", "scene", [{"_id": 10551296, "name": "S", "ioEnable": {"_id": 65702}, "ruleList": [10616832]}]),
                ("rule-engine", "rule", [{"_id": 10616832, "name": "R", "scene": 10551296, "ioEnable": en, "ioResult": res,
                                          "inputList": [1, 65536, 10, 65537], "outputList": [1, 65537, 5, 196608, 196609, 131071]}]))


def test_rule_view_parses_events_and_actions():
    cfg = rule_config()
    r = views.rule_view(cfg, cfg.rules["0_rl"])
    assert [e.get("text") or e["variable"]["id"] for e in r["events"]] == ["not", 65536, "AND", 65537]
    assert r["actions"][0]["action"] == "on" and r["actions"][0]["variables"][0]["id"] == 65537
    s = r["actions"][1]
    assert s["action"] == "set" and s["source"]["id"] == 196608 and [d["id"] for d in s["destinations"]] == [196609]
    assert "supprimé" in r["actions"][2]["text"] and r["scene"] == {"ref": "0", "name": "S"} and r["enable"]["id"] == 65700


def test_scene_view_lists_its_rules():
    cfg = rule_config()
    s = views.scene_view(cfg, cfg.scenes["0_sc"])
    assert s["name"] == "S" and [x["ref"] for x in s["rules"]] == ["0"]


def test_tiles_groups_and_counts():
    cfg = make(virtual(65536, 65537), ("x-link", "connector", [con(0, [65536], [65537])]))
    t = views.tiles(cfg)
    assert t["groups"]["virtual"] == [{"type": "IO", "count": 2}] and t["special"]["connectors"] == 1 and t["special"]["free"] == 0


def test_unix_timestamps_are_shown_as_dates_with_raw_value_kept():
    import re
    cfg = make(("core/ana/ana32", "ana32", [
        {"_id": 327687, "name": "horloge", "link0": 0, "link1": 0, "unit": "RAW", "nbdecimal": 0, "virtual": True, "value": 1792837521.0},
        {"_id": 327688, "name": "puissance", "link0": 0, "link1": 0, "unit": "W", "nbdecimal": 0, "virtual": True, "value": 1792837521.0},
        {"_id": 327689, "name": "petit", "link0": 0, "link1": 0, "unit": "RAW", "nbdecimal": 0, "virtual": True, "value": 1500.0},
        {"_id": 327690, "name": "énorme", "link0": 0, "link1": 0, "unit": "RAW", "nbdecimal": 0, "virtual": True, "value": 5e9}]))
    assert re.fullmatch(r"\d\d/\d\d/2026 \d\d:\d\d:\d\d", views.value_text(cfg.variable(327687)))
    assert views.value_text(cfg.variable(327688)) == "1792837521"                    # unité W : valeur numérique
    assert views.value_text(cfg.variable(327689)) == "1500" and views.value_text(cfg.variable(327690)) == "5000000000"
    e = views.variable_entry(cfg, cfg.variable(327687), "", "")
    assert e["raw"] == 1792837521.0 and "raw" not in views.variable_entry(cfg, cfg.variable(327688), "", "")
    assert views.variable_ref(cfg, cfg.variable(327687))["raw"] == 1792837521.0


def test_child_resources_are_embedded_in_the_parent_card_with_a_depth_limit():
    from ipxbrowser_core.model import Pair
    cfg = make(virtual(65536))
    c = cfg.container(65536)
    child = make(virtual(65537)).container(65537)
    cfg.containers[child.key] = child
    g = next(iter(c.groups.values()))
    g.children = {"Enfant": Pair("Enfant", [int(child.key)]), "Absent": Pair("Absent", [999999])}
    card = views.card_view(cfg, c)
    kids = card["resources"][0]["children"]
    assert [k["name"] for k in kids] == ["Enfant"] and kids[0]["keys"] == [child.key]            # identifiant inconnu : ignoré
    assert kids[0]["cards"][0]["key"] == child.key
    g.children = {"Soi-même": Pair("Soi-même", [int(c.key)])}                                    # cycle : l’imbrication s’arrête
    d, n = views.card_view(cfg, c)["resources"][0], 0
    while d["children"] and d["children"][0].get("cards"):
        d, n = d["children"][0]["cards"][0]["resources"][0], n + 1
    assert n == views.MAX_CHILD_DEPTH


REAL = __import__("os").environ.get("IPX_TEST_CONFIG")


@pytest.mark.skipif(not REAL, reason="IPX_TEST_CONFIG non défini")
def test_real_file_xpool_embeds_its_plannings_and_calendars():
    from ipxbrowser_core import load_config
    cfg = load_config(REAL)
    xpool = next(c for c in cfg.containers.values() if c.type_name == "X-Pool")
    kids = [k for r in views.card_view(cfg, xpool)["resources"] for k in r["children"]]
    types = sorted(c["type"] for k in kids for c in k["cards"])
    assert types == ["Calendar"] * 3 + ["Planning TOR"] * 2 and {k["name"] for k in kids} >= {"Filter Planning", "Heater Calendar"}


def test_string_variables_holding_json_get_a_readable_version():
    cfg = make(("core/str", "str256", [
        {"_id": 720896, "name": "j", "link0": 0, "link1": 0, "value": '{"a":1,"b":[1,2],"é":"x"}'},
        {"_id": 720897, "name": "casse", "link0": 0, "link1": 0, "value": '{"a":1'},
        {"_id": 720898, "name": "texte", "link0": 0, "link1": 0, "value": "bonjour"},
        {"_id": 720899, "name": "liste", "link0": 0, "link1": 0, "value": "[1, 2]"}]))
    e = views.variable_entry(cfg, cfg.variable(720896), "", "")
    assert e["json"] == '{\n  "a": 1,\n  "b": [\n    1,\n    2\n  ],\n  "é": "x"\n}'
    assert "json" not in views.variable_entry(cfg, cfg.variable(720897), "", "") and "json" not in views.variable_entry(cfg, cfg.variable(720898), "", "")
    assert views.variable_entry(cfg, cfg.variable(720899), "", "")["json"] == "[\n  1,\n  2\n]"
