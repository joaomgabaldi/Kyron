"""O que os clientes das lojas com conta (Xbox, Epic, EA) fazem igual: pedir com limite, separar as falhas, renovar o acesso recusado e guardar pequenos índices no cache.

Cada `api.py` fica só com os endereços, os cabeçalhos e o formato da sua loja. Só em thread. Nada de token, URL ou corpo vai para o log: só o tipo da exceção e o status.
"""

import json
import logging
import threading
from typing import Any, Callable, Optional, TypeVar

import requests

from kyron import shared
from kyron.utils import download
from kyron.utils.gravar_atomico import gravar_atomico
from kyron.utils.ler_json import ler_json
from kyron.utils.rate_limiter import RateLimiter

_TEMPO = 15
T = TypeVar("T")


class FalhaDeRede(Exception):
    """Sem conexão: os pedidos seguintes, de qualquer loja, também falhariam."""


class RespostaRuim(FalhaDeRede):
    """A loja respondeu mal (5xx, não-JSON, corpo grande demais): pode ser só este título."""


class LojaIndisponivel(FalhaDeRede):
    """A loja pediu para esperar (429) ou o acesso não pôde ser renovado: nenhum pedido a ela vale agora."""


def falha_do_status(status: int) -> Optional[FalhaDeRede]:
    """A falha que o status mostra; ``None`` para 2xx e para 4xx (a recusa de um pedido, não uma falha).

    Redirecionamento conta: nenhum pedido com credencial os segue."""
    if status == 429:
        return LojaIndisponivel()
    return RespostaRuim() if status >= 500 or 300 <= status < 400 else None


def falha_do_pedido(erro: requests.RequestException) -> Optional[FalhaDeRede]:
    """A falha de um pedido que levantou; ``None`` para um ``HTTPError`` de 4xx."""
    resposta = getattr(erro, "response", None)
    if isinstance(erro, requests.HTTPError) and resposta is not None:
        return falha_do_status(resposta.status_code)
    return FalhaDeRede() if isinstance(erro, requests.ConnectionError) else RespostaRuim()


class LimiteDaLoja(RateLimiter):
    """Bem abaixo do que os aplicativos e os sites das lojas fazem."""

    refill_period_seconds = 60
    refill_period_tokens = 30
    burst_tokens = 10


def limitador_unico(classe: type[RateLimiter]) -> Callable[[], RateLimiter]:
    """Uma função que devolve sempre o mesmo limitador, criado (com a thread dele) só no primeiro pedido."""
    trava = threading.Lock()
    criados: list[RateLimiter] = []

    def obter() -> RateLimiter:
        with trava:
            if not criados:
                criados.append(classe())
            return criados[0]

    return obter


class Cliente:
    def __init__(self, loja: str, conta: Any, recusas: frozenset[int] = frozenset({401})) -> None:
        """``conta``: o módulo da conta da loja; ``recusas``: os status que querem dizer "este acesso não vale"."""
        self._loja = loja
        self._conta = conta
        self._recusas = recusas
        self.limite = limitador_unico(LimiteDaLoja)
        self._trava = threading.Lock()
        # O acesso obtido à força: enquanto for o vigente, não se força outro (o vigia consulta a cada 15 s).
        self._acesso_forcado: Any = None

    def requisitar(self, metodo: str, url: str, **kwargs: Any) -> requests.Response:
        return download.request_capped(metodo, url, timeout=_TEMPO, allow_redirects=False, **kwargs)

    def pedir(self, metodo: str, url: str, **kwargs: Any) -> requests.Response:
        """Levanta ``FalhaDeRede`` ou ``RespostaRuim``."""
        try:
            with self.limite():
                return self.requisitar(metodo, url, **kwargs)
        except requests.RequestException as erro:
            # Só o tipo: a mensagem do requests pode trazer a URL.
            logging.info("%s: pedido falhou (%s)", self._loja, type(erro).__name__)
            raise (falha_do_pedido(erro) or RespostaRuim()) from None

    def json(self, resposta: requests.Response) -> Optional[Any]:
        """O JSON da resposta; ``None`` para 4xx. Levanta ``LojaIndisponivel`` ou ``RespostaRuim``."""
        status = resposta.status_code
        falha = falha_do_status(status)
        if falha is not None:
            logging.info("%s: a loja respondeu %s", self._loja, status)
            raise falha
        if status >= 400:
            logging.info("%s: pedido recusado (%s)", self._loja, status)
            return None
        try:
            return resposta.json()
        except (ValueError, RecursionError):
            logging.info("%s: resposta que não é JSON", self._loja)
            raise RespostaRuim() from None

    def com_acesso(self, pedir: Callable[[Any], T], recusou: Callable[[T], bool]) -> Optional[T]:
        """O que ``pedir(acesso)`` devolve, renovando o acesso uma vez se ``recusou`` disser que ele não valeu.

        ``None``: sem conta, ou recusado de novo. A segunda recusa só vai para o log: a renovação foi aceita, logo a conta vale e o problema é da loja. Levanta ``FalhaDeRede``.
        """
        recusado = None
        for forcar in (False, True):
            acesso = self._conta.autorizacao(forcar=forcar, recusado=recusado)
            if acesso is None:
                # Sem conta (ou recusada e já desconectada) é `None`; conta ainda conectada é a renovação que falhou.
                if self._conta.conectada():
                    logging.info("%s: a renovação do acesso falhou", self._loja)
                    raise FalhaDeRede() if self._conta.sem_conexao() else LojaIndisponivel()
                return None
            if forcar:
                with self._trava:
                    self._acesso_forcado = acesso
            resposta = pedir(acesso)
            if not recusou(resposta):
                return resposta
            recusado = acesso
            with self._trava:
                ja_forcado = acesso == self._acesso_forcado
            if ja_forcado:
                break
        logging.info("%s: acesso recusado também depois de renovado", self._loja)
        return None

    def autorizado(self, metodo: str, url: str, cabecalhos: Callable[[Any], dict], **kwargs: Any) -> Optional[Any]:
        """O JSON de um pedido com o acesso da conta. ``None`` e falhas: as de `com_acesso` e `json`."""
        resposta = self.com_acesso(
            lambda acesso: self.pedir(metodo, url, headers=cabecalhos(acesso), **kwargs),
            lambda recebida: recebida.status_code in self._recusas,
        )
        return None if resposta is None else self.json(resposta)

    # --- os índices no cache: o que a loja disse de cada jogo, em `conquistas_cache_dir` ---

    def ler_indice(self, nome: str) -> dict:
        try:
            return self._ler_indice(nome)
        except OSError as erro:
            logging.info("Cache da %s não lido (%s)", self._loja, type(erro).__name__)
            return {}

    def _ler_indice(self, nome: str) -> dict:
        """Levanta ``OSError`` se existe e não deu para ler; estragado é vazio."""
        try:
            dados = ler_json(shared.conquistas_cache_dir / nome)
        except FileNotFoundError:
            return {}
        except (ValueError, RecursionError) as erro:
            logging.info("Cache da %s ilegível (%s)", self._loja, type(erro).__name__)
            return {}
        return dados if isinstance(dados, dict) else {}

    def gravar_indice(self, nome: str, dados: dict) -> None:
        with self._trava:
            self._gravar_indice(nome, dados)

    def _gravar_indice(self, nome: str, dados: dict) -> None:
        try:
            gravar_atomico(shared.conquistas_cache_dir / nome, json.dumps(dados, ensure_ascii=False))
        except (OSError, ValueError) as erro:
            logging.warning("Cache da %s não gravado: %s", self._loja, type(erro).__name__)

    def anotar_no_indice(self, nome: str, chave: str, valor: Any) -> None:
        """Põe ``chave`` no índice e mantém as outras; se ele não pôde ser lido agora, não grava por cima."""
        with self._trava:
            try:
                dados = self._ler_indice(nome)
            except OSError as erro:
                logging.info("Cache da %s não lido (%s)", self._loja, type(erro).__name__)
                return
            if dados.get(chave) != valor:
                dados[chave] = valor
                self._gravar_indice(nome, dados)
