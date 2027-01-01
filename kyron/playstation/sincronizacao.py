# sincronizacao.py
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""A sincronização do tempo de jogo da PSN: no máximo uma por hora (ou forçada), numa thread de trabalho.

Busca os títulos da conta, grava-os (``playstation/dados.py``), põe os novos na biblioteca (``playstation/biblioteca.py``,
que completa os dados deles depois), baixa as capas (``playstation/capas.py``) e, por último, lê os troféus
(``playstation/trofeus.py``). Uma falha da PSN não grava nada. O log
leva só o tipo da exceção (``api`` já registra o endpoint, o status e o código da Sony).
"""

import logging
import threading
import time
from typing import Callable

import requests

from kyron.conquistas import aviso_da_conta
from kyron.playstation import api, biblioteca, capas, conta, dados, trofeus
from kyron.playstation.api import Titulo
from kyron.utils.thread_principal import na_thread_principal

INTERVALO = 3600

_trava = threading.Lock()
_rodando = False
_ouvintes: list[Callable[[], None]] = []


def _iniciar(alvo: Callable[[], None]) -> None:
    # Daemon: uma sincronização em curso nunca atrasa o fechamento do app (o que já foi gravado está completo).
    threading.Thread(target=alvo, name="sincronizacao-psn", daemon=True).start()


def ao_terminar(ouvinte: Callable[[], None]) -> Callable[[], None]:
    """Registra ``ouvinte`` (chamado na thread principal ao fim de cada sincronização) e devolve quem o remove."""
    return aviso_da_conta.inscrever(_ouvintes, ouvinte)


def talvez(forcar: bool = False) -> None:
    """Sincroniza numa thread se há conta, nenhuma sincronização em curso e a última foi há uma hora ou mais."""
    id_ = conta.id_da_conta()
    if id_ is not None:
        _iniciar(lambda: _rodar(id_, forcar))


def _na_hora(id_: str) -> bool:
    ultima = dados.sincronizado_em(id_)
    # Sem poder ler o arquivo, nada do que viesse seria gravado. Relógio que voltou (diferença negativa) não segura.
    return ultima is not None and not 0 <= time.time() - ultima < INTERVALO


def _rodar(id_: str, forcar: bool) -> None:
    global _rodando  # pylint: disable=global-statement
    if not forcar and not _na_hora(id_):
        return
    with _trava:
        if _rodando:
            return
        _rodando = True
    feita = None
    try:
        feita = _sincronizar()
    except Exception as erro:  # pylint: disable=broad-exception-caught
        # Só o tipo: a mensagem de um HTTPError traz a URL com a query.
        logging.warning("PSN: sincronização falhou (%s)", type(erro).__name__)
    finally:
        with _trava:
            _rodando = False
        na_thread_principal(_avisar)
    # Fora da sincronização: a primeira leitura leva minutos e não pode segurar o próximo tempo de jogo.
    if feita is not None:
        try:
            trofeus.atualizar(*feita)
        except Exception as erro:  # pylint: disable=broad-exception-caught
            logging.warning("PSN: troféus falharam (%s)", type(erro).__name__)


def _avisar() -> None:
    for ouvinte in list(_ouvintes):
        try:
            ouvinte()
        except Exception:  # pylint: disable=broad-exception-caught
            logging.warning("Falha num ouvinte da sincronização da PSN", exc_info=True)


# Os dados dos jogos novos chegam depois da sincronização: quem a ouve também os quer.
biblioteca.ao_completar = _avisar


def _sincronizar() -> tuple[str, list[Titulo], str] | None:
    """O token, os títulos e a conta, para os troféus; ``None`` se nada foi gravado."""
    id_ = conta.id_da_conta()
    acesso = conta.autorizacao()
    if id_ is None or acesso is None:
        return None
    try:
        titulos = api.listar_titulos(acesso)
    except requests.HTTPError as erro:
        if erro.response is None or erro.response.status_code != 401:
            raise
        # Token recusado antes de vencer: uma renovação e uma nova tentativa.
        acesso = conta.autorizacao(forcar=True, recusado=acesso)
        if acesso is None:
            return None
        titulos = api.listar_titulos(acesso)
    # A conta trocou durante a busca: os títulos são da anterior.
    if conta.id_da_conta() != id_:
        return None
    # Arquivo ilegível não grava, e nada entra na biblioteca.
    if not dados.registrar(id_, titulos, int(time.time())):
        return None
    na_thread_principal(_avisar)
    imagens = capas.faltam(titulos)
    # Antes de os jogos entrarem: a linha do painel é uma só, a das capas e a dos dados deles.
    na_thread_principal(biblioteca.somar, len(imagens))
    na_thread_principal(biblioteca.importar, titulos)
    _baixar_capas(imagens, titulos)
    return acesso, titulos, id_


def _baixar_capas(imagens: list[str], titulos: list[Titulo]) -> None:
    faltam = len(imagens)

    def avancar() -> None:
        nonlocal faltam
        faltam -= 1
        na_thread_principal(biblioteca.avancar)

    try:
        chegou = capas.baixar(imagens, avancar)
    finally:
        if faltam:
            na_thread_principal(biblioteca.avancar, faltam)
    if chegou:
        na_thread_principal(biblioteca.importar, titulos)  # os que entraram sem capa a ganham
        na_thread_principal(_avisar)
