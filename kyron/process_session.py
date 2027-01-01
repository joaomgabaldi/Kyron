# process_session.py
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

"""Acompanha o tempo de jogo observando o processo do jogo, e encerra a sessão sozinha quando ele sai.

O tempo vai para ``game.playtime`` a cada consulta (uma queda só perde o último intervalo). O jogo é reconhecido por
qualquer de três sinais: o nome do executável, a pasta de instalação lida do comando e, na Store e no Game Pass, o nome
de família do pacote (ver :meth:`_is_running`). O que nenhum vê (Steam e Epic, via launcher) cai na
:class:`~kyron.session_window.SessionWindow` manual; um jogo empacotado cujo pacote nunca aparece termina sem
registro e avisa, pois "nunca visto" é jogo que não iniciou.
"""

import logging
import ntpath
import threading
from time import monotonic
from typing import TYPE_CHECKING, Any, NamedTuple, Optional

from PySide6.QtCore import QTimer

from kyron import shared
from kyron.rastreador import ESPERA, Rastreador
from kyron.utils.game_folder import CLIENTES_DE_LOJA, pasta_do_jogo
from kyron.utils.process_monitor import (
    is_package_running,
    is_process_running,
    is_process_running_under,
)
from kyron.utils.run_executable import aumid_from_command
from kyron.utils.thread_principal import na_thread_principal

if TYPE_CHECKING:
    from kyron.jogo import Jogo


class Sinais(NamedTuple):
    """Por onde o jogo é reconhecido; vazio onde não há o que vigiar. Com os três vazios a sessão é a manual."""

    # Só quando o usuário pediu: o campo mantém o valor com a chave desligada, e um jogo que chega pela pasta não pode
    # ressuscitar um nome que o dono desligou.
    executavel: str
    # Nome de família do pacote que vale como "o jogo está rodando", vazio fora da Store/Game Pass. Um nome basta: todo
    # processo de um título (launcher ou jogo) reporta a família do próprio título, mesmo em pacotes irmãos (Call of Duty).
    pacote: str
    # Vigiada além do executável, não no lugar: a pasta pega o jogo que muda de executável, e o nome pega o comando que aponta para uma
    # subpasta (Battlefield 6 lança `SP\bf6.exe` mas guarda o multiplayer um nível acima). Vazia no empacotado: o pacote já basta.
    pasta: str


def sinais_do_jogo(game: "Jogo") -> Sinais:
    executavel = game.process_executable.strip() if game.track_process else ""
    # O programa da loja segue aberto depois do jogo: por ele o tempo não pararia.
    if ntpath.basename(executavel.strip('"')).casefold().removesuffix(".exe") + ".exe" in CLIENTES_DE_LOJA:
        executavel = ""
    pacote = aumid_from_command(game.executable).split("!", 1)[0]
    return Sinais(executavel, pacote, "" if pacote else pasta_do_jogo(game.executable))


class ProcessSession(Rastreador):

    # Segundos entre consultas à lista de processos; curto para a tolerância configurada governar a espera.
    INTERVALO = POLL_INTERVAL = 2
    # Quanto esperar o processo aparecer: launchers, compilação de shaders e anti-cheats atrasam o exe de verdade.
    STARTUP_GRACE = ESPERA
    # Menor para jogo empacotado: a ativação pelo shell produz um processo do pacote em segundos ou falhou; cinco minutos
    # abririam a janela manual por cima de um jogo já rodando.
    PACKAGE_STARTUP_GRACE = 90
    # Com que frequência gravar o tempo acumulado no disco (rede de segurança contra queda ou falta de luz).
    PERSIST_INTERVAL = 60
    # Um intervalo entre consultas maior que isto é o PC dormindo (o relógio monotônico continua contando), não jogo; é
    # creditado como uma consulta só.
    MAX_GAP = POLL_INTERVAL + 30

    def __init__(self, game: "Jogo") -> None:
        self.game = game
        self.exe_name, self.package_family, self.install_dir = sinais_do_jogo(game)
        # Segundos a esperar depois que o processo some antes de encerrar, para o jogo que se reinicia não ser cortado; ajustável.
        self.grace = max(0, shared.schema.get_int("process-tracking-grace"))
        self.counting = False
        # Todas monotônicas, nunca de parede: medem intervalos (ver `_accumulate`).
        self.last_tick: Optional[float] = None
        self.last_persist = 0.0
        self.waited = 0
        self.startup_grace = (
            self.PACKAGE_STARTUP_GRACE if self.package_family else self.STARTUP_GRACE
        )
        self.missing_since: Optional[float] = None
        self._consultando = False

    @property
    def elapsed(self) -> int:
        """Segundos contados até agora, incluindo o trecho ainda não gravado: `session_seconds` só se move numa consulta, e o
        relógio saltaria de dois em dois. Fica em zero enquanto se espera o jogo e para quando ele some.
        """
        if self.counting and self.last_tick is not None:
            return self.session_seconds + int(monotonic() - self.last_tick)
        return self.session_seconds

    def _is_running(self) -> Optional[bool]:
        """O jogo está rodando agora? Aceita qualquer um dos três sinais. None se o Windows não respondeu: "não sei" não é "fechou".

        O pacote é perguntado primeiro: sobrevive ao jogo se relançar com outro executável (a campanha de Call of Duty troca
        ``cod23-cod.exe`` por ``sp23\\sp23-cod.exe``) e distingue dois títulos do Game Pass. Mas não no lugar dos outros: só
        responde onde ``OpenProcess`` consegue, e um handle recusado volta como "sem pacote"; um pacote mudo não prova que o
        jogo não roda. O nome vem antes da pasta por ser mais barato (a pasta abre cada processo).
        """
        incerto = False
        for alvo, rodando in (
            (self.package_family, is_package_running),
            (self.exe_name, is_process_running),
            (self.install_dir, is_process_running_under),
        ):
            if not alvo:
                continue
            resposta = rodando(alvo)
            if resposta:
                return True
            incerto = incerto or resposta is None
        return None if incerto else False

    def start(self) -> None:
        ProcessSession.active = self
        self.last_persist = monotonic()
        # Bloqueia a janela principal para não iniciar uma segunda sessão por ela.
        shared.sessao.show_session_blocker(self.game)
        self.timer = QTimer()
        self.timer.timeout.connect(self._consultar)
        self.timer.start(self.POLL_INTERVAL * 1000)

    def _consultar(self) -> None:
        """Pergunta ao Windows noutra thread: percorrer os processos leva mais que um quadro da tela."""
        if self._consultando:
            return
        self._consultando = True
        threading.Thread(target=self._responder, name="vigia-do-jogo", daemon=True).start()

    def _responder(self) -> None:
        try:
            running = self._is_running()
        except Exception:  # pylint: disable=broad-exception-caught
            logging.warning("Could not check whether %s is running", self.game.name, exc_info=True)
            running = None
        na_thread_principal(self._receber, running)

    def _receber(self, running: Optional[bool]) -> None:
        self._consultando = False
        if not self._encerrada:
            self._poll(running)

    def _poll(self, running: Optional[bool]) -> None:
        if running is None:
            return  # nada muda até a próxima consulta

        if not self.started:
            if running:
                self.started = True
                self.counting = True
                self.last_tick = monotonic()
                self.missing_since = None
                # O instante que separa uma sessão que conta de uma que não conta: sem esta linha as duas deixam o mesmo rastro no log.
                logging.debug(
                    "%s seen running after %ss; counting playtime",
                    self.game.name,
                    self.waited,
                )
            else:
                self.waited += self.POLL_INTERVAL
                if self.waited >= self.startup_grace:
                    if self.package_family:
                        # Um jogo empacotado que nunca mostrou um processo da família não iniciou (subiu o app Xbox avisando de
                        # atualização, login ou jogo desinstalado): a janela manual poria um contador na tela e `do_shutdown`
                        # gravaria horas que não existiram.
                        logging.info(
                            "No process of %s ever appeared; %s never started, "
                            "ending the session without a record",
                            self.package_family,
                            self.game.name,
                        )
                        self.stop(record=False, never_launched=True)
                    else:
                        # Aqui "nunca visto" pode ser "perdi de vista" (um launcher passou a outro executável, ou o jogo se
                        # instalou fora da pasta do comando): pedir ao usuário para encerrar é melhor que descartar uma sessão viva.
                        logging.info(
                            "%s never appeared; falling back to the manual "
                            "session window for %s",
                            self.exe_name or self.install_dir,
                            self.game.name,
                        )
                        self.stop(record=False, fall_back=True)
                    return
            return

        if running:
            self.missing_since = None
            if not self.counting:
                # Retomada depois de um sumiço breve (o jogo se relançou): novo trecho, sem contar o intervalo.
                self.counting = True
                self.last_tick = monotonic()
            self._accumulate()
            self._maybe_persist()
        else:
            if self.counting:
                # Acabou de sumir: grava o tempo até agora e pausa a contagem, para a espera abaixo nunca contar.
                self._accumulate()
                self.counting = False
            if self.missing_since is None:
                self.missing_since = monotonic()
            if monotonic() - self.missing_since >= self.grace:
                self.stop(record=True)

    def _accumulate(self) -> None:
        """Soma o tempo desde o último tick aos totais, no relógio monotônico: `time()` pula (NTP, mudança manual, volta do
        repouso), e um salto para a frente era creditado como jogo que não houve.
        """
        now = monotonic()
        if self.counting and self.last_tick is not None:
            self.last_tick = self._somar(self.last_tick, now)
            self._creditar()
        else:
            self.last_tick = now

    def _maybe_persist(self) -> None:
        now = monotonic()
        if now - self.last_persist >= self.PERSIST_INTERVAL:
            self.game.save()
            self.last_persist = now

    def flush(self) -> None:
        """Grava o tempo acumulado sem mexer na interface: usado no desligamento do app, quando os widgets já podem ter sumido."""
        if self.started:
            self._accumulate()
            self.game.save()

    def _vale(self) -> bool:
        return self.started

    def stop(
        self,
        record: bool = True,
        fall_back: bool = False,
        never_launched: bool = False,
    ) -> None:
        """Encerra a sessão, gravando o tempo se pedido.

        ``fall_back`` entrega a sessão à janela manual em vez de descartá-la (nunca vimos o jogo: a escolha é entre pedir ao
        usuário que encerre e perder a sessão em silêncio). ``never_launched``: num jogo empacotado, "nenhum processo
        visto" é jogo que não iniciou; termina sem registro e avisa. Os dois são mutuamente exclusivos.
        """
        if self._encerrada:
            return

        if fall_back:
            from kyron.session_window import SessionWindow

            # Só o rastreador muda de mãos: o jogo continua rodando, então bloqueador, papel de parede, fitas, janela estacionada
            # e controle suspenso ficam como estão (`show_session_blocker` reconhece o mesmo jogo). Sem `shared.sessao.present()`:
            # a principal está fora do caminho e o jogo pode estar em primeiro plano.
            self.gravar_o_fim(registrar=False)
            SessionWindow(self.game, self.waited).present()
            return

        aviso = _("Não foi possível detectar {} em execução").format(self.game.name) if never_launched else ""
        self._terminar(registrar=record, aviso=aviso)

    def close(self, *_args: Any) -> None:
        self.stop(record=True)
