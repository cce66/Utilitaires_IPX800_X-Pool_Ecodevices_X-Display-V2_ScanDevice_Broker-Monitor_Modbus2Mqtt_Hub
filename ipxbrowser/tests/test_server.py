"""Tests du service HTTP : serveur réel sur un port libre, faux IPX800V5 local, dossier de données temporaire."""
import json
import os
import tempfile
import threading
import urllib.error
import urllib.request
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from ipxbrowser_core.server import Settings, make_server

KEY = "CLE-IPX-SECRETE"
IPX_INFO = {"hostName": "IPX", "macAdress": "00-04-A3-01-23-45", "firmwareVersion": "5.7.2", "compiled": "x"}
IO = [{"_id": 65536, "name": "Virtual IO N°1", "link0": 0, "link1": 0, "virtual": True, "on": False},
      {"_id": 65537, "name": "Pompe virtuelle", "link0": 0, "link1": 0, "virtual": True, "on": False}]
CONFIG_LINES = [json.dumps({"ipxVersion": "5.7.2", "anonymized": True}),
                json.dumps({"apiPath": "core", "apiName": "io", "apiOption": "", "response": IO})]
CONFIG = "\n".join(CONFIG_LINES) + "\n"


STATE = {"on": False, "drop": set(), "rename": {}}


class FakeIpx(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        u = urlparse(self.path)
        if parse_qs(u.query).get("ApiKey", [""])[0] != KEY:
            self.send_response(401)
            self.end_headers()
            return
        p = u.path[len("/api/"):]
        body = {"system/info": IPX_INFO, "core/io": IO}.get(p, {"capacity": 3072, "used": 2, "bUpgrade": False} if p.endswith("/usage") else [])
        if p == "core/io":
            body = [dict(o, on=STATE["on"] if o["_id"] == 65536 else o["on"], name=STATE["rename"].get(o["_id"], o["name"])) for o in IO if o["_id"] not in STATE["drop"]]
        if p == "core/io/usage":
            body = {"capacity": 3072, "used": 2, "bUpgrade": False}
        raw = json.dumps(body).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(raw)


@contextmanager
def running(**kw):
    ipx = ThreadingHTTPServer(("127.0.0.1", 0), FakeIpx)
    threading.Thread(target=ipx.serve_forever, daemon=True).start()
    with tempfile.TemporaryDirectory() as d:
        s = Settings(data_dir=d, host="127.0.0.1", port=0, ipx_addr="127.0.0.1:%d" % ipx.server_address[1], ipx_key=KEY, timeout=3)
        for k, v in kw.items():
            setattr(s, k, v)
        srv, svc = make_server(s)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            yield "http://127.0.0.1:%d" % srv.server_address[1], svc
        finally:
            srv.shutdown()
            srv.server_close()
            ipx.shutdown()
            ipx.server_close()


def call(method, url, body=None, headers=None, raw=False):
    data = body if isinstance(body, bytes) else (json.dumps(body).encode() if body is not None else None)
    req = urllib.request.Request(url, data=data, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            text = r.read().decode()
            return r.status, (text if raw else json.loads(text))
    except urllib.error.HTTPError as e:
        text = e.read().decode()
        return e.code, (text if raw else json.loads(text))


def upload(base, name="xxx_v5.7.2 test (10-00).json", data=CONFIG, headers=None):
    return call("POST", base + "/api/configs?name=" + urllib.request.quote(name), data.encode(), headers)


def test_health_status_page_and_unknown_route():
    with running() as (base, svc):
        st, h = call("GET", base + "/api/health")
        assert st == 200 and h["status"] == "ok" and h["configLoaded"] is False and h["ipxConfigured"] is True
        assert KEY not in json.dumps(h)
        st, page = call("GET", base + "/", raw=True)
        assert st == 200 and "<title>ipxbrowser" in page and KEY not in page
        with urllib.request.urlopen(base + "/") as r:                    # en-têtes de sécurité de la page
            assert "default-src 'none'" in r.headers["Content-Security-Policy"] and r.headers["X-Content-Type-Options"] == "nosniff"
        assert call("GET", base + "/api/inconnu")[0] == 404
        assert call("GET", base + "/api/stats")[0] == 409                 # aucune configuration chargée


def test_upload_load_and_queries():
    with running() as (base, svc):
        st, r = upload(base)
        assert st == 200 and r["firmware"] == "5.7.2" and r["apis"] == 1
        assert call("GET", base + "/api/configs")[1]["configs"][0]["name"].startswith("xxx_v5.7.2")
        st, r = call("POST", base + "/api/load", {})                      # sans nom : le plus récent
        assert st == 200 and r["firmware"] == "5.7.2"
        assert call("GET", base + "/api/stats")[1]["variables_total"] == 2
        assert call("GET", base + "/api/health")[1]["configLoaded"] is True
        assert [c["key"] for c in call("GET", base + "/api/free")[1]["free"]] == ["65536", "65537"]
        assert call("GET", base + "/api/search?q=POMPE")[1]["resources"][0]["name"] == "Pompe virtuelle"
        assert call("GET", base + "/api/search")[0] == 400
        assert call("GET", base + "/api/containers?category=virtual")[1]["count"] == 2
        c = call("GET", base + "/api/containers/65537")[1]
        assert c["container"]["type_name"] == "IO" and c["resources"][0]["key"] == "65537_1_0"
        v = call("GET", base + "/api/variables/65537")[1]
        assert v["variable"]["name"] == "Pompe virtuelle" and v["parent"]["key"] == "65537"
        assert call("GET", base + "/api/variables/1")[0] == 404
        assert call("GET", base + "/api/errors?level=identification")[1]["count"] == 0


def test_access_key_protects_everything_but_health():
    with running(access_key="secret-service") as (base, svc):
        assert call("GET", base + "/api/health")[0] == 200
        assert call("GET", base + "/api/configs")[0] == 401
        assert call("GET", base + "/api/configs", headers={"X-Access-Key": "faux"})[0] == 401
        assert call("GET", base + "/api/configs", headers={"X-Access-Key": "secret-service"})[0] == 200
        assert call("GET", base + "/api/configs", headers={"Authorization": "Bearer secret-service"})[0] == 200
        assert upload(base)[0] == 401
        assert call("GET", base + "/api/health")[1]["authRequired"] is True


def test_file_names_are_validated():
    with running() as (base, svc):
        for bad in ("../x.json", "a/b.json", ".cache.json", "x.txt", "x" * 200 + ".json"):
            st, _ = call("POST", base + "/api/load", {"file": bad})
            assert st == 400, bad
            assert upload(base, name=bad)[0] == 400, bad
        assert call("POST", base + "/api/load", {"file": "absent.json"})[0] == 404
        assert upload(base, name="config été (modifiée).json")[0] == 200                  # les accents sont acceptés
        assert call("POST", base + "/api/load", {"file": "config été (modifiée).json"})[0] == 200
        for bad in ("a\\b.json", "..\\x.json", "x\x00.json", "x/../y.json"):
            assert call("POST", base + "/api/load", {"file": bad})[0] == 400, bad
        assert upload(base)[0] == 200 and upload(base)[0] == 409           # pas d’écrasement implicite
        assert upload(base, name="xxx_v5.7.2 test (10-00).json")[0] == 409
        assert call("POST", base + "/api/configs?name=xxx_v5.7.2%20test%20(10-00).json&overwrite=1", CONFIG.encode())[0] == 200


def test_invalid_file_is_rejected_with_line_number():
    with running() as (base, svc):
        st, r = upload(base, name="casse.json", data='{"ipxVersion":"1"}\n{pas du json\n')
        assert st == 422 and "ligne 2" in r["error"]
        assert not os.listdir(svc.configs_dir)                             # rien n’est enregistré


def test_download_from_ipx_anonymizes_and_loads():
    with running() as (base, svc):
        st, r = call("POST", base + "/api/download", {})
        assert st == 200, r
        assert r["file"] == "current_xxx_v5.7.2.json" and r["saved"].startswith("xxx_v5.7.2 ") and r["changed"] is True
        assert r["anonymized"] is True and r["loaded"]["firmware"] == "5.7.2"
        assert KEY not in json.dumps(r) and "00-04-A3-01-23-45" not in json.dumps(r)
        assert call("GET", base + "/api/stats")[1]["variables_total"] == 2
        with open(os.path.join(svc.configs_dir, r["file"]), encoding="utf-8") as f:
            text = f.read()
        assert "00-04-A3-01-23-45" not in text and "xx-xx-xx-xx-xx-xx" in text and KEY not in text
        assert open(os.path.join(svc.configs_dir, r["saved"]), encoding="utf-8").read() == text


def test_download_guards():
    with running() as (base, svc):
        assert call("POST", base + "/api/download", {"anonymize": False})[0] == 403          # export brut interdit par défaut
        assert call("POST", base + "/api/download", {"extra": ["pas un chemin"]})[0] == 400
        assert svc.download_lock.acquire(blocking=False)
        try:
            assert call("POST", base + "/api/download", {})[0] == 409                        # déjà en cours
        finally:
            svc.download_lock.release()
    with running(allow_raw=True) as (base, svc):
        st, r = call("POST", base + "/api/download", {"anonymize": False})
        assert st == 200 and r["file"] == "current_Ipx_v5.7.2.json" and r["saved"].startswith("Ipx_v") and r["anonymized"] is False
    with running(ipx_key="") as (base, svc):
        assert call("POST", base + "/api/download", {})[0] == 409
    with running(ipx_key="MAUVAISE") as (base, svc):
        st, r = call("POST", base + "/api/download", {})
        assert st == 502 and "MAUVAISE" not in json.dumps(r)
    with running(ipx_addr="127.0.0.1:1") as (base, svc):
        assert call("POST", base + "/api/download", {})[0] == 502


def test_rules_and_chain_routes():
    en, res = {"_id": 65700}, {"_id": 65701}
    lines = [json.dumps({"ipxVersion": "5.7.2"}),
             json.dumps({"apiPath": "core", "apiName": "io", "response": IO + [
                 {"_id": 65700, "name": "en", "link0": 0, "link1": 0, "on": False}, {"_id": 65701, "name": "res", "link0": 0, "link1": 0, "on": False}]}),
             json.dumps({"apiPath": "x-link", "apiName": "connector", "response": [
                 {"_id": 10485760, "name": "c", "type": "io", "actionList": [1], "inputList_id": [65536], "outputList_id": [65537]}]}),
             json.dumps({"apiPath": "rule-engine", "apiName": "rule", "response": [
                 {"_id": 10616832, "name": "R0", "scene": 10551296, "ioEnable": en, "ioResult": res, "inputList": [], "outputList": [65536]}]})]
    with running() as (base, svc):
        assert upload(base, data="\n".join(lines) + "\n")[0] == 200 and call("POST", base + "/api/load", {})[0] == 200
        r = call("GET", base + "/api/rules?errors=1")[1]
        assert r["count"] == 1 and r["rules"][0]["errors"] == ["events list empty", "action list : action missing"]
        assert call("GET", base + "/api/rules/0")[1]["name"] == "R0" and call("GET", base + "/api/rules/9")[0] == 404
        ch = call("GET", base + "/api/chain/65537_1_0")[1]
        by = {n["key"]: n for n in ch["nodes"]}
        assert ch["focus"] == "65537_1_0" and by["65537_1_0"]["rank"] == 0 and by["65536_1_0"]["rank"] == -1
        assert {"from": "65536_1_0", "to": "65537_1_0", "refs": ["link 0"]} in ch["edges"]
        assert ch["truncated"] == {"before": False, "after": False}
        assert call("GET", base + "/api/chain/999_1_0")[0] == 404 and call("GET", base + "/api/chain/abc")[0] == 404
        assert call("GET", base + "/api/chain/0_rl")[1]["nodes"][0]["category"] == "rule"


def test_selector_routes():
    lines = [json.dumps({"ipxVersion": "5.7.2"}),
             json.dumps({"apiPath": "core", "apiName": "io", "response": IO + [{"_id": 65538, "name": "Libre", "link0": 0, "link1": 0, "virtual": True, "on": False}]}),
             json.dumps({"apiPath": "x-link", "apiName": "connector", "response": [
                 {"_id": 10485760, "name": "c", "type": "io", "actionList": [1], "inputList_id": [65536], "outputList_id": [65537]}]})]
    with running() as (base, svc):
        assert upload(base, data="\n".join(lines) + "\n")[0] == 200 and call("POST", base + "/api/load", {})[0] == 200
        t = call("GET", base + "/api/tiles")[1]
        assert t["groups"]["virtual"] == [{"type": "IO", "count": 3}] and t["special"]["connectors"] == 1 and t["special"]["free"] == 1
        assert call("GET", base + "/api/cards?type=IO")[1]["count"] == 3
        assert [c["key"] for c in call("GET", base + "/api/cards?free=1")[1]["cards"]] == ["65538"]
        assert call("GET", base + "/api/cards?keys=65536,999")[1]["count"] == 1 and call("GET", base + "/api/cards?q=libre")[1]["count"] == 1
        assert call("GET", base + "/api/cards?limit=x")[0] == 400
        assert call("GET", base + "/api/cards?type=IO&limit=2")[1]["truncated"] is True
        assert call("GET", base + "/api/connectors/0")[1]["sources"][0]["id"] == 65536 and call("GET", base + "/api/connectors/9")[0] == 404
        assert call("GET", base + "/api/scenes")[1]["scenes"] == [] and call("GET", base + "/api/scenes/9")[0] == 404
        assert call("GET", base + "/api/shares")[1]["shares"] == [] and call("GET", base + "/api/tags")[1]["tags"] == []
        v = call("GET", base + "/api/variables/65536")[1]
        assert v["view"]["pastilles"] == [{"kind": "link", "text": "0 -", "ref": "0"}] and v["variable"]["name"] == "Virtual IO N°1"


def test_chain_route_with_cards_and_limit():
    lines = [json.dumps({"ipxVersion": "5.7.2"}),
             json.dumps({"apiPath": "core", "apiName": "io", "response": [
                 {"_id": 65536 + i, "name": "V%d" % i, "link0": 0, "link1": 0, "virtual": True, "on": False} for i in range(6)]}),
             json.dumps({"apiPath": "x-link", "apiName": "connector", "response": [
                 {"_id": 10485760 + i, "name": "c%d" % i, "type": "io", "actionList": [1], "inputList_id": [65536 + i], "outputList_id": [65537 + i]} for i in range(5)]})]
    with running() as (base, svc):
        assert upload(base, data="\n".join(lines) + "\n")[0] == 200 and call("POST", base + "/api/load", {})[0] == 200
        d = call("GET", base + "/api/chain/65538_1_0?cards=1&limit=1")[1]
        assert d["counts"] == {"upstream": 2, "downstream": 3, "loops": 0} and d["limited"] and len(d["nodes"]) == 3
        assert d["nodes"][0]["card"]["resources"][0]["variables"][0]["pastilles"] and d["limit"] == 1
        assert call("GET", base + "/api/chain/65538_1_0?cards=1&limit=x")[0] == 400
        k = call("GET", base + "/api/chain/2_lk?cards=1")[1]
        assert k["focus"] == "2_lk" and {n["kind"] for n in k["nodes"]} == {"connector", "resource"} and k["counts"] == {"upstream": 3, "downstream": 3, "loops": 0}
        assert "nodes" in call("GET", base + "/api/chain/65538_1_0")[1] and "card" not in call("GET", base + "/api/chain/65538_1_0")[1]["nodes"][0]


def test_refresh_updates_values_and_reports_changes():
    STATE.update(on=False, drop=set())
    with running(refresh_min_interval=0) as (base, svc):
        assert call("POST", base + "/api/refresh")[0] == 409                      # aucune configuration chargée
        assert call("POST", base + "/api/download", {})[0] == 200
        r = call("POST", base + "/api/refresh")[1]
        assert r["changed"] == 0 and r["configChanged"] is False and r["byCategory"] == {"io": 0}
        STATE["on"] = True
        r = call("POST", base + "/api/refresh")[1]
        assert r["changed"] == 1 and r["byCategory"] == {"io": 1} and r["added"] == [] and r["removed"] == []
        assert call("GET", base + "/api/variables/65536")[1]["view"]["text"] == "on"
        h = call("GET", base + "/api/health")[1]
        assert h["refresh"]["changed"] == 1 and KEY not in json.dumps(h)
        STATE["drop"] = {65537}
        r = call("POST", base + "/api/refresh")[1]
        assert r["removed"] == [65537] and r["configChanged"] is True
        assert call("POST", base + "/api/load", {})[0] == 200                      # un rechargement remet l’état à zéro
        assert call("GET", base + "/api/health")[1]["refresh"] is None
    STATE.update(on=False, drop=set())


def test_refresh_is_rate_limited_and_guarded():
    STATE.update(on=False, drop=set())
    with running() as (base, svc):                                                  # intervalle minimal par défaut
        call("POST", base + "/api/download", {})
        first = call("POST", base + "/api/refresh")[1]
        again = call("POST", base + "/api/refresh")[1]
        assert "skipped" not in first and again["skipped"] is True and again["at"] == first["at"]
    with running(ipx_key="") as (base, svc):
        upload(base)
        call("POST", base + "/api/load", {})
        assert call("POST", base + "/api/refresh")[0] == 409                        # IPX non configuré
    with running(refresh_min_interval=0) as (base, svc):
        call("POST", base + "/api/download", {})
        svc.s.ipx_key = "MAUVAISE"
        st, r = call("POST", base + "/api/refresh")
        assert st == 502 and "MAUVAISE" not in json.dumps(r)


def test_health_reports_errors_by_level_ipx_info_and_load_time():
    lines = [json.dumps({"ipxVersion": "5.7.2"}),
             json.dumps({"apiPath": "system", "apiName": "info", "response": {"productName": "IPX800V5", "familyDevice": "IPX", "hostName": "maison", "macAdress": "xx", "firmwareVersion": "5.7.2", "compiled": "May 19 2026"}}),
             json.dumps({"apiPath": "core", "apiName": "io", "response": IO}),
             json.dumps({"apiPath": "rule-engine", "apiName": "rule", "response": [
                 {"_id": 10616832, "name": "R0", "scene": 10551296, "ioEnable": {"_id": 65700}, "ioResult": {"_id": 65701}, "inputList": [], "outputList": []}]})]
    with running() as (base, svc):
        assert call("GET", base + "/api/health")[1]["errors"] == {"total": 0} and call("GET", base + "/api/health")[1]["ipx"]["hostName"] == ""
        assert upload(base, data="\n".join(lines) + "\n")[0] == 200 and call("POST", base + "/api/load", {})[0] == 200
        h = call("GET", base + "/api/health")[1]
        assert h["ipx"] == {"productName": "IPX800V5", "familyDevice": "IPX", "hostName": "maison", "macAdress": "xx", "firmwareVersion": "5.7.2", "compiled": "May 19 2026"}
        assert h["errors"]["total"] >= 1 and h["errors"].get("configuration", 0) >= 1 and h["loadSeconds"] >= 0 and h["fileModified"].startswith("20")


def test_settings_read_the_access_key_from_ipxbrowser_access_key_only():
    from ipxbrowser_core.server import Settings
    assert Settings.from_env({"IPXBROWSER_ACCESS_KEY": " cle "}).access_key == "cle"
    assert Settings.from_env({}).access_key == ""
    assert Settings.from_env({}).allow_write is False and Settings.from_env({"IPXBROWSER_ALLOW_WRITE": "1"}).allow_write is True


def test_a_bad_configuration_file_never_prevents_startup():
    from ipxbrowser_core.server import ApiError
    with running() as (base, svc):
        svc.load = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("fichier inattendu"))
        svc.startup_load()                                               # ne lève rien
        assert call("GET", base + "/api/health")[1]["configLoaded"] is False
        svc.load = lambda *a, **k: (_ for _ in ()).throw(ApiError(404, "aucun fichier"))
        svc.startup_load()
