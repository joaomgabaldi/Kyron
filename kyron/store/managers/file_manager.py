# file_manager.py
#
# Copyright 2023 Geoffrey Coulaud
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program.  If not, see <http://www.gnu.org/licenses/>.
#
# SPDX-License-Identifier: GPL-3.0-or-later

import json
import logging
from threading import Lock
from typing import Any, Callable, Iterable

from PySide6.QtCore import QTimer

from kyron import shared

# Reexportado: os testes e o gravador abaixo usam um só nome; a tupla mora junto de `Jogo` porque também é a lista do que `Jogo.update_values` aceita.
from kyron.jogo import PERSISTED_ATTRS, Jogo
from kyron.store.managers import async_manager
from kyron.store.managers.async_manager import AsyncManager
from kyron.store.managers.hltb_manager import HLTBManager
from kyron.store.managers.steam_api_manager import SteamAPIManager
from kyron.utils.gravar_atomico import gravar_atomico
from kyron.utils.thread_principal import na_thread_principal

# Disco cheio no meio de uma importação: as falhas que chegam juntas viram um aviso só.
_ESPERA_DO_AVISO_MS = 1000
# O recado para a próxima abertura; no registro do Windows, que grava mesmo com o disco cheio.
CHAVE_DO_RECADO = "alteracoes-nao-salvas"


class FileManager(AsyncManager):
    """Grava o registro de cada jogo, na fila de gravação, venha o pedido do pipeline ou de um ``save()``.

    O conteúdo é o do instante do pedido, e cada jogo ocupa um lugar só na fila: o pedido mais novo toma o do que ainda espera.
    O que não coube no disco é avisado uma vez e tentado de novo depois da próxima gravação que der certo e no fechamento; o que nem
    aí coube é dito na próxima abertura.
    """

    # Grava por último: antes das consultas online o jogo seria salvo sem os metadados que estão para chegar.
    run_after = (SteamAPIManager, HLTBManager)
    signals = {"salvar"}
    executor = "gravacao"

    def __init__(self) -> None:
        super().__init__()
        self._trava = Lock()
        # id -> conteúdo à espera da vez.
        self._na_fila: dict[str, str] = {}
        # id -> conteúdo que não foi gravado; só a fila de gravação mexe.
        self._falhas: dict[str, str] = {}
        # Os jogos cuja falha a pessoa já viu; só a thread principal mexe.
        self._avisados: set[str] = set()
        self._aviso_marcado = False

    def main(self, game: Jogo, additional_data: dict) -> None:
        if additional_data.get("skip_save"):  # Skip saving when loading games from disk
            return

        game_id = game.game_id
        # Lido dentro da trava: de duas threads que salvam o mesmo jogo, a última a entrar leva os valores mais novos.
        with self._trava:
            esperava = game_id in self._na_fila
            self._na_fila[game_id] = json.dumps(
                {attr: getattr(game, attr) for attr in PERSISTED_ATTRS}, indent=4, sort_keys=True
            )
        if not esperava:
            async_manager.rodar_na_gravacao(self._gravar, game_id)

    def process_game(self, game: Jogo, additional_data: dict, callback: Callable[[Any], Any]) -> None:
        self.run(game, additional_data)
        async_manager.rodar_na_gravacao(na_thread_principal, callback, self)

    def ao_encerrar(self) -> None:
        async_manager.rodar_na_gravacao(self._ultima_tentativa)

    def _ultima_tentativa(self) -> None:
        self._repetir_falhas()
        if texto := self._texto(self._falhas):
            shared.state_schema.set_string(CHAVE_DO_RECADO, texto)

    def _gravar(self, game_id: str) -> None:
        with self._trava:
            conteudo = self._na_fila.pop(game_id)
            ultima = not self._na_fila
        # Com a fila ainda cheia não: um arquivo preso custa quase meio segundo, a cada jogo de uma importação.
        if self._escrever(game_id, conteudo) and ultima:
            self._repetir_falhas()

    def _repetir_falhas(self) -> None:
        for game_id, conteudo in list(self._falhas.items()):
            if shared.store is not None and shared.store.get(game_id) is None:
                del self._falhas[game_id]  # excluído: gravar o traria de volta
            else:
                self._escrever(game_id, conteudo)

    def _escrever(self, game_id: str, conteudo: str) -> bool:
        try:
            gravar_atomico(shared.games_dir / f"{game_id}.json", conteudo)
        except Exception:  # noqa: BLE001
            logging.exception("Não foi possível gravar %s", game_id)
            self._falhas[game_id] = conteudo
            na_thread_principal(self._avisar, game_id)
            return False
        if self._falhas.pop(game_id, None) is not None:
            na_thread_principal(self._avisados.discard, game_id)
        return True

    def _avisar(self, game_id: str) -> None:
        if shared.aplicativo is None or game_id in self._avisados:
            return
        self._avisados.add(game_id)
        if not self._aviso_marcado:
            self._aviso_marcado = True
            QTimer.singleShot(_ESPERA_DO_AVISO_MS, self._mostrar_aviso)

    def _mostrar_aviso(self) -> None:
        self._aviso_marcado = False
        if shared.aplicativo is not None and (texto := self._texto(self._avisados)):
            shared.aplicativo.avisos.adicionar(texto, chave=CHAVE_DO_RECADO)

    @staticmethod
    def _texto(ids: Iterable[str]) -> str:
        """Vazio se não sobrou nenhum: um jogo excluído não tem o que salvar."""
        jogos = [jogo for game_id in ids if shared.store is not None and (jogo := shared.store.get(game_id)) is not None]
        if len(jogos) > 1:
            return _("Não foi possível salvar as alterações de {} jogos.").format(len(jogos))
        return _("Não foi possível salvar as alterações de {}.").format(jogos[0].name) if jogos else ""
