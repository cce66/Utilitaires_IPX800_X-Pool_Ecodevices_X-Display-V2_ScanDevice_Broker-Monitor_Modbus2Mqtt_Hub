"""Tests de la capture de courbes : voies, relevés, capacité, erreurs, fichiers CSV et routes."""
import json
import os
import tempfile
import time
from types import SimpleNamespace

import pytest

from ipxbrowser_core import graph as graph_mod
from ipxbrowser_core.graph import Graph, GraphError
from tests.test_core import io, make
from tests.test_server import call, running, upload

CFG = make(("core", "io", [io(65536, "relais", virtual=True), io(65537, "porte", virtual=True)]),
           ("core/ana/ana8", "ana8", [{"_id": 196608, "name": "temp", "link0": 0, "link1": 0, "unit": "°C", "nbdecimal": 1, "virtual": True, "value": 20.0},
                                       {"_id": 196609, "name": "puissance", "link0": 0, "link1": 0, "unit": "W", "nbdecimal": 0, "virtual": True, "value": 5}]),
           ("core/str", "str32", [{"_id": 524288, "name": "texte", "link0": 0, "link1": 0, "value": "x"}]))
NAMER = lambda i: (CFG.variables[i].name, CFG.variables[i].unit) if i in CFG.variables else None


class Fake:
    """Récupération simulée : io alterne à chaque relevé, ana augmente."""
    def __init__(self, fail_from=None):
        self.n, self.calls, self.fail_from = 0, [], fail_from

    def __call__(self, path, name, opt):
        self.calls.append((path, name, opt))
        if self.fail_from is not None and len(self.calls) >= self.fail_from:
            raise RuntimeError("IPX injoignable")
        if name == "io":
            self.n += 1
            return [{"_id": 65536, "on": self.n % 2 == 1}, {"_id": 65537, "on": True}]
        return [{"_id": 196608, "value": 20.0 + self.n}, {"_id": 196609, "value": 7}]


@pytest.fixture
def fast():
    saved = (graph_mod.MIN_INTERVAL, graph_mod.CAPACITY)
    graph_mod.MIN_INTERVAL = 0.02
    yield
    graph_mod.MIN_INTERVAL, graph_mod.CAPACITY = saved


def wait(cond, timeout=5):
    t = time.time()
    while time.time() - t < timeout and not cond():
        time.sleep(0.01)
    assert cond(), "condition non atteinte"


def test_add_assigns_first_free_slot_and_rejects_invalid():
    with tempfile.TemporaryDirectory() as d:
        g = Graph(d)
        assert g.add(CFG.variable(196608)) == "A1" and g.add(CFG.variable(196609)) == "A2" and g.add(CFG.variable(65536)) == "D1"
        with pytest.raises(GraphError, match="déjà présente"):
            g.add(CFG.variable(65536))
        with pytest.raises(GraphError, match="io et analogiques"):
            g.add(CFG.variable(524288))
        g.remove("A1")
        assert g.add(CFG.variable(196608)) == "A1" and g.state(NAMER)["analog"][0]["y1"] is True
        with pytest.raises(GraphError):
            g.remove("Z9")
        g.set_axes("A2", False, True)
        assert [(c["y1"], c["y2"]) for c in g.state(NAMER)["analog"]] == [(True, False), (False, True)]
        for i in range(8):                                                        # 8 voies analogiques au plus
            g.analog[i] = {"id": 1000 + i, "y1": True, "y2": False}
        with pytest.raises(GraphError, match="analogiques"):
            g.add(SimpleNamespace(id=5, category="ana"))


def test_capture_samples_until_stopped_and_only_requests_needed_apis(fast):
    with tempfile.TemporaryDirectory() as d:
        g, f = Graph(d), Fake()
        g.add(CFG.variable(196608)), g.add(CFG.variable(65536))
        g.start(f, 0.05, NAMER)
        wait(lambda: len(g.t) >= 4)
        g.stop()
        assert not g.running and ("core", "io", "filter_state") in f.calls and ("core", "ana", "filter_state") in f.calls
        data = g.data()
        assert data["count"] >= 4 and len(data["analog"]["A1"]) == data["count"] and len(data["digital"]["D1"]) == data["count"]
        assert data["analog"]["A1"][:2] == [21.0, 22.0] and data["digital"]["D1"][:2] == [1, 0]
        assert g.data(since=2)["count"] == data["count"] and len(g.data(since=2)["t"]) == data["count"] - 2
        assert os.path.isfile(os.path.join(g.dir, "current_Graph.csv"))
        g.running = True                                                          # pas de modification de voies pendant une capture
        with pytest.raises(GraphError, match="arrêtez"):
            g.add(CFG.variable(196609))
        g.running = False


def test_only_analog_channels_do_not_request_io(fast):
    with tempfile.TemporaryDirectory() as d:
        g, f = Graph(d), Fake()
        g.add(CFG.variable(196608))
        g.start(f, 0.05, NAMER)
        wait(lambda: len(g.t) >= 2)
        g.stop()
        assert {c[1] for c in f.calls} == {"ana"}


def test_capacity_stops_the_capture(fast):
    graph_mod.CAPACITY = 5
    with tempfile.TemporaryDirectory() as d:
        g = Graph(d)
        g.add(CFG.variable(196608))
        g.start(Fake(), 0.02, NAMER)
        wait(lambda: not g.running)
        assert len(g.t) == 5 and g.full is True and g.state(NAMER)["full"] is True


def test_three_consecutive_failures_stop_the_capture(fast):
    with tempfile.TemporaryDirectory() as d:
        g = Graph(d)
        g.add(CFG.variable(196608))
        g.start(Fake(fail_from=2), 0.02, NAMER)
        wait(lambda: not g.running)
        assert len(g.t) == 1 and "injoignable" in g.error


def test_start_guards():
    with tempfile.TemporaryDirectory() as d:
        g = Graph(d)
        with pytest.raises(GraphError, match="aucune variable"):
            g.start(Fake(), 5, NAMER)
        g.add(CFG.variable(196608))
        with pytest.raises(GraphError, match="intervalle minimal"):
            g.start(Fake(), 0.5, NAMER)


def test_csv_round_trip_and_templates(fast):
    with tempfile.TemporaryDirectory() as d:
        g = Graph(d)
        g.add(CFG.variable(196608)), g.add(CFG.variable(65536)), g.set_axes("A1", True, True)
        g.start(Fake(), 0.02, NAMER)
        wait(lambda: len(g.t) >= 3)
        g.stop()
        assert g.save("ma capture", NAMER) == "ma capture.csv"
        text = open(os.path.join(d, "graphs", "ma capture.csv"), encoding="utf-8").read().splitlines()
        assert len(text) == 1 + 8 + 16 and text[1].startswith("°C;Vrai;Vrai;196608;temp;") and text[9].startswith(";;;65536;relais;")
        before = g.data()
        g.analog, g.digital = [None] * 8, [None] * 16
        g.load("ma capture")
        after = g.data()
        assert after["analog"]["A1"] == before["analog"]["A1"] and after["digital"]["D1"] == before["digital"]["D1"] and g.loaded == "ma capture.csv"
        assert all(abs(x - y) < 1e-3 for x, y in zip(after["t"], before["t"]))
        g.save("mon modèle", NAMER, template=True)
        assert open(os.path.join(d, "graphs", "Templates", "mon modèle.csv"), encoding="utf-8").read().splitlines()[1] == "°C;Vrai;Vrai;196608;temp"
        g.clear()
        g.load("mon modèle", template=True)
        st = g.state(NAMER)
        assert [c["id"] for c in st["analog"]] == [196608] and [c["id"] for c in st["digital"]] == [65536] and st["count"] == 0 and st["template"] == "mon modèle"
        files = g.files()
        assert [x["name"] for x in files["templates"]] == ["mon modèle"] and {x["name"] for x in files["graphs"]} == {"ma capture", "current_Graph"}
        g.rename("ma capture", "capture 2")
        g.delete(["capture 2"])
        with pytest.raises(GraphError, match="introuvable"):
            g.load("capture 2")
        for bad in ("../x", "a/b", ".x", ""):
            with pytest.raises(GraphError):
                g.save(bad, NAMER, template=True)


def test_missing_variable_is_flagged_in_state():
    with tempfile.TemporaryDirectory() as d:
        g = Graph(d)
        g.add(CFG.variable(196608))
        assert g.state(lambda i: None)["analog"][0]["missing"] is True


def test_graph_routes():
    saved = graph_mod.MIN_INTERVAL
    graph_mod.MIN_INTERVAL = 0.02
    try:
        with running() as (base, svc):
            lines = [json.dumps({"ipxVersion": "5.7.2"}), json.dumps({"apiPath": "core", "apiName": "io", "response": [
                {"_id": 65536, "name": "relais", "link0": 0, "link1": 0, "virtual": True, "on": False}]})]
            assert upload(base, data="\n".join(lines) + "\n")[0] == 200 and call("POST", base + "/api/load", {})[0] == 200
            assert call("POST", base + "/api/graph/add", {"id": 65536})[1] == {"slot": "D1"}
            assert call("POST", base + "/api/graph/add", {"id": 65536})[0] == 409 and call("POST", base + "/api/graph/add", {"id": 1})[0] == 404
            assert call("POST", base + "/api/graph/axes", {"slot": "D1", "y1": True})[0] == 400                    # voie non analogique
            st = call("GET", base + "/api/graph")[1]
            assert st["digital"][0]["name"] == "relais" and st["running"] is False and st["capacity"] == 5000
            assert call("POST", base + "/api/graph/start", {"interval": 0.001})[0] == 400
            assert call("POST", base + "/api/graph/start", {"interval": 0.05})[1]["running"] is True
            deadline = time.time() + 5
            while time.time() < deadline and call("GET", base + "/api/graph/data")[1]["count"] < 3:
                time.sleep(0.05)
            assert call("POST", base + "/api/graph/add", {"id": 65536})[0] == 409
            assert call("POST", base + "/api/graph/stop", {})[1]["running"] is False
            d = call("GET", base + "/api/graph/data?since=1")[1]
            assert d["count"] >= 3 and "D1" in d["digital"] and call("GET", base + "/api/graph/data?since=x")[0] == 400
            assert call("POST", base + "/api/graph/save", {"name": "essai"})[1] == {"saved": "essai.csv"}
            st, csv = call("GET", base + "/api/graph/csv", raw=True)
            assert st == 200 and csv.startswith("0.05;") and ";65536;relais;" in csv and csv.count("\n") == 25
            assert call("POST", base + "/api/graph/template/save", {"name": "modele"})[1] == {"saved": "modele.csv"}
            f = call("GET", base + "/api/graph/files")[1]
            assert {x["name"] for x in f["graphs"]} >= {"essai"} and [x["name"] for x in f["templates"]] == ["modele"]
            assert call("POST", base + "/api/graph/rename", {"name": "essai", "newName": "essai2"})[0] == 200
            assert call("POST", base + "/api/graph/delete", {"names": ["essai2"]})[0] == 200
            assert call("POST", base + "/api/graph/delete", {"names": ["modele"], "kind": "template"})[0] == 200
            assert call("POST", base + "/api/graph/clear", {})[0] == 200 and call("GET", base + "/api/graph")[1]["digital"] == []
    finally:
        graph_mod.MIN_INTERVAL = saved


# ---------------------------------------------------------------- import de fichiers produits par IpxBrowser
EXCEL_CSV = "\n".join(["15;Mon modèle;;;;45324,5;45324,5001",
                       "°C;Vrai;Faux;196608;temp;21,5;22,25"] + [";Faux;Faux;;;;"] * 7 +
                      [";;;65536;relais;1;0", ";;;65537;porte;Vrai;Faux"] + [";;;;;;"] * 12) + "\r\n"


def test_import_accepts_ipxbrowser_csv_ansi_commas_and_french_booleans():
    with tempfile.TemporaryDirectory() as d:
        g = Graph(d)
        assert g.import_text("depuis excel", EXCEL_CSV.encode("cp1252")) == "depuis excel.csv"
        g.load("depuis excel")
        data = g.data()
        assert data["analog"]["A1"] == [21.5, 22.25] and data["digital"]["D1"] == [1, 0] and data["digital"]["D2"] == [1, 0]
        st = g.state(NAMER)
        assert g.interval == 15 and st["template"] == "Mon modèle" and (st["analog"][0]["y1"], st["analog"][0]["y2"]) == (True, False) and st["count"] == 2
        assert abs(data["t"][0] - (45324.5 - 25569) * 86400) < 1                              # date Excel convertie
        text = open(os.path.join(g.dir, "depuis excel.csv"), encoding="utf-8").read()
        assert "°C" in text and "\r" not in text                                              # enregistré en UTF-8, fins de ligne normalisées
        g.import_text("modèle xl", EXCEL_CSV.encode("utf-8"), template=True)                  # UTF-8 accepté aussi ; modèle sans données
        g.load("modèle xl", template=True)
        assert g.state(NAMER)["count"] == 0 and [c["id"] for c in g.state(NAMER)["analog"]] == [196608]


def test_import_round_trips_our_own_export(fast):
    with tempfile.TemporaryDirectory() as d:
        g = Graph(d)
        g.add(CFG.variable(196608)), g.add(CFG.variable(65536))
        g.start(Fake(), 0.02, NAMER)
        wait(lambda: len(g.t) >= 3)
        g.stop()
        csv = g.to_csv(NAMER)
        before = g.data()
        g2 = Graph(tempfile.mkdtemp(dir=d))
        g2.import_text("copie", csv.encode("utf-8"))
        g2.load("copie")
        assert g2.data()["analog"]["A1"] == before["analog"]["A1"] and g2.data()["digital"]["D1"] == before["digital"]["D1"]


def test_import_rejects_invalid_duplicate_and_oversized_files():
    with tempfile.TemporaryDirectory() as d:
        g = Graph(d)
        for bad in (b"", b"abc", b"15;;;;;\n;Faux;Faux;;;\n", b";;;;;\n;;;x;nom;1\n", EXCEL_CSV.replace("21,5", "abc").encode()):
            with pytest.raises(GraphError) as e:
                g.import_text("mauvais", bad)
            assert e.value.status == 422
        assert not os.path.exists(os.path.join(g.dir, "mauvais.csv"))
        g.import_text("ok", EXCEL_CSV.encode("cp1252"))
        with pytest.raises(GraphError) as e:
            g.import_text("ok", EXCEL_CSV.encode("cp1252"))
        assert e.value.status == 409
        g.import_text("ok", EXCEL_CSV.encode("cp1252"), overwrite=True)
        for name in ("../x", "a/b", ""):
            with pytest.raises(GraphError) as e:
                g.import_text(name, EXCEL_CSV.encode())
            assert e.value.status == 400
        saved = graph_mod.CAPACITY
        graph_mod.CAPACITY = 1
        try:
            with pytest.raises(GraphError, match="relevés"):
                g.import_text("trop", EXCEL_CSV.encode())
        finally:
            graph_mod.CAPACITY = saved


def test_import_route():
    import urllib.request
    with running() as (base, svc):
        def post(query, body):
            req = urllib.request.Request(base + "/api/graph/import?" + query, data=body, method="POST")
            try:
                with urllib.request.urlopen(req) as r:
                    return r.status, json.loads(r.read())
            except urllib.error.HTTPError as e:
                return e.code, json.loads(e.read())
        assert post("name=xl", EXCEL_CSV.encode("cp1252")) == (200, {"saved": "xl.csv"})
        assert post("name=xl", EXCEL_CSV.encode("cp1252"))[0] == 409 and post("name=xl&overwrite=1", EXCEL_CSV.encode("cp1252"))[0] == 200
        assert post("name=modele&kind=template", EXCEL_CSV.encode("cp1252")) == (200, {"saved": "modele.csv"})
        assert post("name=mauvais", b"pas un graphique")[0] == 422 and post("name=..%2Fx", EXCEL_CSV.encode())[0] == 400
        f = call("GET", base + "/api/graph/files")[1]
        assert [x["name"] for x in f["graphs"]] == ["xl"] and [x["name"] for x in f["templates"]] == ["modele"]


def test_graph_creates_its_folders_only_when_writing():
    with tempfile.TemporaryDirectory() as d:
        g = Graph(d)
        assert not os.path.exists(os.path.join(d, "graphs")) and g.files() == {"graphs": [], "templates": []}      # rien à la construction
        g.import_text("premier", EXCEL_CSV.encode("cp1252"))
        assert os.path.isdir(os.path.join(d, "graphs")) and [x["name"] for x in g.files()["graphs"]] == ["premier"]
        g.import_text("modèle", EXCEL_CSV.encode("cp1252"), template=True)
        assert os.path.isdir(os.path.join(d, "graphs", "Templates"))
