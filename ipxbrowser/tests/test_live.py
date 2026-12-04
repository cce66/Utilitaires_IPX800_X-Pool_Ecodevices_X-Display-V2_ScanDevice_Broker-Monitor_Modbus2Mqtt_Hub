"""Tests de l'actualisation des valeurs et des états (sans IPX : fonction de récupération simulée)."""
import json
import pytest

from ipxbrowser_core import live
from tests.test_chain import virtual
from tests.test_core import io, make


def ana(i, name, value, unit="°C"):
    return {"_id": i, "name": name, "link0": 0, "link1": 0, "unit": unit, "nbdecimal": 1, "virtual": True, "value": value}


def base():
    return make(("core", "io", [io(65536, "a", virtual=True), io(65537, "b", virtual=True)]),
                ("core/ana/ana8", "ana8", [ana(196608, "t", 20.0)]),
                ("core/str", "str32", [{"_id": 524288, "name": "s", "link0": 0, "link1": 0, "value": "x"}]))


def fetcher(io_on=(), ana_v=20.0, strs="x", extra_io=(), drop_io=()):
    def fetch(path, name, opt):
        if name == "io":
            return [{"_id": i, "on": i in io_on} for i in (65536, 65537, *extra_io) if i not in drop_io]
        if name == "ana":
            return [{"_id": 196608, "value": ana_v}]
        if name == "str":
            return [{"_id": 524288, "value": strs}]
        raise RuntimeError("API inattendue %s" % name)
    return fetch


def test_values_are_updated_in_place_and_counted():
    cfg = base()
    r = live.refresh(cfg, fetcher(io_on=(65537,), ana_v=21.5))
    assert cfg.variable(65537).value is True and cfg.variable(65536).value is False and cfg.variable(196608).value == 21.5
    assert r["changed"] == 2 and r["byCategory"] == {"io": 1, "ana": 1, "str": 0} and r["configChanged"] is False
    assert live.refresh(cfg, fetcher(io_on=(65537,), ana_v=21.5))["changed"] == 0          # rien de nouveau


def test_added_or_removed_variables_mean_configuration_changed():
    cfg = base()
    assert live.refresh(cfg, fetcher(extra_io=(65600,)))["added"] == [65600]
    assert live.refresh(base(), fetcher(drop_io=(65537,)))["removed"] == [65537]
    assert live.refresh(base(), fetcher(drop_io=(65537,)))["configChanged"] is True


def test_changed_parameter_string_means_configuration_changed():
    r = live.refresh(base(), fetcher(strs="y"))
    assert r["paramsChanged"] == 1 and r["configChanged"] is True


def test_failure_of_a_variable_request_is_reported():
    def boom(path, name, opt):
        raise OSError("délai dépassé")
    with pytest.raises(RuntimeError, match="core/io"):
        live.refresh(base(), boom)


def test_statuses_are_refreshed_and_resource_cache_is_invalidated():
    mail = {"_id": 1179648, "name": "M", "mailStatus": 0}
    cfg = make(("object", "mail", [mail]))
    ref = next(r for r in cfg.status_refs if r[1] == "mail")
    assert ref[2] == "1179648"
    before = cfg.resource("1179648_1_0").status

    def fetch(path, name, opt):
        if name == "mail":
            return [{"_id": 1179648, "name": "M", "mailStatus": 2}]
        return []
    pname = ref[4]
    r = live.refresh(cfg, fetch)
    assert r["statusChanged"] == 1 and r["statusChecked"] == 1 and not r["errors"]
    assert cfg.resource("1179648_1_0").status[pname] != before[pname]


def test_status_api_error_does_not_stop_the_refresh():
    cfg = make(("object", "mail", [{"_id": 1179648, "name": "M", "mailStatus": 0}]))

    def fetch(path, name, opt):
        raise RuntimeError("HTTP 500")
    r = live.refresh(cfg, fetch)
    assert r["errors"] and "mail" in r["errors"][0] and r["changed"] == 0
