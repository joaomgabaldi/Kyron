# updates_checker.py
#
# Copyright 2026 joaomgabaldi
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

"""Consulta o feed de repacks e acende o aviso de "atualização disponível" por jogo.

A rede roda numa thread de trabalho; o que toca jogos ou tela volta à principal. O estado vive nos jogos (:class:`~kyron.jogo.Jogo`): um digest é novo para o jogo se for mais recente que o último patch dispensado (``update_dismissed_ts``). Um jogo recém-ativado (0) é posto em dia com o digest mais recente que o cita, e o feed só traz posts recentes.
"""

import logging
import threading
import time
from typing import Optional

import requests

from kyron import shared
from kyron.jogo import Jogo
from kyron.utils.passada_agendada import PassadaAgendada
from kyron.utils.thread_principal import na_thread_principal
from kyron.utils.title_match import CONFIDENT_SCORE, compare_titles
from kyron.utils.updates_feed import DigestEntry, UpdatePost, fetch_feed_text, parse_feed

_INTERVAL_KEY = "updates-check-interval"

# Uma consulta que falhou não espera o intervalo inteiro (horas).
ESPERA_DEPOIS_DA_FALHA = 10 * 60

_trava_do_feed = threading.Lock()
_lido_em, _ultimo_texto = float("-inf"), ""


def texto_do_feed(aceita_recente: bool = False) -> str:
    """O feed que as Novidades e este aviso leem, baixado uma vez por vez.

    ``aceita_recente``: vale o que foi baixado há menos de `ESPERA_DEPOIS_DA_FALHA` (na abertura os dois o pedem).
    Levanta ``requests.RequestException``.
    """
    global _lido_em, _ultimo_texto  # pylint: disable=global-statement
    with _trava_do_feed:
        if not aceita_recente or time.monotonic() - _lido_em > ESPERA_DEPOIS_DA_FALHA:
            _ultimo_texto = fetch_feed_text()
            _lido_em = time.monotonic()
        return _ultimo_texto


def fetch_feed() -> list[UpdatePost]:
    return parse_feed(texto_do_feed(aceita_recente=True))


class UpdatesChecker(PassadaAgendada):
    """A consulta ao feed, repetida no intervalo das preferências, e a aplicação dos resultados."""

    def __init__(self) -> None:
        super().__init__()
        # O aviso "há atualizações" sai uma vez por execução, não a cada consulta.
        self._startup_toast_shown = False

    @staticmethod
    def _intervalo() -> int:
        """Em segundos; 0 desliga a consulta agendada."""
        return max(0, shared.schema.get_int(_INTERVAL_KEY)) * 3600

    def start(self) -> None:
        """Arma a consulta da abertura, que depois se repete. Com intervalo 0, nada é armado e os jogos ficam como estão."""
        if self._intervalo():
            super().start()
        else:
            self._stopped = False  # a pedida pela edição de um jogo ainda vale
            self._desarmar()

    def run_async(self) -> None:
        if self._running:
            self._armar(self.espera_da_importacao)  # uma de antes do `stop` ainda está em voo
            return
        if intervalo := self._intervalo():
            self._armar(intervalo)
        self.check_async()

    def check_async(self) -> None:
        """Uma consulta fora da principal, se não houver uma. Sem jogo ativado, nem faz a requisição."""
        if self._stopped:
            return
        # Sobre um retrato: a importação adiciona jogos de outra thread.
        if not any(getattr(game, "track_updates", False) for game in list(shared.store)):
            return
        if self._reservar():
            threading.Thread(target=self._poll_thread, args=(self._generation,), daemon=True).start()

    def _poll_thread(self, geracao: int) -> None:
        posts: Optional[list[UpdatePost]] = None
        try:
            posts = fetch_feed()
        except requests.RequestException as error:
            # Consulta que falha não é evento: os avisos não mudam.
            logging.info("Repack update feed poll failed: %s", error)
        except Exception:  # pylint: disable=broad-exception-caught
            logging.warning("Unexpected error polling repack update feed", exc_info=True)
        finally:
            na_thread_principal(self._apply, posts, geracao)

    def _apply(self, posts: Optional[list[UpdatePost]], geracao: int) -> None:
        self._liberar()
        # Resultado que chega depois do encerramento, ou de antes de um recomeço, é descartado.
        if self._deve_parar(geracao):
            return
        if posts is None and self._intervalo():
            self._armar(ESPERA_DEPOIS_DA_FALHA)
        if not posts:
            return

        self._evaluate_all(posts)
        self._maybe_show_startup_toast()

    def _evaluate_all(self, posts: list[UpdatePost]) -> None:
        """Confere cada jogo acompanhado com o resultado. Sobre um retrato: a comparação difusa é longa demais para segurar a store, e a importação adiciona jogos."""
        for game in list(shared.store):
            if getattr(game, "removed", False) or not getattr(
                game, "track_updates", False
            ):
                continue
            self._evaluate_game(game, posts)

    def _maybe_show_startup_toast(self) -> None:
        """Avisa uma vez, após a primeira consulta avaliada, os jogos com atualização pendente (os dispensados ficam de fora)."""
        if self._startup_toast_shown:
            return
        self._startup_toast_shown = True

        names = [
            game.name
            for game in list(shared.store)
            if not getattr(game, "removed", False) and game.has_update
        ]
        if not names or shared.aplicativo is None:
            return

        if len(names) == 1:
            message = _("Atualização para {} disponível").format(names[0])
        else:
            joined = ", ".join(names[:-1]) + _(" e ") + names[-1]
            message = _("Atualizações para {} disponíveis").format(joined)

        # Texto puro: a fila de avisos não interpreta markup.
        shared.aplicativo.avisos.adicionar(message)

    def _evaluate_game(self, game: Jogo, posts: list[UpdatePost]) -> None:
        """Acende o aviso de ``game`` se um patch não dispensado o cita. Vence o digest mais novo (``posts`` vem do mais novo), com o link do repack."""
        best_ts = 0
        best_url = ""
        for post in posts:
            entry = self._match_in_post(game, post)
            if entry is not None:
                best_ts = post.timestamp
                best_url = entry.url
                break

        # Só conta patch estritamente mais novo que o último dispensado.
        if best_ts <= game.update_dismissed_ts:
            return

        # Grava se o patch *ou* o link mudou: só pelo timestamp perderia o aviso já aceso sem link (versão antiga).
        if best_ts != game.update_available_ts or best_url != game.update_url:
            game.update_available_ts = best_ts
            game.update_url = best_url
            logging.info(
                "Update available for %s (%s) from digest at %d: %s",
                game.name,
                game.game_id,
                best_ts,
                best_url or "(no link)",
            )
            game.save()
            game.update()

    @staticmethod
    def _match_in_post(game: Jogo, post: UpdatePost) -> Optional[DigestEntry]:
        """A entrada do digest que casa com ``game`` com confiança (``CONFIDENT_SCORE``), ou None.

        A assinatura numérica impede que o patch de uma sequência acenda o jogo base, e as regras de edição
        deixam "Game: Definitive Edition" casar com "Game".
        """
        for entry in post.entries:
            if compare_titles(game.name, entry.name).score >= CONFIDENT_SCORE:
                return entry
        return None
