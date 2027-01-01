# test_capa_escolhida.py
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""A marca da capa escolhida pela pessoa: quem a põe, quem a tira e o que ela atravessa."""

import json

import pytest
from PIL import Image

from kyron import edicao, shared
from kyron.jogo import Jogo
from kyron.store.managers import async_manager
from kyron.utils import steamgriddb
from tests.apoio_edicao import aplicar, girar, jogo, stub_sgdb


@pytest.fixture
def sgdb(app_qt, store):
    return stub_sgdb(store)


def _capa(tmp_path, cor="blue"):
    caminho = tmp_path / f"{cor}.tiff"
    Image.new("RGB", (60, 90), cor).save(caminho)
    return caminho


def _aplicar(game, **mudancas):
    form = edicao.Formulario.do_jogo(game)
    for campo, valor in mudancas.items():
        setattr(form, campo, valor)
    aplicar(form, game, form.appid)
    async_manager.esperar_gravacoes()  # as imagens vão pela fila das gravações, e o fim do Aplicar volta à principal
    girar()


def test_escolher_marca_e_remover_desmarca(store, sgdb, tmp_path):
    game = jogo(store, 1)
    assert game.capa_manual is False
    _aplicar(game, capa=_capa(tmp_path), capa_mudou=True)
    assert game.capa_manual is True
    assert steamgriddb.pode_trocar_a_capa(game) is False
    _aplicar(game, nome="Outro nome")
    assert game.capa_manual is True, "editar outra coisa não mexe na marca"
    _aplicar(game, capa=None, capa_mudou=True)
    assert game.capa_manual is False
    assert sgdb.pedidos[-1] == game.game_id, "volta à automática"


def test_capa_do_steamgriddb_nao_marca(store, sgdb):
    game = jogo(store, 2)
    _aplicar(game)
    assert sgdb.pedidos == [game.game_id] and game.capa_manual is False


@pytest.mark.parametrize("nova", [True, False])
def test_capa_que_nao_gravou_mantem_a_marca_de_antes(store, sgdb, tmp_path, monkeypatch, nova):
    game = jogo(store, 3, capa_manual=not nova)
    (shared.covers_dir / f"{game.game_id}.tiff").write_bytes(b"de antes")

    def recusa(*_args, **_kwargs):
        raise PermissionError(5, "preso")

    monkeypatch.setattr(edicao, "save_cover", recusa)
    _aplicar(game, capa=_capa(tmp_path) if nova else None, capa_mudou=True)
    assert game.capa_manual is (not nova)
    shared.schema.set_boolean("sgdb-prefer", True)
    assert steamgriddb.pode_trocar_a_capa(game) is False


def test_a_marca_vai_ao_disco_e_volta(store, sgdb, tmp_path):
    from kyron.store.managers.file_manager import FileManager  # noqa: PLC0415

    game = jogo(store, 4)
    gerente = FileManager()
    game.salvar.connect(lambda: gerente.process_game(game, {}, lambda _m: None))
    _aplicar(game, capa=_capa(tmp_path), capa_mudou=True)
    async_manager.esperar_gravacoes()
    gravado = json.loads((shared.games_dir / f"{game.game_id}.json").read_text(encoding="utf-8"))
    assert gravado["capa_manual"] is True
    assert Jogo(gravado).capa_manual is True
    del gravado["capa_manual"]
    assert Jogo(gravado).capa_manual is False, "registro de antes do campo"
