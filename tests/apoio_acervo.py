# apoio_acervo.py
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""A importação de verdade sobre uma pasta de atalhos temporária, com os registros gravados em disco."""

import ctypes
import json
import os
from ctypes import wintypes

import pytest

from kyron import shared
from kyron.aplicativo import Aplicativo
from kyron.carga import carregar_jogos_do_disco
from kyron.modelos.avisos import FilaDeAvisos
from kyron.store.managers import async_manager
from kyron.store.managers.file_manager import FileManager
from tests.apoio_edicao import girar

_k32 = ctypes.WinDLL("kernel32", use_last_error=True)
_k32.CreateFileW.restype = wintypes.HANDLE
_k32.CreateFileW.argtypes = [
    wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE,
]  # fmt: skip
_k32.CloseHandle.argtypes = [wintypes.HANDLE]


class Preso:
    """Abre o arquivo sem compartilhar nada, como um antivírus."""

    def __init__(self, caminho):
        self.caminho = caminho

    def __enter__(self):
        self.alca = _k32.CreateFileW(str(self.caminho), 0x80000000, 0, None, 3, 0, None)
        assert self.alca not in (None, wintypes.HANDLE(-1).value), ctypes.get_last_error()

    def __exit__(self, *_args):
        _k32.CloseHandle(self.alca)


class Acervo:
    def __init__(self, store, pasta):
        self.store, self.pasta = store, pasta
        self.app = Aplicativo(FilaDeAvisos())
        self.perguntas = []
        self.app.confirmacaoPedida.connect(lambda *args: self.perguntas.append(args))
        store.add_manager(FileManager())

    def atalho(self, nome, appid, mtime=1000):
        caminho = self.pasta / f"{nome}.url"
        caminho.parent.mkdir(exist_ok=True)
        caminho.write_text(f"[InternetShortcut]\nURL=steam://rungameid/{appid}\n", encoding="utf-8")
        os.utime(caminho, (mtime, mtime))
        return caminho

    def esperar(self, ate, limite=400):
        for _vez in range(limite):
            if ate():
                return
            girar(0.02)
        raise AssertionError("não aconteceu a tempo")

    def gravar_tudo(self):
        async_manager.esperar_gravacoes()

    def importar(self):
        self.app.importar()
        self.esperar(lambda: not self.app.importando)
        self.gravar_tudo()

    def jogo(self, nome):
        [jogo] = [jogo for jogo in self.store if jogo.name == nome]
        return jogo

    def registro(self, game_id):
        return shared.games_dir / f"{game_id}.json"

    def no_disco(self, game_id):
        return json.loads(self.registro(game_id).read_text(encoding="utf-8"))

    def reabrir(self):
        """O app fecha e abre: a store sai da memória e volta do disco."""
        self.gravar_tudo()
        self.store.clear()
        carregar_jogos_do_disco(self.store)


@pytest.fixture
def acervo(store, tmp_path, schema, app_qt):  # noqa: ARG001
    pasta = tmp_path / "atalhos"
    pasta.mkdir()
    for chave, valor in (
        ("shortcuts-location", str(pasta)), ("shortcuts", True), ("shortcuts-recursive", True), ("remove-missing", True),
    ):  # fmt: skip
        schema[chave] = valor
    yield Acervo(store, pasta)
    shared.importer = None
