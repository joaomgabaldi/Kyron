# test_steam_appdetails.py
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""O formato da resposta do appdetails da Steam."""

import contextlib
import io

import pytest

from kyron.utils import steam


def resposta(payload):
    class Falsa:
        def raise_for_status(self):
            pass

        def json(self):
            return payload

    return contextlib.contextmanager(lambda *_a, **_k: (yield Falsa()))


def dados(appid):
    return {
        "success": True,
        "data": {"type": "game", "name": "Rise of the Tomb Raider", "steam_appid": appid},
    }


def helper():
    return steam.SteamAPIHelper(contextlib.nullcontext())


def test_chave_diferente_do_appid(monkeypatch):
    """Setembro de 2026: a Steam passou a devolver a entrada sob outra chave
    (391220 veio como "541750"), com o appID certo dentro de ``data``."""
    monkeypatch.setattr(steam, "get_capped", resposta({"541750": dados(391220)}))

    assert helper().get_api_data("391220", skip_genre=True)["name"] == "Rise of the Tomb Raider"


def test_varias_entradas_sem_a_chave_nao_adivinha(monkeypatch):
    monkeypatch.setattr(
        steam, "get_capped", resposta({"1": dados(1), "2": dados(2)})
    )

    with pytest.raises(steam.SteamGameNotFoundError):
        helper().get_api_data("391220", skip_genre=True)


def test_campos_de_tipo_errado_nao_derrubam_o_jogo():
    valores = steam.SteamAPIHelper.parse_app_data(
        {
            "name": 7, "short_description": ["x"], "developers": "Valve", "publishers": [None, "Valve ", 3],
            "release_date": {"date": 5}, "categories": [{"id": []}, {"id": 28}],
        }
    )  # fmt: skip
    assert valores == {"publisher": "Valve", "controller_support": "full", "gamepad_recommended": False}


@pytest.mark.parametrize("payload", [None, [], "x"])
def test_resposta_que_nao_e_da_steam_nao_e_jogo_inexistente(monkeypatch, payload):
    monkeypatch.setattr(steam, "get_capped", resposta(payload))
    for pedir in (lambda: helper().get_api_data("1"), lambda: helper().search_store("Hades")):
        with pytest.raises(steam.SteamError) as erro:
            pedir()
        assert not isinstance(erro.value, steam.SteamGameNotFoundError)


def test_429_da_steam_pausa_todos_os_pedidos(monkeypatch):
    import requests  # noqa: PLC0415

    from kyron.utils import pausa_geral  # noqa: PLC0415

    monkeypatch.setattr(steam, "_pausa", pausa_geral.PausaGeral())
    pedidos = []

    def recusar(url, **_kwargs):
        pedidos.append(url)
        recusa = requests.Response()
        recusa.status_code, recusa.headers["Retry-After"], recusa.raw = 429, "900", io.BytesIO()
        return recusa

    monkeypatch.setattr(steam, "get_capped", recusar)
    with pytest.raises(requests.HTTPError):
        helper().get_api_data("1")
    with pytest.raises(pausa_geral.LimiteAtingido):
        helper().search_store("Hades")
    # Os que nunca levantam continuam assim.
    assert helper().get_review_summary("1") is None
    assert helper().get_store_tags_bulk(["1"]) == {}
    assert len(pedidos) == 1


def test_gerente_marca_o_jogo_que_ficou_sem_resposta(monkeypatch, make_game):
    from kyron.store.managers.steam_api_manager import SteamAPIManager  # noqa: PLC0415

    gerente = SteamAPIManager.__new__(SteamAPIManager)
    gerente.steam_api_helper = helper()
    monkeypatch.setattr(steam, "get_capped", resposta(None))
    for appid in (None, "1"):
        dados_do_lote = {}
        gerente.main(make_game(steam_appid=appid), dados_do_lote)
        assert dados_do_lote["sem_resposta"] is True
