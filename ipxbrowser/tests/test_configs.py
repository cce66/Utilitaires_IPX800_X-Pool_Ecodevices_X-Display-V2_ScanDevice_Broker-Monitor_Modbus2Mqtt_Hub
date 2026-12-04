"""Tests de la gestion des fichiers de configuration et de la comparaison de configurations."""
import json
import os

from ipxbrowser_core import compare, parse_lines
from tests.test_core import PUSH, io
from tests.test_server import CONFIG, call, running, upload

IPX_INFO = {"hostName": "IPX", "macAdress": "00-04-A3-01-23-45", "firmwareVersion": "5.7.2", "compiled": "x"}


def raw(*apis, header=None):
    lines = [json.dumps(header or {"ipxVersion": "5.7.2"})]
    lines += [json.dumps({"apiPath": a[0], "apiName": a[1], "apiOption": "", "response": a[2]}) for a in apis]
    return parse_lines(lines)


def vio(i, name, on=False, link1=0):
    return dict(io(i, name, 0, link1, True), on=on)


# ---------------------------------------------------------------- comparaison
def test_identical_configurations_ignore_dynamic_values():
    a = raw(("core", "io", [vio(65536, "a", False)]), ("system", "info", IPX_INFO))
    b = raw(("core", "io", [vio(65536, "a", True)]), ("system", "info", dict(IPX_INFO, compiled="autre date")))
    r = compare.compare_configs(a, b)
    assert r["identical"] is True and r["sections"] == [] and "Identical" in r["text"]


def test_added_removed_and_changed_elements_by_section():
    a = raw(("system", "info", IPX_INFO), ("core", "io", [vio(65536, "a"), vio(65537, "b")]),
            ("object", "push", [{"_id": PUSH, "name": "P", "port": 80, "errorStatus": "0x0000", "onUri_id": 720896}]),
            ("rule-engine", "rule", [{"_id": 10616832, "name": "R", "scene": 10551296, "inputList": [1, 65536, 10, 65537], "outputList": [1, 65537],
                                      "ioEnable": {"_id": 65700, "on": True}, "ioResult": {"_id": 65701, "on": False}}]))
    b = raw(("system", "info", dict(IPX_INFO, firmwareVersion="5.8.0")), ("core", "io", [vio(65536, "renommée"), vio(65600, "c")]),
            ("object", "push", [{"_id": PUSH, "name": "P", "port": 8080, "errorStatus": "0x0001", "onUri_id": 720896}]),
            ("rule-engine", "rule", [{"_id": 10616832, "name": "R", "scene": 10551296, "inputList": [1, 65536, 20, 65537], "outputList": [1, 65537],
                                      "ioEnable": {"_id": 65700, "on": False}, "ioResult": {"_id": 65701, "on": True}}]))
    r = compare.compare_configs(a, b, "avant", "après")
    assert r["identical"] is False and r["summary"] == {"onlyIn1": 1, "onlyIn2": 1, "changed": 4}
    by = {s["section"]: s["items"] for s in r["sections"]}
    assert [s["section"] for s in r["sections"]] == ["information", "variables", "ressources", "règles"]       # ordre de la notice
    assert by["information"][0]["changes"] == [{"key": "firmwareVersion", "old": "5.7.2", "new": "5.8.0"}]
    assert {(i["id"], i["status"]) for i in by["variables"]} == {(65536, "changed"), (65537, "only1"), (65600, "only2")}
    assert by["ressources"][0]["changes"] == [{"key": "port", "old": 80, "new": 8080}]                        # errorStatus ignoré
    chg = by["règles"][0]["changes"]
    assert len(chg) == 1 and chg[0]["old"][2] == "And" and chg[0]["new"][2] == "Or"                            # opérateurs décodés
    assert "no element." in r["text"] and "firmwareVersion" in r["text"]


def test_string_parameters_are_compared_but_outputs_are_not():
    a = raw(("core/str", "str32", [{"_id": 524288, "name": "param", "link0": 0, "link1": 0, "value": "x"},
                                    {"_id": 524289, "name": "sortie", "link0": PUSH, "link1": 0, "value": "1"}]))
    b = raw(("core/str", "str32", [{"_id": 524288, "name": "param", "link0": 0, "link1": 0, "value": "y"},
                                    {"_id": 524289, "name": "sortie", "link0": PUSH, "link1": 0, "value": "2"}]))
    items = compare.compare_configs(a, b)["sections"][0]["items"]
    assert [(i["id"], i["changes"][0]["new"]) for i in items] == [(524288, "y")]


# ---------------------------------------------------------------- fichiers
def test_rename_copy_delete_and_anonymize_files():
    raw_cfg = "\n".join([json.dumps({"ipxVersion": "5.7.2"}),
                         json.dumps({"apiPath": "system", "apiName": "info", "response": IPX_INFO}),
                         json.dumps({"apiPath": "core", "apiName": "io", "response": [vio(65536, "a")]})]) + "\n"
    with running() as (base, svc):
        assert upload(base, name="Ipx_v5.7.2 raw.json", data=raw_cfg)[0] == 200
        assert upload(base, name="xxx_v5.7.2 test (10-00).json")[0] == 200
        assert call("POST", base + "/api/load", {"file": "xxx_v5.7.2 test (10-00).json"})[0] == 200
        names = {c["name"]: c for c in call("GET", base + "/api/configs")[1]["configs"]}
        assert names["xxx_v5.7.2 test (10-00).json"]["loaded"] is True and names["xxx_v5.7.2 test (10-00).json"]["anonymized"] is True
        assert names["Ipx_v5.7.2 raw.json"]["anonymized"] is False
        # anonymisation d'un fichier brut
        r = call("POST", base + "/api/configs/anonymize", {"file": "Ipx_v5.7.2 raw.json"})[1]
        assert r["file"] == "xxx_v5.7.2 raw.json" and r["maskedValues"] == 1
        text = open(os.path.join(svc.configs_dir, r["file"]), encoding="utf-8").read()
        assert "00-04-A3-01-23-45" not in text and "xx-xx-xx-xx-xx-xx" in text and '"anonymized":true' in text
        assert call("POST", base + "/api/configs/anonymize", {"file": "Ipx_v5.7.2 raw.json"})[1]["file"] == "xxx_v5.7.2 raw (2).json"      # pas d'écrasement
        # copie
        c = call("POST", base + "/api/configs/copy", {})[1]
        assert c["saved"] == "copy_v5.7.2 test (10-00).json" and os.path.isfile(os.path.join(svc.configs_dir, c["saved"]))
        # renommage (y compris du fichier chargé)
        assert call("POST", base + "/api/configs/rename", {"file": "xxx_v5.7.2 test (10-00).json", "newName": "ma config.json"})[0] == 200
        assert call("GET", base + "/api/health")[1]["file"] == "ma config.json"
        assert call("POST", base + "/api/configs/rename", {"file": "ma config.json", "newName": "Ipx_v5.7.2 raw.json"})[0] == 409
        assert call("POST", base + "/api/configs/rename", {"file": "ma config.json", "newName": "../x.json"})[0] == 400
        assert call("POST", base + "/api/configs/rename", {"file": "absent.json", "newName": "x.json"})[0] == 404
        assert call("POST", base + "/api/configs/rename", {"newName": "x.json"})[0] == 400
        # suppression : refus pour le fichier chargé
        assert call("POST", base + "/api/configs/delete", {"files": ["ma config.json"]})[0] == 409
        assert call("POST", base + "/api/configs/delete", {"files": ["Ipx_v5.7.2 raw.json", c["saved"]]})[1]["deleted"] == ["Ipx_v5.7.2 raw.json", c["saved"]]
        assert call("POST", base + "/api/configs/delete", {"files": ["Ipx_v5.7.2 raw.json"]})[0] == 404
        assert call("POST", base + "/api/configs/delete", {"files": []})[0] == 400


def test_compare_route():
    lines = [json.loads(l) for l in CONFIG.splitlines()]
    lines[1]["response"][0]["name"] = "Renommée"                      # changement de configuration
    lines[1]["response"][1]["on"] = True                              # changement de valeur : ignoré
    changed = "\n".join(json.dumps(l) for l in lines) + "\n"
    with running() as (base, svc):
        assert upload(base, name="a.json")[0] == 200 and upload(base, name="b.json", data=changed)[0] == 200
        r = call("POST", base + "/api/compare", {"file1": "a.json", "file2": "b.json"})[1]
        assert r["summary"]["changed"] == 1 and r["sections"][0]["items"][0]["changes"][0] == {"key": "name", "old": "Virtual IO N°1", "new": "Renommée"}
        assert call("POST", base + "/api/compare", {"file1": "a.json", "file2": "a.json"})[1]["identical"] is True
        assert call("POST", base + "/api/compare", {"file1": "a.json"})[0] == 400
        assert call("POST", base + "/api/compare", {"file1": "a.json", "file2": "absent.json"})[0] == 404
        upload(base, name="casse.json", data='{"ipxVersion":"1"}\n') ; open(os.path.join(svc.configs_dir, "mauvais.json"), "w").write("{pas du json\n")
        assert call("POST", base + "/api/compare", {"file1": "a.json", "file2": "mauvais.json"})[0] == 422
