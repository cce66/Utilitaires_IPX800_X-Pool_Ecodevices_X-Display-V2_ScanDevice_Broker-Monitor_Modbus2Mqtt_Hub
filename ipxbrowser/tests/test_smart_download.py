"""Téléchargement intelligent : fichier courant toujours mis à jour, copie datée seulement si la configuration a changé."""
import json
import os

from tests.test_server import STATE, call, running


def dl(base, **body):
    st, r = call("POST", base + "/api/download", body)
    assert st == 200, r
    return r


def jsons(svc):
    return sorted(n for n in os.listdir(svc.configs_dir) if n.endswith(".json"))


def reset():
    STATE.update(on=False, drop=set(), rename={})


def test_first_download_creates_the_current_file_and_a_dated_copy():
    reset()
    with running() as (base, svc):
        r = dl(base)
        assert r["file"] == "current_xxx_v5.7.2.json" and r["changed"] is True and r["reference"] is None and r["saved"].startswith("xxx_v5.7.2 ")
        assert "Première copie" in r["message"] and jsons(svc) == sorted([r["file"], r["saved"]])
        files = {c["name"]: c for c in call("GET", base + "/api/configs")[1]["configs"]}
        assert files[r["file"]]["current"] is True and files[r["file"]]["anonymized"] is True and files[r["file"]]["loaded"] is True
        assert files[r["saved"]]["current"] is False and files[r["saved"]]["anonymized"] is True
        assert call("GET", base + "/api/health")[1]["file"] == r["file"]
        assert not [n for n in os.listdir(svc.s.data_dir) if n.startswith("dl-")]            # dossier temporaire supprimé


def test_identical_configuration_creates_no_new_dated_copy_even_if_values_change():
    reset()
    with running() as (base, svc):
        first = dl(base)
        STATE["on"] = True                                                                   # valeur modifiée seulement
        second = dl(base)
        assert second["changed"] is False and second["saved"] is None and second["reference"] == first["saved"] and "identique" in second["message"]
        assert jsons(svc) == sorted([first["file"], first["saved"]])
        reset()


def test_configuration_change_keeps_a_new_dated_copy_and_the_reference_moves():
    reset()
    with running() as (base, svc):
        first = dl(base)
        STATE["rename"] = {65536: "Renommée"}
        second = dl(base)
        assert second["changed"] is True and second["reference"] == first["saved"] and second["saved"] != first["saved"]
        assert second["summary"]["changed"] == 1 and "1 élément" in second["message"]
        assert len(jsons(svc)) == 3 and second["saved"] in jsons(svc)
        third = dl(base)                                                                     # rien n'a changé depuis la copie précédente
        assert third["changed"] is False and third["reference"] == second["saved"] and len(jsons(svc)) == 3
        text = open(os.path.join(svc.configs_dir, "current_xxx_v5.7.2.json"), encoding="utf-8").read()
        assert "Renommée" in text                                                            # le fichier courant est le plus récent
        reset()


def test_raw_and_anonymized_downloads_have_separate_references():
    reset()
    with running(allow_raw=True) as (base, svc):
        a = dl(base)
        raw = dl(base, anonymize=False)
        assert raw["file"] == "current_Ipx_v5.7.2.json" and raw["reference"] is None and raw["changed"] is True
        again = dl(base)
        assert again["changed"] is False and again["reference"] == a["saved"]
        assert sorted(jsons(svc)) == sorted(["current_xxx_v5.7.2.json", "current_Ipx_v5.7.2.json", a["saved"], raw["saved"]])


def test_unreadable_reference_does_not_break_the_download():
    reset()
    with running() as (base, svc):
        first = dl(base)
        open(os.path.join(svc.configs_dir, first["saved"]), "w", encoding="utf-8").write("{pas du json\n")
        r = dl(base)
        assert r["changed"] is True and r["saved"] is not None and r["reference"] == first["saved"]


def test_name_helpers_handle_the_current_prefix():
    reset()
    with running(allow_raw=True) as (base, svc):
        raw = dl(base, anonymize=False)
        assert call("POST", base + "/api/configs/copy", {"file": raw["file"]})[1] == {"saved": "copy_v5.7.2.json"}
        assert call("POST", base + "/api/configs/anonymize", {"file": raw["file"]})[1]["file"] == "xxx_v5.7.2.json"
