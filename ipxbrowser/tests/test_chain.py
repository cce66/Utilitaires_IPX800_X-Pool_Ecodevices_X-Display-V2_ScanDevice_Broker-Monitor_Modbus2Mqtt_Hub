"""Tests de la phase 2b : contrôles de règles et découverte amont/aval."""
import json
import os
from types import SimpleNamespace

import pytest

from ipxbrowser_core.builder import check_rule_actions, check_rule_events
from ipxbrowser_core.chain import MAX_PER_SIDE
from tests.test_core import MAIL, PUSH, io, make

V = {1001: SimpleNamespace(category="io"), 1002: SimpleNamespace(category="io"),
     2001: SimpleNamespace(category="ana"), 2002: SimpleNamespace(category="ana"), 3001: SimpleNamespace(category="str")}


def con(ref, src, dst, ltype="io"):
    return {"_id": 10485760 + ref, "name": "c%d" % ref, "type": ltype, "actionList": [1] * max(len(src), len(dst), 1),
            "inputList_id": src, "outputList_id": dst}


def virtual(*ids):
    return ("core", "io", [io(i, "V%d" % i, virtual=True) for i in ids])


def ranks(chain):
    return {k: n.rank for k, n in chain.nodes.items()}


# ---------------------------------------------------------------- contrôles de règles
@pytest.mark.parametrize("items, expected", [
    ([], ["events list empty"]),
    ([1001], []),
    ([1001, 10, 1002], []),
    ([1, 1001, 20, 1002], []),
    ([2001, 40, 2002], []),
    ([1001, 1002], ["events list : AND or OR missing"]),
    ([2001, 2002], ["events list : ana operator missing"]),
    ([1001, 10, 2001], ["events list : io/ana mixed"]),
    ([2001, 40, 2002, 50, 2001], ["events list : more than 3 items in ana events list"]),
    ([131071], ["events list : incomplete configuration"]),
    ([10, 1001], ["events list : variable(s) missing"]),
    ([1001, 10], ["events list : variable(s) missing"]),
])
def test_rule_events_checking(items, expected):
    assert check_rule_events(V, items) == expected


@pytest.mark.parametrize("items, expected", [
    ([], []),
    ([1, 1001], []),
    ([1, 1001, 1002, 2, 1001], []),
    ([5, 2001, 2002], []),
    ([1001], ["action list : action missing"]),
    ([1], ["action list : variable(s) missing"]),
    ([5, 2001], ["action list : variable(s) missing"]),
    ([1, 2001], ["action list : io/ana mixed"]),
    ([1, 131071], ["action list : incomplete configuration"]),
])
def test_rule_actions_checking(items, expected):
    assert check_rule_actions(V, items) == expected


def test_rule_errors_are_recorded_on_rule_and_in_error_list():
    cfg = make(virtual(65536, 65537), ("core", "io", [io(65700, "en"), io(65701, "res")]),
               ("rule-engine", "rule", [
                   {"_id": 10616832, "name": "R0", "scene": 10551296, "inputList": [], "outputList": [65536],
                    "ioEnable": {"_id": 65700}, "ioResult": {"_id": 65701}},
                   {"_id": 10616833, "name": "R1", "scene": 10551296, "inputList": [65536], "outputList": [1, 65537],
                    "ioEnable": {"_id": 65700}, "ioResult": {"_id": 65701}}]))
    assert cfg.rules["0_rl"].check_errors == ["events list empty", "action list : action missing"] and cfg.rules["0_rl"].error == 3
    assert cfg.rules["1_rl"].check_errors == [] and cfg.rules["1_rl"].error == 0
    assert [e.kind for e in cfg.errors if e.element_name == "R0"] == ["events list empty", "action list : action missing"]


# ---------------------------------------------------------------- chaînes
def test_linear_chain_ranks_and_edges():
    cfg = make(virtual(65536, 65537, 65538), ("x-link", "connector", [con(0, [65536], [65537]), con(1, [65537], [65538])]))
    ch = cfg.chain("65537_1_0")
    assert ranks(ch) == {"65536_1_0": -1, "65537_1_0": 0, "65538_1_0": 1}
    assert [n.key for n in ch.upstream()] == ["65536_1_0"] and [n.key for n in ch.downstream()] == ["65538_1_0"]
    assert ch.edges[("65536_1_0", "65537_1_0")] == ["link 0"] and not ch.loops
    first = cfg.chain("65536_1_0")                                   # depuis la source : tout est en aval
    assert ranks(first) == {"65536_1_0": 0, "65537_1_0": 1, "65538_1_0": 2}


def test_two_element_loop_is_detected():
    cfg = make(virtual(65536, 65537), ("x-link", "connector", [con(0, [65536], [65537]), con(1, [65537], [65536])]))
    ch = cfg.chain("65536_1_0")
    assert len(ch.loops) == 1 and ch.loops[0].ref.endswith("_lk")
    assert {ch.loops[0].start, ch.loops[0].end} == {"65536_1_0", "65537_1_0"}
    assert all(n.loops for n in ch.nodes.values())


def test_internal_loop_of_one_element():
    cfg = make(virtual(65536), ("x-link", "connector", [con(0, [65536], [65536])]))
    ch = cfg.chain("65536_1_0")
    assert len(ch.loops) == 1 and ch.loops[0].start == ch.loops[0].end
    assert ch.nodes["65536_1_0"].loops == {1: "internal"}


def rule_config(*extra):
    en, res = {"_id": 65700}, {"_id": 65701}
    return make(virtual(65536, 65537), ("core", "io", [io(65700, "en"), io(65701, "res")]),
                ("rule-engine", "scene", [{"_id": 10551296, "name": "S", "ioEnable": {"_id": 65702}, "ruleList": [10616832]}]),
                ("rule-engine", "rule", [{"_id": 10616832, "name": "R", "scene": 10551296, "ioEnable": en, "ioResult": res,
                                          "inputList": [65536], "outputList": [1, 65537]}]), *extra)


def test_rule_chain_upstream_events_downstream_actions():
    ch = rule_config().chain("0_rl")
    assert ranks(ch)["65536_1_0"] == -1 and ranks(ch)["65537_1_0"] == 1 and ch.nodes["0_rl"].category == "rule"
    assert ch.edges[("65536_1_0", "0_rl")] == ["0 evt1"] and ch.edges[("0_rl", "65537_1_0")] == ["0 on1"]


def test_chain_from_action_target_goes_through_rule():
    ch = rule_config().chain("65537_1_0")
    assert ranks(ch) == {"65537_1_0": 0, "0_rl": -1, "65536_1_0": -2}
    assert ch.nodes["0_rl"].limiter == "on1"                           # seule l’action visée est suivie


def test_scene_chain_reaches_its_rules():
    ch = rule_config().chain("0_sc")
    assert ch.nodes["0_rl"].rank == 1 and ch.nodes["0_rl"].category == "rule"


def test_share_links_string_variable_to_mail():
    cfg = make(("core/str", "str32", [{"_id": 524288, "name": "dest", "link0": 0, "link1": 0, "value": "a"}]),
               ("object", "mail", [{"_id": MAIL, "name": "M", "strRecipient_id": [524288]}]))
    mail_key = cfg.resources(MAIL)[0].key
    ch = cfg.chain(mail_key)
    assert ch.nodes["524288_1_0"].rank < 0 and ch.edges[("524288_1_0", mail_key)][0].startswith("shr")


def test_tag_links_variable_to_the_push_that_uses_it():
    cfg = make(virtual(65536),
               ("core/str", "str256", [{"_id": 720896, "name": "[Push]On URL", "link0": 0, "link1": PUSH, "value": "/s?a=$65536$"}]),
               ("object", "push", [{"_id": PUSH, "name": "P", "onUri_id": 720896}]))
    push_key = cfg.resources(PUSH)[0].key
    ch = cfg.chain("65536_1_0")
    assert ch.nodes[push_key].rank == 1 and ch.edges[("65536_1_0", push_key)] == ["tag 1"]


def test_discovery_is_limited_per_side():
    n = MAX_PER_SIDE + 20
    ids = list(range(65536, 65536 + n))
    cfg = make(virtual(*ids), ("x-link", "connector", [con(i, [ids[i]], [ids[i + 1]]) for i in range(n - 1)]))
    ch = cfg.chain("65536_1_0")
    assert ch.truncated[">"] and len(ch.nodes) == MAX_PER_SIDE + 1 and not ch.truncated["<"]


def test_unknown_focus_is_rejected():  # noqa
    with pytest.raises(KeyError):
        make(virtual(65536)).chain("999_1_0")


REAL = os.environ.get("IPX_TEST_CONFIG")


@pytest.mark.skipif(not REAL, reason="IPX_TEST_CONFIG non défini")
def test_real_file_chain_invariants():
    from ipxbrowser_core import load_config
    cfg = load_config(REAL)
    keys = [r.key for c in cfg.containers.values() for r in cfg.resources(c.key)] + list(cfg.rules) + list(cfg.scenes)
    assert len(keys) > 100
    for k in keys:
        ch = cfg.chain(k)
        assert not ch.missing and not any(ch.truncated.values()), k
        for n in ch.nodes.values():
            assert n.rank == 0 if n.focus else (n.rank < 0 if n.way == "<" else n.rank > 0), (k, n.key)
            assert all(n.key in ch.nodes[b].after for b in n.before) and all(n.key in ch.nodes[a].before for a in n.after)


def test_connector_focus_has_sources_upstream_and_destinations_downstream():
    cfg = make(virtual(65536, 65537, 65538), ("x-link", "connector", [con(0, [65536], [65537, 65538])]))
    ch = cfg.chain("0_lk")
    assert ch.nodes["0_lk"].category == "connector" and ranks(ch) == {"0_lk": 0, "65536_1_0": -1, "65537_1_0": 1, "65538_1_0": 1}
    assert ch.edges[("65536_1_0", "0_lk")] == ["link 0"] and ch.edges[("0_lk", "65537_1_0")] == ["link 0"]


def test_share_and_tag_focus():
    cfg = make(("core/str", "str32", [{"_id": 524288, "name": "dest", "link0": 0, "link1": 0, "value": "a"}]),
               ("object", "mail", [{"_id": MAIL, "name": "M", "strRecipient_id": [524288]}]))
    mail_key = cfg.resources(MAIL)[0].key
    ch = cfg.chain("1_shr")
    assert ch.nodes["1_shr"].category == "share" and ch.nodes["524288_1_0"].rank == -1 and ch.nodes[mail_key].rank == 1
    cfg = make(virtual(65536), ("core/str", "str256", [{"_id": 720896, "name": "[Push]On URL", "link0": 0, "link1": PUSH, "value": "/s?a=$65536$"}]),
               ("object", "push", [{"_id": PUSH, "name": "P", "onUri_id": 720896}]))
    ch = cfg.chain("1_tag")
    push_key = cfg.resources(PUSH)[0].key
    assert ch.nodes["1_tag"].category == "tag" and ch.nodes["65536_1_0"].rank == -1 and ch.nodes[push_key].rank == 1


def test_chain_view_limits_each_side_to_the_nearest_elements():
    from ipxbrowser_core.views import chain_view
    ids = list(range(65536, 65546))
    cfg = make(virtual(*ids), ("x-link", "connector", [con(i, [ids[i]], [ids[i + 1]]) for i in range(9)]))
    v = chain_view(cfg, cfg.chain("65540_1_0"), 2)                  # 4 en amont, 5 en aval
    assert v["counts"] == {"upstream": 4, "downstream": 5, "loops": 0} and v["limited"] is True
    assert [n["key"] for n in v["nodes"]] == ["65538_1_0", "65539_1_0", "65540_1_0", "65541_1_0", "65542_1_0"]
    assert all(n["kind"] == "resource" and n["card"]["resources"] for n in v["nodes"])
    assert all(e["from"] in {n["key"] for n in v["nodes"]} and e["to"] in {n["key"] for n in v["nodes"]} for e in v["edges"])
