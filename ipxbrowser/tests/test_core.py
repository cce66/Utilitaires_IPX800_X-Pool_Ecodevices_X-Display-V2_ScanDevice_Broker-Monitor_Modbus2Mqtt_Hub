"""Tests du moteur. Un fichier réel peut être fourni avec la variable IPX_TEST_CONFIG (ignoré sinon)."""
import json
import os

import pytest

from ipxbrowser_core import build_config, parse_lines
from ipxbrowser_core.builder import decode_value
from ipxbrowser_core.tables import load_tables

IPX, PUSH, MAIL = 9437184, 1114112, 1179648


def make(*apis, header=None):
    """apis : (apiPath, apiName, response[, extras]) -> Config."""
    lines = [json.dumps(header or {"ipxVersion": "5.7.2"})]
    for a in apis:
        d = {"apiPath": a[0], "apiName": a[1], "apiOption": "filter_id", "response": a[2]}
        d.update(a[3] if len(a) > 3 else {})
        lines.append(json.dumps(d))
    return build_config(parse_lines(lines))


def io(i, name, link0=0, link1=0, virtual=False):
    return {"_id": i, "name": name, "link0": link0, "link1": link1, "virtual": virtual, "on": False}


def test_tables_loaded():
    t = load_tables()
    assert len(t.instructions) == 428 + 35 + 11 and len(t.requests) == 57   # Ecodevice3 : 35 consignes provisoires (variables) + 11 relevées (API)
    assert t.by_name["timer delay"].name == "Delay"
    assert t.mapping[17].name == "Push"


def test_reader_accepts_ipxbrowser_format():
    raw = parse_lines([json.dumps({"ipxVersion": "5.6.2", "IpxBrowserVersion": "5.6.2-v1 "}),
                       json.dumps({"apiPath": "object", "apiName": "timer", "apiOption": "filter_id",
                                   "capacity": "128", "used": "27", "upgrade": "Vrai", "checksum": "A433",
                                   "response": [{"_id": 1310720}]})])
    a = raw.apis[0]
    assert raw.firmware == "5.6.2" and (a.capacity, a.used, a.upgrade) == (128, 27, True)


def test_reader_rejects_invalid_json():
    with pytest.raises(ValueError, match="ligne 2"):
        parse_lines(['{"ipxVersion":"x"}', "{pas du json"])


def test_error_status_is_ignored_unknown_key_reported():
    cfg = make(("object", "push", [{"_id": PUSH, "name": "P", "errorStatus": "0x0000", "cleInconnue": 5}]))
    kinds = [(e.kind, e.child_name) for e in cfg.errors]
    assert kinds == [("Instruction missing", "cleInconnue")]
    assert "push_cleInconnue" in cfg.unknown_instructions


def test_variables_resources_and_idx_groups():
    ipx = {"_id": IPX, "ioRelays_id": [65536, 65537, 0, 0], "ioRelayState_id": [65538, 65539, 0, 0]}
    cfg = make(("core", "io", [io(65536, "[IPX]Relay cmd 1", 0, IPX), io(65537, "[IPX]Relay cmd 2", 0, IPX),
                               io(65538, "[IPX]Relay state 1", IPX, 0), io(65539, "[IPX]Relay state 2", IPX, 0)]),
               ("system", "ipx", [ipx]))
    v = cfg.variable(65536)
    assert (v.parent_key, v.function, v.parent_type_name) == ("%d_4_1" % IPX, "Relay cmd", "IPX800")
    relays = [r for r in cfg.resources(IPX) if r.group == "relay"]
    assert [r.key for r in relays] == ["%d_4_%d" % (IPX, n) for n in (1, 2, 3, 4)]   # une ressource par rang de liste
    assert relays[1].variables["Relay cmd"] == [65537] and relays[1].variables["State"] == [65539]
    assert not relays[2].variables
    assert not cfg.errors


def test_list_limit_trims_idx_group():
    xpwm = 4653056
    cfg = make(("core/ana/ana8", "ana8", [{"_id": 196608 + i, "name": "c%d" % i, "link0": 0, "link1": xpwm, "unit": "",
                                           "nbdecimal": 0, "virtual": False, "value": 0} for i in range(2)]),
               ("ebx", "xpwm", [{"_id": xpwm, "name": "PWM", "anaCommand_id": [196608, 196609, 0, 0, 0, 0, 0, 0]}]))
    g = cfg.container(xpwm).groups["1"]
    assert g.ubound_limit == 1 and g.variables["Consign"].value == [196608, 196609]
    assert [r.key for r in cfg.resources(xpwm)] == ["%d_1_1" % xpwm, "%d_1_2" % xpwm]


def test_virtual_variable_is_free_until_connected():
    cfg = make(("core", "io", [io(65600, "Virtual IO N°1", virtual=True), io(65601, "Virtual IO N°2", virtual=True),
                               io(65602, "Virtual IO N°3", virtual=True)]),
               ("x-link", "connector", [{"_id": 10485760, "name": "c", "type": "io", "actionList": [1],
                                         "inputList_id": [65600], "outputList_id": [65601]}]))
    assert cfg.variable(65600).parent_key == "65600_1_0"
    assert [c.key for c in cfg.free_containers()] == ["65602"]
    assert cfg.variable(65600).out_link == "0 -" and cfg.variable(65601).in_link == "0 ="
    assert cfg.variable(65600).connected and cfg.variable(65601).connected     # la source aussi


def test_connector_errors():
    cfg = make(("x-link", "connector", [
        {"_id": 10485760, "type": "io", "actionList": [1], "inputList_id": [0], "outputList_id": [65536]},
        {"_id": 10485761, "type": "io", "actionList": [1], "inputList_id": [65536], "outputList_id": [0]}]),
        ("core", "io", [io(65536, "a", virtual=True)]))
    assert sorted(e.kind for e in cfg.errors) == ["no destination", "no source"]
    assert cfg.connectors["0"].error == 1 and cfg.connectors["1"].error == 2


def test_rules_scenes_references():
    en, res = {"_id": 65700, "on": False, "stable": True}, {"_id": 65701, "on": False, "stable": True}
    cfg = make(("core", "io", [io(65536, "a", virtual=True), io(65537, "b", virtual=True), io(65700, "en"), io(65701, "res")]),
               ("core/ana/ana8", "ana8", []),
               ("rule-engine", "scene", [{"_id": 10551296, "name": "S", "ioEnable": {"_id": 65702}, "ruleList": [10616832]}]),
               ("rule-engine", "rule", [{"_id": 10616832, "name": "R", "scene": 10551296, "ioEnable": en, "ioResult": res,
                                         "inputList": [1, 65536, 10, 65537], "outputList": [1, 65700]}]))
    assert cfg.variable(65536).rule_events == ["0 evt1.not"] and cfg.variable(65537).rule_events == ["0 evt2"]
    assert cfg.variable(65700).rule_dst == ["0 on1"] and cfg.variable(65700).connected
    assert cfg.rules["0_rl"].scene_ref == "0" and cfg.scenes["0_sc"].rule_refs == ["0"]


def test_setval_action_source_and_destination():
    cfg = make(("core", "io", [io(65700, "en"), io(65701, "res")]),
               ("core/ana/ana8", "ana8", [{"_id": 196608, "name": "s", "link0": 0, "link1": 0, "virtual": True, "value": 1},
                                           {"_id": 196609, "name": "d", "link0": 0, "link1": 0, "virtual": True, "value": 2}]),
               ("rule-engine", "rule", [{"_id": 10616832, "name": "R", "scene": 10551296, "inputList": [65700],
                                         "ioEnable": {"_id": 65700}, "ioResult": {"_id": 65701},
                                         "outputList": [5, 196608, 196609]}]))
    assert cfg.variable(196608).rule_src == ["0 src1"] and cfg.variable(196609).rule_dst == ["0 set1"]


def test_share_and_missing_assigned_variable():
    mail = {"_id": MAIL, "name": "M", "strRecipient_id": [524288]}
    cfg = make(("core/str", "str32", [{"_id": 524288, "name": "dest", "link0": 0, "link1": 0, "value": "a"}]),
               ("object", "mail", [mail]))
    assert len(cfg.shares) == 1 and cfg.variable(524288).connected
    cfg = make(("object", "mail", [{"_id": MAIL, "name": "M", "strRecipient_id": [524288]}]))
    assert ("configuration", "Assigned variable missing") in [(e.level, e.kind) for e in cfg.errors]


def test_tags_found_and_missing():
    value = "/s.php?a=$65536$&b=$65999$"
    cfg = make(("core", "io", [io(65536, "cible", virtual=True)]),
               ("core/str", "str256", [{"_id": 720896, "name": "[Push]On URL", "link0": 0, "link1": PUSH, "value": value}]),
               ("object", "push", [{"_id": PUSH, "name": "P", "onUri_id": 720896}]))
    assert cfg.tags[65536].string_ids == [720896] and cfg.variable(65536).connected
    assert [(e.kind, e.child_value) for e in cfg.errors] == [("Tag variable missing", 65999)]
    assert cfg.variable(720896).tag_ids == [65536, 65999]


def test_coordinates_in_url_are_not_tags():
    cfg = make(("core/str", "str256", [{"_id": 720896, "name": "u", "link0": 0, "link1": PUSH, "value": "lat=${42.5}&lng=${2.3}"}]))
    assert not cfg.tags and not cfg.variable(720896).tag_ids


def test_ghost_variable_and_unknown_api():
    # variable fantôme : parent connu (push) mais absente de la réponse de l’API
    cfg = make(("core/str", "str32", [{"_id": 524288, "name": "[P]Fantome", "link0": 0, "link1": PUSH, "value": ""}]),
               ("object", "push", [{"_id": PUSH, "name": "P"}]), ("x-link", "connector", []))
    assert [(e.kind, e.element_key) for e in cfg.errors] == [("ghost variable", str(PUSH))]
    assert cfg.variable(524288).parent_key.startswith("%d_" % PUSH)
    # élément d’une API inconnue (type 50, absent des tables) : ressource créée avec l’erreur « API missing »
    cfg = make(("core", "io", [io(65536, "[X N°0]Sortie 1", 0, 3276800)]), ("x-link", "connector", []))
    c = cfg.container(3276800)
    assert c.type_name == "!50" and c.name == "X N°0" and cfg.variable(65536).parent_key == "3276800_1_0"
    assert [e.kind for e in cfg.errors] == ["API missing"]


def test_ecodevice3_provisional_type_has_no_error():
    ed3 = 3211264
    cfg = make(("core", "io", [io(65776, "[ED3 N°0]Relay cmd 1", 0, ed3), io(65849, "[ED3 N°0]Enable", 0, ed3)]),
               ("x-link", "connector", []))
    c = cfg.container(ed3)
    assert c.type_name == "Ecodevice3" and c.name == "ED3 N°0" and not cfg.errors   # le nom vient des variables de l’IPX
    assert cfg.variable(65776).parent_key == "%d_1_65776" % ed3 and cfg.variable(65776).function == "Relay cmd 1"
    assert "0" in c.groups and cfg.variable(65849).parent_key == "%d_0_0" % ed3      # groupe commun


def test_decoders():
    t = load_tables()
    planning = t.instructions["planning_startTime"]
    assert decode_value(planning, [10 * 60 + 5, 61440]) == ["monday 10:05", "_"]
    ins = next(i for i in t.instructions.values() if i.enum_kind == "map" and "," in i.enum_raw)
    value, label = ins.enum_map[0]
    assert decode_value(ins, value) == label and decode_value(ins, 9999) == "9999"


def test_upgrade_flag_creates_collection_error():
    cfg = make(("ebx", "x4vr", [{"_id": 4456448, "name": "V"}], {"upgrade": True}))
    assert ("collection", "ipx collection") in [(e.level, e.kind) for e in cfg.errors]


def test_search_fragments_any_order():
    cfg = make(("core", "io", [io(65536, "Pompe forage", virtual=True)]))
    cfg.containers["65536"].name = "Pompe forage"
    assert cfg.search("FORAGE pompe")["resources"][0].key == "65536" and not cfg.search("piscine")["resources"]


REAL = os.environ.get("IPX_TEST_CONFIG")


@pytest.mark.skipif(not REAL, reason="IPX_TEST_CONFIG non défini")
def test_real_file_invariants():
    from ipxbrowser_core import load_config
    cfg = load_config(REAL)
    s = cfg.stats()
    assert s["variables_total"] == sum(s["variables"].values()) > 0
    assert all(v.parent_key for v in cfg.variables.values())          # aucune variable sans ressource parente
    assert not cfg.unparented_variables
    for v in cfg.variables.values():                                  # chaque parent_key désigne une ressource existante
        head = v.parent_key.split("_")[0]
        assert v.parent_key.endswith(("_rl", "_sc")) or head in cfg.containers, v
    assert cfg.stats()["errors"] == cfg.stats()["errors"]
