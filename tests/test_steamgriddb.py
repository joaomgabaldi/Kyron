# test_steamgriddb.py
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""Telling the user their API key is wrong.

The API answers 401 with a JSON ``errors`` list, but the 401 a user actually
hits — a bad or expired key — is often served by Cloudflare in front of it, as
an HTML page. Reading that as JSON raised ``JSONDecodeError``, which is in
``SgdbManager.retryable_on``: the wrong-key case was retried three times and
then reported as a generic failure, so the one dialog that would have told them
what to fix was the one they never saw.
"""

import contextlib
import json

import pytest
import requests

from kyron.utils import download
from kyron.utils import steamgriddb as sgdb
from kyron.utils.steamgriddb import SgdbAuthError, SgdbGameNotFound


class FakeResponse:
    def __init__(self, status_code, body, is_json=True):
        self.status_code = status_code
        self._body = body
        self._is_json = is_json

    def iter_content(self, chunk_size=1):  # read by download.get_capped
        return iter(())

    def json(self):
        if not self._is_json:
            raise requests.exceptions.JSONDecodeError("no json", "", 0)
        return self._body


@pytest.fixture(autouse=True)
def key(schema):
    schema.set_string("sgdb-key", "test-key")
    return schema


@pytest.fixture
def responses(monkeypatch):
    """Script the HTTP answers ``get_game_id`` will see."""
    queue: list = []

    def fake_get(*_args, **_kwargs):
        return queue.pop(0)

    monkeypatch.setattr(download, "_get", fake_get)
    return queue


@pytest.mark.parametrize("chave", ["\u201cabc\u201d", "abc\r\nX: y", "a b"])
def test_chave_que_nao_cabe_no_cabecalho_e_chave_invalida(schema, responses, make_game, caplog, chave):
    """Gravada por uma versão que não conferia: a pessoa precisa ouvir "chave", e não "conexão"; e ela não vai ao log."""
    schema.set_string("sgdb-key", chave)
    with pytest.raises(SgdbAuthError) as erro:
        sgdb.SgdbHelper().get_game_id(make_game())
    assert chave not in str(erro.value) + caplog.text


def test_html_401_becomes_an_auth_error(responses, make_game):
    """A Cloudflare page is not JSON, and must not be read as one."""
    responses.append(
        FakeResponse(401, "<html><body>Access denied</body></html>", is_json=False)
    )

    with pytest.raises(SgdbAuthError):
        sgdb.SgdbHelper().get_game_id(make_game(name="Halo"))


def test_json_401_without_an_errors_key_becomes_an_auth_error(responses, make_game):
    """A body of another shape used to raise KeyError instead."""
    responses.append(FakeResponse(401, {"message": "unauthorized"}))

    with pytest.raises(SgdbAuthError):
        sgdb.SgdbHelper().get_game_id(make_game(name="Halo"))


def test_a_well_formed_401_keeps_its_message(responses, make_game):
    """The good path still carries the API's own wording."""
    responses.append(FakeResponse(401, {"errors": ["Invalid API key"]}))

    with pytest.raises(SgdbAuthError, match="Invalid API key"):
        sgdb.SgdbHelper().get_game_id(make_game(name="Halo"))


def test_an_exact_title_match_wins_over_the_first_result(responses, make_game):
    """This is an autocomplete endpoint, so the first hit is fuzzy.

    Taking ``results[0]`` blindly attaches another game's art, and — with the
    logo hit cached — makes that permanent.
    """
    responses.append(
        FakeResponse(
            200,
            {
                "data": [
                    {"id": 111, "name": "Halo Infinite Multiplayer"},
                    {"id": 222, "name": "Halo"},
                ]
            },
        )
    )

    assert sgdb.SgdbHelper().get_game_id(make_game(name="Halo")) == 222


def test_the_exact_match_is_case_insensitive(responses, make_game):
    responses.append(
        FakeResponse(200, {"data": [{"id": 111, "name": "other"}, {"id": 222, "name": "HALO"}]})
    )

    assert sgdb.SgdbHelper().get_game_id(make_game(name="halo")) == 222


def test_without_an_exact_match_the_first_result_is_used(responses, make_game):
    """The documented fallback: a real residual risk, but better than nothing."""
    responses.append(
        FakeResponse(200, {"data": [{"id": 111, "name": "Halo: The Master Chief"}]})
    )

    assert sgdb.SgdbHelper().get_game_id(make_game(name="Halo")) == 111


def test_no_results_is_a_not_found(responses, make_game):
    responses.append(FakeResponse(200, {"data": []}))

    with pytest.raises(SgdbGameNotFound):
        sgdb.SgdbHelper().get_game_id(make_game(name="Nonexistent"))


def test_a_200_with_an_unexpected_shape_is_a_sgdb_error(responses, make_game):
    """Um 200 de shape inesperado (proxy devolvendo
    `{"success": false}`) estourava KeyError fora dos excepts dos pickers —
    a thread morria e o spinner ficava eterno. Shape errado agora é SgdbError."""
    responses.append(FakeResponse(200, {"success": False}))

    with pytest.raises(sgdb.SgdbBadRequest):
        sgdb.SgdbHelper().get_game_id(make_game(name="Celeste"))


def test_a_200_whose_items_lack_ids_is_a_sgdb_error(responses, make_game):
    responses.append(FakeResponse(200, {"data": [{"name": "Celeste"}]}))

    with pytest.raises(sgdb.SgdbBadRequest):
        sgdb.SgdbHelper().get_game_id(make_game(name="Celeste"))


def test_busca_automatica_animada_200_e_parada_25(make_game, schema, monkeypatch):
    """A tentativa animada aceita até 200 MB; a parada, que vem se ela falhar,
    continua em 25 MB."""
    limites = []

    def baixar(_url, timeout=10, max_bytes=download.MAX_IMAGE_BYTES, prazo_total=None):
        limites.append(max_bytes)
        raise requests.RequestException("x")

    schema.set_boolean("sgdb", True)
    schema.set_boolean("sgdb-animated", True)
    monkeypatch.setattr(sgdb.SgdbHelper, "get_game_id", lambda *_a: 1)
    monkeypatch.setattr(sgdb.SgdbHelper, "get_image_uri", lambda *_a, **_k: "https://x/a.png")
    monkeypatch.setattr(sgdb, "download_bytes", baixar)

    with pytest.raises(requests.RequestException):
        sgdb.SgdbHelper().conditionaly_update_cover(make_game())

    assert limites == [download.MAX_ANIMATED_IMAGE_BYTES, download.MAX_IMAGE_BYTES]


def test_no_maximo_duas_capas_animadas_baixando_ao_mesmo_tempo(
    make_game, schema, monkeypatch
):
    """A importação busca a capa de cada jogo numa thread própria, todas de uma
    vez: sem teto, dez APNGs de 66 MB seguravam mais de 1 GB ao mesmo tempo."""
    import threading
    import time

    trava = threading.Lock()
    liberar = threading.Event()
    estado = {"agora": 0, "pico": 0}

    def baixar(_url, timeout=10, max_bytes=download.MAX_IMAGE_BYTES, prazo_total=None):
        if max_bytes == download.MAX_ANIMATED_IMAGE_BYTES:
            with trava:
                estado["agora"] += 1
                estado["pico"] = max(estado["pico"], estado["agora"])
            liberar.wait(5)
            with trava:
                estado["agora"] -= 1
        raise requests.RequestException("x")

    schema.set_boolean("sgdb", True)
    schema.set_boolean("sgdb-animated", True)
    monkeypatch.setattr(sgdb.SgdbHelper, "get_game_id", lambda *_a: 1)
    monkeypatch.setattr(sgdb.SgdbHelper, "get_image_uri", lambda *_a, **_k: "https://x/a.png")
    monkeypatch.setattr(sgdb, "download_bytes", baixar)

    def buscar(game_id):
        with contextlib.suppress(requests.RequestException):
            sgdb.SgdbHelper().conditionaly_update_cover(make_game(game_id=game_id))

    threads = [threading.Thread(target=buscar, args=(f"g{i}",)) for i in range(3)]
    for thread in threads:
        thread.start()
    time.sleep(0.3)  # tempo para a terceira entrar, se nada a segurar
    pico = estado["pico"]
    liberar.set()
    for thread in threads:
        thread.join(5)

    assert pico == 2


def test_capa_baixada_vira_tiff_e_nao_deixa_temporario(make_game, schema, monkeypatch, tmp_path):
    import io  # noqa: PLC0415

    from PIL import Image  # noqa: PLC0415

    from kyron import shared  # noqa: PLC0415

    temporarios = tmp_path / "temporarios"
    temporarios.mkdir()
    monkeypatch.setattr("tempfile.tempdir", str(temporarios))
    png = io.BytesIO()
    Image.new("RGB", (60, 90), "blue").save(png, "PNG")
    schema.set_boolean("sgdb", True)
    monkeypatch.setattr(sgdb.SgdbHelper, "get_game_id", lambda *_a: 1)
    monkeypatch.setattr(sgdb.SgdbHelper, "get_image_uri", lambda *_a, **_k: "https://x/a.png")
    monkeypatch.setattr(sgdb, "download_bytes", lambda *_a, **_k: png.getvalue())

    sgdb.SgdbHelper().conditionaly_update_cover(make_game(game_id="g1"))

    assert (shared.covers_dir / "g1.tiff").is_file()
    assert list(temporarios.iterdir()) == []


def _png(cor="red"):
    import io  # noqa: PLC0415

    from PIL import Image  # noqa: PLC0415

    corpo = io.BytesIO()
    Image.new("RGB", (60, 90), cor).save(corpo, "PNG")
    return corpo.getvalue()


@pytest.fixture
def capa_remota(schema, monkeypatch):
    """O SteamGridDB ligado, que acha sempre a mesma capa."""
    schema.set_boolean("sgdb", True)
    monkeypatch.setattr(sgdb.SgdbHelper, "get_game_id", lambda *_a: 1)
    monkeypatch.setattr(sgdb.SgdbHelper, "get_image_uri", lambda *_a, **_k: "https://x/y.png")
    monkeypatch.setattr(sgdb, "download_bytes", lambda *_a, **_k: _png())


def _gerente():
    from kyron.store.managers.sgdb_manager import SgdbManager  # noqa: PLC0415

    gerente = SgdbManager()
    gerente.retry_delay = 0
    return gerente


@pytest.mark.parametrize("priorizar", [False, True])
def test_capa_escolhida_pela_pessoa_nunca_e_trocada(make_game, schema, app_dirs, capa_remota, priorizar):
    schema.set_boolean("sgdb-prefer", priorizar)
    jogo = make_game(capa_manual=True)
    capa = app_dirs.covers / f"{jogo.game_id}.tiff"
    capa.write_bytes(b"escolhida")
    assert sgdb.SgdbHelper().conditionaly_update_cover(jogo) is False
    assert capa.read_bytes() == b"escolhida"


def test_priorizar_troca_a_capa_sem_a_marca(make_game, schema, app_dirs, capa_remota):
    schema.set_boolean("sgdb-prefer", True)
    jogo = make_game()
    capa = app_dirs.covers / f"{jogo.game_id}.tiff"
    capa.write_bytes(b"automatica")
    assert sgdb.SgdbHelper().conditionaly_update_cover(jogo) is True
    assert capa.read_bytes() != b"automatica"


def test_capa_escolhida_durante_o_download_fica(make_game, schema, app_dirs, capa_remota, monkeypatch):
    schema.set_boolean("sgdb-prefer", True)
    jogo = make_game()
    capa = app_dirs.covers / f"{jogo.game_id}.tiff"

    def baixar(*_a, **_k):
        jogo.capa_manual = True
        capa.write_bytes(b"escolhida")
        return _png()

    monkeypatch.setattr(sgdb, "download_bytes", baixar)
    assert sgdb.SgdbHelper().conditionaly_update_cover(jogo) is False
    assert capa.read_bytes() == b"escolhida"


def test_capa_escolhida_que_nao_coube_no_disco_tambem_fica(make_game, schema, capa_remota, tmp_path):
    schema.set_boolean("sgdb-prefer", True)
    jogo = make_game()
    jogo.capa_da_sessao = tmp_path / "provisoria.tiff"
    assert sgdb.pode_trocar_a_capa(jogo) is False


def test_queda_de_rede_ao_baixar_a_capa_e_repetida_e_informada(monkeypatch, make_game, capa_remota):
    pedidos = []

    def cai(*_a, **_k):
        pedidos.append(1)
        raise requests.ConnectionError("caiu")

    monkeypatch.setattr(sgdb, "download_bytes", cai)
    gerente, respostas = _gerente(), {}
    gerente.run(make_game(), {"sgdb_respostas": respostas})
    assert len(pedidos) == 3
    assert [type(erro) for erro in gerente.collect_errors()] == [requests.ConnectionError]
    assert respostas == {}


def test_jogo_sem_capa_no_site_e_resposta_e_nao_falha(monkeypatch, make_game, capa_remota):
    def nao_ha(*_a, **_k):
        raise sgdb.SgdbNoImageFound

    monkeypatch.setattr(sgdb.SgdbHelper, "get_image_uri", nao_ha)
    gerente, respostas, jogo = _gerente(), {}, make_game()
    gerente.run(jogo, {"sgdb_respostas": respostas})
    assert gerente.collect_errors() == []
    assert respostas == {jogo.game_id: False}


def test_pagina_de_erro_no_lugar_da_capa_mantem_a_atual(monkeypatch, make_game, schema, app_dirs, capa_remota):
    schema.set_boolean("sgdb-prefer", True)
    jogo = make_game()
    capa = app_dirs.covers / f"{jogo.game_id}.tiff"
    capa.write_bytes(b"atual")
    monkeypatch.setattr(sgdb, "download_bytes", lambda *_a, **_k: b"<html>portal</html>")
    gerente = _gerente()
    gerente.run(jogo, {})
    assert capa.read_bytes() == b"atual"
    assert [type(erro) for erro in gerente.collect_errors()] == [sgdb.SgdbBadRequest]


@pytest.mark.parametrize("status", [204, 302])
def test_resposta_inesperada_nao_e_lista_vazia(responses, status):
    responses.append(FakeResponse(status, None))
    responses[0].raise_for_status = lambda: None
    with pytest.raises(sgdb.SgdbBadRequest):
        sgdb.SgdbHelper().get_logos("1")


def test_429_pausa_os_pedidos_dos_outros_jogos(responses, make_game, monkeypatch):
    from kyron.utils import pausa_geral  # noqa: PLC0415

    monkeypatch.setattr(sgdb, "_pausa", pausa_geral.PausaGeral())
    recusa = requests.Response()
    recusa.status_code, recusa.headers["Retry-After"] = 429, "900"
    recusa.raw = type("Corpo", (), {"stream": lambda *_a, **_k: iter(()), "read": lambda *_a: b"", "close": lambda *_a: None})()
    responses.append(recusa)
    with pytest.raises(requests.HTTPError):
        sgdb.SgdbHelper().get_game_id(make_game(name="Halo"))
    # A fila de respostas está vazia: um segundo pedido levantaria IndexError.
    with pytest.raises(pausa_geral.LimiteAtingido):
        sgdb.SgdbHelper().get_game_id(make_game(name="Celeste"))
