# test_idioma_metadados.py
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""Metadados e data de lançamento no idioma do app."""

import contextlib

import pytest

from kyron import idioma
from kyron.emuladores import idiomas
from kyron.store.managers.steam_api_manager import _keep_user_edits
from kyron.utils import steam
from kyron.utils.steam import exibir_data_de_lancamento, format_release_date, parse_release_date
from tests.test_metadata_refresh import complete_game
from kyron.metadata_refresh import MetadataRefresh


@pytest.fixture(params=["pt-BR", "en"])
def lingua(request, monkeypatch):
    monkeypatch.setattr(idioma, "_atual", request.param)
    return request.param


@pytest.fixture
def em_ingles(monkeypatch):
    monkeypatch.setattr(idioma, "_atual", "en")
    monkeypatch.setitem(__builtins__ if isinstance(__builtins__, dict) else vars(__builtins__), "_", lambda m: {
        "Em breve": "Coming soon", "A ser anunciado": "To be announced"}.get(m, m))


@pytest.fixture
def em_portugues(monkeypatch):
    monkeypatch.setattr(idioma, "_atual", "pt-BR")


def test_le_o_ingles_da_steam():
    assert parse_release_date("29 Nov, 2026") == (2026, 11, 29)
    assert parse_release_date("Nov 29, 2026") == (2026, 11, 29)
    assert parse_release_date("Nov 2026") == (2026, 11, None)
    assert parse_release_date("November 2026") == (2026, 11, None)
    assert parse_release_date("Q4 2026") == (2026, None, None)
    assert format_release_date("Coming soon") == "Em breve"
    assert format_release_date("To be announced") == "A ser anunciado"
    assert format_release_date("Sep 2, 2026") == "2/set./2026"


def test_numerico_a_mao_segue_o_idioma(monkeypatch):
    monkeypatch.setattr(idioma, "_atual", "en")
    assert format_release_date("11/29/2026") == "29/nov./2026"
    monkeypatch.setattr(idioma, "_atual", "pt-BR")
    assert format_release_date("02/09/2020") == "2/set./2020"


def test_exibir_em_ingles(em_ingles):
    assert exibir_data_de_lancamento("29/nov./2026") == "Nov 29, 2026"
    assert exibir_data_de_lancamento("nov./2026") == "Nov 2026"
    assert exibir_data_de_lancamento("2026") == "2026"
    assert exibir_data_de_lancamento("Em breve") == "Coming soon"
    assert exibir_data_de_lancamento("A ser anunciado") == "To be announced"
    assert exibir_data_de_lancamento(None) is None
    # o que se mostra em inglês volta para o formato gravado
    assert format_release_date(exibir_data_de_lancamento("2/set./2026")) == "2/set./2026"


def test_exibir_em_portugues(em_portugues):
    assert exibir_data_de_lancamento("29/nov./2026") == "29/nov./2026"
    assert exibir_data_de_lancamento("Em breve") == "Em breve"


def test_data_gravada_em_portugues_editada_em_ingles(em_ingles):
    """O risco 4: gravada em português, aberta e editada à mão em inglês (11/29/2026)."""
    assert format_release_date("11/29/2026") == "29/nov./2026"


def test_needs_steam_segue_o_idioma(lingua):
    assert MetadataRefresh.needs_steam(complete_game(steam_idioma="")) is (lingua == "en")
    assert MetadataRefresh.needs_steam(complete_game(steam_idioma=lingua)) is False


def test_genero_e_trocado_com_o_idioma(monkeypatch):
    monkeypatch.setattr(idioma, "_atual", "en")
    jogo = complete_game(steam_idioma="")
    novo = {"genre": "Action", "description": "x", "steam_idioma": "en"}
    assert _keep_user_edits(jogo, novo, {"only_missing": True}) == novo
    jogo.steam_idioma = "en"
    assert "genre" not in _keep_user_edits(jogo, novo, {"only_missing": True})


@pytest.mark.parametrize("idioma_do_app, esperado", [("pt-BR", "brazilian"), ("en", "english")])
def test_appdetails_pede_no_idioma(monkeypatch, idioma_do_app, esperado):
    monkeypatch.setattr(idioma, "_atual", idioma_do_app)
    pedidos = []

    class Resp:
        def raise_for_status(self):
            pass

        def json(self):
            return {"1": {"success": True, "data": {"type": "game", "name": "X"}}}

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    monkeypatch.setattr(steam, "get_capped", lambda url, **kw: pedidos.append(url) or Resp())
    valores = steam.SteamAPIHelper(contextlib.nullcontext()).get_api_data("1", skip_genre=True, tag_ids=[])
    assert f"l={esperado}" in pedidos[0]
    assert valores["steam_idioma"] == idioma_do_app


def test_supported_languages_nos_dois_idiomas():
    pt = "Inglês<strong>*</strong>, Alemão, Francês, Português (Brasil), Espanhol (América Latina), Chinês simplificado"
    en = "English<strong>*</strong>, German, French, Portuguese - Brazil, Spanish - Latin America, Simplified Chinese"
    assert idiomas.do_appdetails(pt) == idiomas.do_appdetails(en) == [
        "english", "german", "french", "brazilian", "latam", "schinese"]
    assert idiomas.do_appdetails("Portuguese - Portugal, Spanish - Spain") == ["portuguese", "spanish"]


def test_steam_idioma_grava_e_registro_antigo_le_vazio():
    from kyron.carga import sanitize_game_fields  # noqa: PLC0415
    from kyron.jogo import PERSISTED_ATTRS, Jogo  # noqa: PLC0415

    assert "steam_idioma" in PERSISTED_ATTRS
    assert sanitize_game_fields({"steam_idioma": "en"}, "x") == {"steam_idioma": "en"}
    assert sanitize_game_fields({"steam_idioma": 5}, "x") == {}
    base = {"game_id": "imported_1", "source": "imported", "name": "A", "executable": "a.exe"}
    assert Jogo(base).steam_idioma == ""
    assert Jogo({**base, "steam_idioma": "en"}).steam_idioma == "en"
