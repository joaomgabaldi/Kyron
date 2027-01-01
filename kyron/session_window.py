# session_window.py
#
# Copyright 2024 kramo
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

from time import monotonic
from typing import Any

from PySide6.QtCore import QObject, QTimer

from kyron import shared
from kyron.rastreador import Rastreador


class SessionWindow(Rastreador, QObject):
    """O relógio da sessão manual, na janela "Jogando {nome}" (QML), para jogos cuja saída não se detecta (Steam/Epic/UWP).

    O tempo vai para ``game.playtime`` a cada minuto: uma queda perde no máximo o último.
    """

    INTERVALO = TICK_INTERVAL = 60
    MAX_GAP = TICK_INTERVAL + 30

    def __init__(self, game: Any, espera: int = 0) -> None:
        """``espera``: os segundos desde a abertura que o outro rastreador passou sem ver o jogo; contam como tempo desta sessão."""
        super().__init__()
        SessionWindow.active = self
        self.game = game
        # Monotônico, não de parede: mede um intervalo, e `time()` se move com NTP, mudança manual e volta do repouso.
        self.session_start = monotonic()
        self.session_seconds = espera
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.flush)
        self.timer.start(self.TICK_INTERVAL * 1000)

    @property
    def elapsed(self) -> int:
        """Os segundos da sessão, inclusive os ainda não gravados: `flush` adianta `session_start` a cada minuto, e sem somar o
        já gravado o relógio voltaria a zero.
        """
        return self.session_seconds + int(monotonic() - self.session_start)

    def flush(self) -> None:
        self.session_start = self._somar(self.session_start, monotonic())
        if self._creditar():
            self.game.save()

    def present(self) -> None:
        """Põe a camada da sessão e pede a janela "Jogando {nome}"."""
        shared.sessao.show_session_blocker(self.game)
        shared.sessao.abrir_janela_manual(self)

    def close(self, *_args: Any) -> None:
        """Encerra a sessão. Chamar de novo não faz nada."""
        self._terminar()
