# pausa_geral.py
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""A pausa que um serviço pede ao responder 429, valendo para todos os pedidos a ele.

Sem ela, cada jogo da fila insistiria por conta própria e prolongaria o bloqueio. Quem pede chama :meth:`PausaGeral.esperar`
antes e :meth:`PausaGeral.conferir` com a resposta. Uma pausa maior que `ESPERA_MAXIMA` não prende a thread: o pedido nem sai.
A busca que a pessoa espera na tela roda em :func:`sem_esperar`: recebe o erro na hora, e :func:`aviso_do_limite` diz o porquê.
"""

import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import timezone
from email.utils import parsedate_to_datetime
from typing import Any

import requests

# Sem `Retry-After`, ou com um ilegível.
PADRAO = 60
ESPERA_MAXIMA = 5 * 60
# Um valor absurdo não pode desligar o serviço até o app fechar.
MAXIMO = 60 * 60


class LimiteAtingido(requests.RequestException):
    """O serviço pediu uma pausa: nenhum pedido sai até ela acabar."""


_da_thread = threading.local()


@contextmanager
def sem_esperar() -> Iterator[None]:
    """Nesta thread, durante o bloco, qualquer pausa em vigor levanta :class:`LimiteAtingido` em vez de ser esperada."""
    _da_thread.sem_espera = True
    try:
        yield
    finally:
        _da_thread.sem_espera = False


def aviso_do_limite(erro: BaseException) -> str:
    """O texto para a tela se ``erro`` é o limite de consultas (a pausa, ou o 429 que a começou); senão ""."""
    if isinstance(erro, LimiteAtingido) or getattr(getattr(erro, "response", None), "status_code", None) == 429:
        return _("O serviço limitou temporariamente as consultas. Tente novamente em alguns minutos.")
    return ""


def _segundos(valor: Any) -> float:
    texto = str(valor or "").strip()
    if texto.isascii() and texto.isdigit():
        return float(texto[:9])
    try:
        quando = parsedate_to_datetime(texto)
        return quando.replace(tzinfo=quando.tzinfo or timezone.utc).timestamp() - time.time()
    except (ValueError, OverflowError):
        return PADRAO


class PausaGeral:
    def __init__(self) -> None:
        self._trava = threading.Lock()
        self._ate = 0.0

    def esperar(self) -> None:
        """Espera o fim da pausa. Levanta :class:`LimiteAtingido` se ainda falta mais que `ESPERA_MAXIMA`, ou em :func:`sem_esperar`."""
        while (falta := self._ate - time.monotonic()) > 0:
            if falta > ESPERA_MAXIMA or getattr(_da_thread, "sem_espera", False):
                raise LimiteAtingido(f"rate limited for another {falta:.0f} s")
            time.sleep(min(falta, 1))

    def conferir(self, resposta: Any) -> None:
        """Um 429 pausa todos pelo `Retry-After`; uma pausa nova nunca encurta a que vale."""
        if getattr(resposta, "status_code", None) != 429:
            return
        segundos = min(MAXIMO, max(1.0, _segundos((getattr(resposta, "headers", None) or {}).get("Retry-After"))))
        with self._trava:
            self._ate = max(self._ate, time.monotonic() + segundos)
