# rastreador.py
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""O que os dois rastreadores da sessão dividem (`ProcessSession`, que vê o processo, e `SessionWindow`, manual): a conta do tempo e o
fim da sessão, que é um caminho só e roda uma vez.
"""

import logging
from typing import TYPE_CHECKING, Any, Callable

from kyron import shared
from kyron.utils import session_log

if TYPE_CHECKING:
    from kyron.jogo import Jogo

# Segundos desde a abertura em que ainda não se sabe se o jogo abriu (launcher, compilação de shaders, anti-cheat).
ESPERA = 300


def passo(descricao: str, funcao: Callable[..., Any], *args: Any) -> None:
    """Um passo do fim da sessão: a falha vai ao log e os passos seguintes rodam assim mesmo."""
    try:
        funcao(*args)
    except Exception:  # pylint: disable=broad-exception-caught
        logging.exception("Fim da sessão: falha ao %s", descricao)


class Rastreador:
    # Uma sessão acompanhada por vez, em cada classe; a referência também impede a coleta do objeto enquanto o timer roda.
    active: Any = None
    # De quanto em quanto tempo se conta. Um intervalo maior que MAX_GAP é o PC dormindo (o relógio monotônico conta o sono): vale um só.
    INTERVALO: int
    MAX_GAP: int

    game: "Jogo"
    timer: Any = None
    started = False  # o processo do jogo foi visto
    session_seconds = 0
    _creditados = 0  # quanto da sessão já entrou no total do jogo
    _encerrada = False

    def _somar(self, desde: float, agora: float) -> float:
        """Soma à sessão os segundos inteiros desde ``desde`` e devolve o novo ponto de partida, que carrega a fração: truncá-la a cada
        consulta perderia tempo numa sessão longa.
        """
        segundos = int(agora - desde)
        if segundos > self.MAX_GAP:
            logging.info("%ss gap while tracking %s (sleep?); counting %ss", segundos, self.game.name, self.INTERVALO)
            desde, segundos = agora - self.INTERVALO, self.INTERVALO
        self.session_seconds += segundos
        return desde + segundos

    def _creditar(self) -> bool:
        """Passa ao total do jogo o que a sessão somou. Diz se havia algo."""
        novos = self.session_seconds - self._creditados
        self._creditados = self.session_seconds
        self.game.playtime += novos
        return novos > 0

    def _vale(self) -> bool:
        """A sessão entra no histórico?"""
        return True

    def flush(self) -> None:
        """Conta até agora e grava o jogo."""
        raise NotImplementedError

    def _parar_timer(self) -> None:
        if self.timer is not None:
            self.timer.stop()
            self.timer.deleteLater()
            self.timer = None

    def gravar_o_fim(self, registrar: bool = True) -> bool:
        """Para de contar e grava o total e o histórico, sem tocar na tela; diz se a sessão entrou no histórico. Só a primeira chamada age."""
        if self._encerrada:
            return False
        self._encerrada = True
        classe = type(self)
        if classe.active is self:
            classe.active = None
        passo("parar o relógio", self._parar_timer)
        if not registrar:
            return False
        passo("gravar o tempo de jogo", self.flush)
        if not self._vale():
            logging.info("Session for %s ended before the game was known to be running; nothing recorded", self.game.name)
            return False
        passo("anotar a sessão no histórico", session_log.record, self.game.game_id, self.session_seconds)
        return True

    def _terminar(self, registrar: bool = True, aviso: str = "") -> None:
        """O fim da sessão. Grava antes de tudo: tela, luzes e papel de parede dependem do Windows e podem falhar ou demorar."""
        if self._encerrada:
            return
        registrada = self.gravar_o_fim(registrar)
        passo("devolver a tela", shared.sessao.hide_session_blocker)
        if aviso:
            passo("avisar", shared.sessao.avisar, aviso)
        if registrada:
            passo("atualizar o jogo na tela", self.game.update)
            passo("avisar o fim", shared.sessao.session_toast, self.game, self.session_seconds)
        passo("trazer a janela", shared.sessao.present)

    def nao_abriu(self) -> bool:
        """O comando falhou ou o pedido de administrador foi recusado: encerra sem contar tempo. Diz se agiu: não age se a sessão já acabou,
        se o jogo foi visto ou se a falha chegou tarde (um disco removido no meio do jogo não apaga o que se jogou).
        """
        if self._encerrada or self.started or self.session_seconds >= ESPERA:
            return False
        if self._creditados:  # a janela manual passa ao total a cada minuto, e o pedido de administrador pode demorar mais que isso
            self.game.playtime -= self._creditados
            passo("desfazer o tempo contado", self.game.save)
        self._terminar(registrar=False, aviso=_("Não foi possível iniciar {}.").format(self.game.name))
        return True
