"""Tests de l'écriture de variables : désactivée par défaut, clé d'accès obligatoire, confirmation, relecture, journal."""
import json
import os
import re
import tempfile
import threading
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

from ipxbrowser_core.server import Settings, make_server
from tests.test_core import io
from tests.test_server import call

KEY, ACCESS = "CLE-IPX-SECRETE", "cle-service"
VARS = {}
WRITES = []
MODE = {"refuse": False, "ignore": False}


def reset():
    VARS.clear()
    VARS.update({65536: {"on": False}, 65537: {"on": True}, 196608: {"value": 20.0}, 524288: {"value": "x"}})
    WRITES.clear()
    MODE.update(refuse=False, ignore=False)


class FakeIpx(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body=None):
        raw = json.dumps(body if body is not None else {}).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(raw)

    def _target(self):
        u = urlparse(self.path)
        if parse_qs(u.query).get("ApiKey", [""])[0] != KEY:
            return None
        m = re.fullmatch(r"/api/core/(io|ana|str)/(\d+)", u.path)
        return (m.group(1), int(m.group(2))) if m and int(m.group(2)) in VARS else None

    def do_GET(self):
        t = self._target()
        if t is None:
            return self._send(404)
        self._send(200, dict(VARS[t[1]], _id=t[1]))

    def do_PUT(self):
        t = self._target()
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        if t is None:
            return self._send(404)
        WRITES.append((self.path.split("?")[0], body))
        if MODE["refuse"]:
            return self._send(403)
        if not MODE["ignore"]:
            if t[0] == "io" and body.get("toggle"):
                VARS[t[1]]["on"] = not VARS[t[1]]["on"]
            elif "value" in body:
                VARS[t[1]]["value"] = body["value"]
        self._send(200)


CONFIG = "\n".join([json.dumps({"ipxVersion": "5.7.2"}),
                    json.dumps({"apiPath": "core", "apiName": "io", "response": [
                        io(65536, "isolée", virtual=True), io(65537, "reliée", virtual=True), io(65538, "autre", virtual=True)]}),
                    json.dumps({"apiPath": "core/ana/ana8", "apiName": "ana8", "response": [
                        {"_id": 196608, "name": "consigne", "link0": 0, "link1": 0, "unit": "°C", "nbdecimal": 1, "virtual": True, "value": 20.0}]}),
                    json.dumps({"apiPath": "core/str", "apiName": "str32", "response": [
                        {"_id": 524288, "name": "texte", "link0": 0, "link1": 0, "value": "x"}]}),
                    json.dumps({"apiPath": "x-link", "apiName": "connector", "response": [
                        {"_id": 10485760, "name": "c", "type": "io", "actionList": [1], "inputList_id": [65537], "outputList_id": [65538]}]})]) + "\n"


@contextmanager
def writing(allow=True, access=ACCESS, **kw):
    reset()
    ipx = ThreadingHTTPServer(("127.0.0.1", 0), FakeIpx)
    threading.Thread(target=ipx.serve_forever, daemon=True).start()
    with tempfile.TemporaryDirectory() as d:
        s = Settings(data_dir=d, host="127.0.0.1", port=0, ipx_addr="127.0.0.1:%d" % ipx.server_address[1], ipx_key=KEY, access_key=access,
                     allow_write=allow, timeout=3, **kw)
        srv, svc = make_server(s)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        base = "http://127.0.0.1:%d" % srv.server_address[1]
        h = {"X-Access-Key": access} if access else {}
        os.makedirs(os.path.join(d, "configs"), exist_ok=True)
        open(os.path.join(d, "configs", "c.json"), "w", encoding="utf-8").write(CONFIG)
        call("POST", base + "/api/load", {"file": "c.json"}, h)
        try:
            yield base, svc, h, d
        finally:
            srv.shutdown(), srv.server_close(), ipx.shutdown(), ipx.server_close()


def put(base, h, vid, value, **extra):
    time.sleep(0.35)                                   # intervalle minimal entre deux écritures
    return call("POST", "%s/api/variables/%d/write" % (base, vid), dict({"value": value}, **extra), h)


def test_write_is_disabled_by_default():
    with writing(allow=False) as (base, svc, h, d):
        st, r = put(base, h, 65536, True, confirm=True)
        assert st == 403 and "IPXBROWSER_ALLOW_WRITE" in r["error"] and WRITES == []
        health = call("GET", base + "/api/health")[1]
        assert health["writeAllowed"] is False and "IPXBROWSER_ALLOW_WRITE" in health["writeReason"]


def test_write_requires_an_access_key_on_the_service():
    with writing(allow=True, access="") as (base, svc, h, d):
        st, r = put(base, h, 65536, True, confirm=True)
        assert st == 403 and "clé d’accès" in r["error"] and WRITES == []
        assert call("GET", base + "/api/health")[1]["writeAllowed"] is False
    with writing() as (base, svc, h, d):
        assert call("POST", base + "/api/variables/65536/write", {"value": True, "confirm": True})[0] == 401      # sans en-tête
        assert call("GET", base + "/api/health")[1]["writeAllowed"] is True


def test_dry_run_previews_without_sending_and_confirmation_is_required():
    with writing() as (base, svc, h, d):
        st, r = put(base, h, 65536, True, dryRun=True)
        assert st == 200 and r["dryRun"] is True and r["sent"] is False and r["before"] is False and r["isolated"] is True
        assert r["request"] == {"method": "PUT", "path": "/api/core/io/65536", "body": {"toggle": True}} and KEY not in json.dumps(r)
        st, r = put(base, h, 65536, True)
        assert st == 400 and "confirmation" in r["error"]
        assert put(base, h, 65536, True, confirm="oui")[0] == 400                                                 # seul true est accepté
        assert WRITES == []


def test_io_write_toggles_only_when_needed_and_verifies():
    with writing() as (base, svc, h, d):
        st, r = put(base, h, 65536, True, confirm=True)
        assert st == 200 and r["sent"] is True and r["before"] is False and r["after"] is True and r["verified"] is True
        assert WRITES == [("/api/core/io/65536", {"toggle": True})] and svc.config.variable(65536).value is True
        st, r = put(base, h, 65536, "on", confirm=True)                                                           # déjà à on : aucune requête
        assert st == 200 and r["noop"] is True and r["sent"] is False and len(WRITES) == 1
        assert put(base, h, 65536, "off", confirm=True)[1]["after"] is False
        assert put(base, h, 65536, 1, confirm=True)[1]["after"] is True and len(WRITES) == 3
        assert put(base, h, 65536, "peut-être", confirm=True)[0] == 400 and put(base, h, 65536, 5, confirm=True)[0] == 400


def test_analog_and_string_writes():
    with writing() as (base, svc, h, d):
        r = put(base, h, 196608, 42.5, confirm=True)[1]
        assert r["after"] == 42.5 and r["verified"] is True and WRITES[-1] == ("/api/core/ana/196608", {"value": 42.5})
        assert svc.config.variable(196608).value == 42.5
        assert put(base, h, 196608, "abc", confirm=True)[0] == 400 and put(base, h, 196608, True, confirm=True)[0] == 400
        assert put(base, h, 196608, 1e15, confirm=True)[0] == 400
        r = put(base, h, 524288, "bonjour", confirm=True)[1]
        assert r["after"] == "bonjour" and WRITES[-1] == ("/api/core/str/524288", {"value": "bonjour"})
        assert put(base, h, 524288, "x" * 33, confirm=True)[0] == 400                                              # str32 : 32 caractères au plus
        assert put(base, h, 524288, 12, confirm=True)[0] == 400


def test_effects_are_reported_for_connected_variables():
    with writing() as (base, svc, h, d):
        assert put(base, h, 65536, True, dryRun=True)[1]["effects"] == []
        r = put(base, h, 65537, False, dryRun=True)[1]
        assert r["isolated"] is False and r["effects"] and "interconnectée" in r["effects"][0]


def test_ipx_refusal_and_silent_failure_are_reported():
    with writing() as (base, svc, h, d):
        MODE["refuse"] = True
        st, r = put(base, h, 65536, True, confirm=True)
        assert st == 502 and "refusé" in r["error"] and KEY not in json.dumps(r) and svc.config.variable(65536).value is False
        MODE.update(refuse=False, ignore=True)                                                                    # l'IPX répond 200 mais ne change rien
        r = put(base, h, 65536, True, confirm=True)[1]
        assert r["sent"] is True and r["verified"] is False and r["after"] is False


def test_unknown_variable_and_missing_value():
    with writing() as (base, svc, h, d):
        assert put(base, h, 1, True, confirm=True)[0] == 404
        assert call("POST", base + "/api/variables/65536/write", {"confirm": True}, h)[0] == 400


def test_write_rate_limit_and_audit_log():
    with writing() as (base, svc, h, d):
        assert put(base, h, 65536, True, confirm=True)[0] == 200
        st, r = call("POST", base + "/api/variables/196608/write", {"value": 1, "confirm": True}, h)                # immédiatement après
        assert st == 409 and "rapprochées" in r["error"]
        put(base, h, 196608, 7, confirm=True)
        lines = [json.loads(l) for l in open(os.path.join(d, "writes.log"), encoding="utf-8")]
        assert [(l["id"], l["requested"], l["verified"]) for l in lines] == [(65536, True, True), (196608, 7, True)]
        assert all(KEY not in json.dumps(l) and l["client"] == "127.0.0.1" for l in lines)
