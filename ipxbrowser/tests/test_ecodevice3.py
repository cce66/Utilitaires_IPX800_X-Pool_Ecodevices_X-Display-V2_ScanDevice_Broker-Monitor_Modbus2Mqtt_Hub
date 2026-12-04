"""Ecodevice3 : API plugin/ecodevice3 relevée (valeurs sans identifiants), rattachement des variables par nom de fonction, anonymisation."""
from ipxbrowser_core import downloader
from tests.test_core import io, make

ED3 = 3211264
API = {"_id": ED3, "name": "ED3 N°0", "errorStatus": "0x0000", "serverName": "192.168.1.162", "port": 80, "apikey": "secret-key",
       "ioDInput": ["off", "off", "off", "off"], "ioRelays": ["off", "off"], "ioRelayState": ["off", "off"], "anaTore": [1, 2, 3, 4, 5, 6, 7, 8],
       "consoPost": [1, 2, 3, 4, 5, 6, 7, 8], "consoInfo": [1, 2, 3, 4, 5, 6, 7, 8, 9, 10], "ioEnable": "on", "status": 0}
VARS = [io(65776, "[ED3 N°0]Relay cmd 1", 0, ED3), io(65777, "[ED3 N°0]Relay state 1", 0, ED3), io(65849, "[ED3 N°0]Enable", 0, ED3)]


def build(api_before_rules):
    apis = [("core", "io", VARS), ("plugin", "ecodevice3", [API]), ("x-link", "connector", [])] if api_before_rules else \
           [("core", "io", VARS), ("x-link", "connector", []), ("plugin", "ecodevice3", [API])]       # API ajoutée en fin de fichier (--extra)
    return make(*apis)


def summary(cfg):
    c = cfg.container(str(ED3))
    return (c.type_name, sorted(c.groups), [k for g in c.groups.values() for k in g.parameters], [k for g in c.groups.values() for k in g.status],
            sorted(v.parent_key for v in cfg.variables.values()), [e.kind for e in cfg.errors])


def test_real_api_gives_parameters_status_and_attached_variables_without_errors():
    cfg = build(True)
    c = cfg.container(str(ED3))
    params = {k: p.value for g in c.groups.values() for k, p in g.parameters.items()}
    status = {k: p.value for g in c.groups.values() for k, p in g.status.items()}
    assert c.type_name == "Ecodevice3" and params == {"Server": "192.168.1.162", "Port": 80, "Api key": "secret-key"} and status == {"Status": "Connected"}
    assert cfg.errors == [] and cfg.variable(65776).function == "Relay cmd 1" and cfg.variable(65849).parent_key == "%d_0_0" % ED3
    assert cfg.variable(65776).parent_key == "%d_1_65776" % ED3


def test_order_of_apis_in_the_file_does_not_matter():
    assert summary(build(True)) == summary(build(False))


def test_without_api_variables_are_still_attached_provisionally():
    cfg = make(("core", "io", VARS), ("x-link", "connector", []))
    c = cfg.container(str(ED3))
    assert c.type_name == "Ecodevice3" and cfg.errors == [] and not any(g.parameters for g in c.groups.values())


def test_ecodevice3_server_port_and_apikey_are_anonymized():
    entry = {"apiName": "ecodevice3", "response": [dict(API)]}
    counts = downloader.anonymize([entry], False)
    r = entry["response"][0]
    assert (r["serverName"], r["port"], r["apikey"]) == ("xx.xx.xx.xx", "xx", "xxx") and r["status"] == 0 and r["ioRelays"] == ["off", "off"]
    assert counts["ecodevice3.serverName"] == counts["ecodevice3.port"] == counts["ecodevice3.apikey"] == 1


def test_ecodevice3_is_in_the_default_requests():
    assert ["plugin", "ecodevice3", ""] in downloader.REQUESTS
