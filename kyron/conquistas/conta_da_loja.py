"""O que as contas das lojas (Microsoft, Epic, EA e PlayStation) fazem igual: guardar, ler, renovar e desconectar.

Cada `conta.py` traz uma subclasse de `ContaDaLoja` com o login e o formato da sua loja, e a expõe em funções do módulo. As regras, para todas:

- a chave fica cifrada pelo DPAPI (``utils/dpapi.py``) num arquivo de ``contas/``, fora do backup; o acesso, só na memória;
- a chave que a loja trocou é guardada antes de o acesso novo ser usado. Se não couber no disco, segue na memória e é gravada na renovação seguinte ou ao fechar o app (`gravar_pendente`);
- as renovações vão uma de cada vez, e um acesso recusado por dois pedidos gasta uma só;
- a resposta que chega depois de a pessoa sair ou trocar de conta é descartada;
- só a recusa definitiva da chave desconecta; rede fora, loja fora do ar e arquivo preso, não. A loja que recusa o pedido sem dizer que é a chave (400 ou 401) também não, mas a pessoa é avisada (uma vez por execução).

Nada de chave, acesso, id da conta ou corpo de resposta vai para o log, nem no ``repr`` da sessão.
"""

import base64
import json
import logging
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Optional

import requests

from kyron import shared
from kyron.conquistas import aviso_da_conta
from kyron.utils import dpapi
from kyron.utils.gravar_atomico import apagar_insistindo, gravar_atomico
from kyron.utils.ler_json import ler_json
from kyron.utils.thread_principal import na_thread_principal

# Um acesso que vence em menos que isto já é renovado.
MARGEM = 5 * 60
# De quanto em quanto tempo se tenta ler de novo a conta que estava presa na abertura.
_RELER = 30


@dataclass
class Acesso:
    valor: Any
    vence: float

    def __repr__(self) -> str:
        return f"Acesso(***, vence={self.vence!r})"


@dataclass(repr=False)
class Sessao:
    """A base das sessões: cada loja junta a chave (ou os cookies) e o que mais guardar."""

    nome: str = ""
    conta: str = ""
    acesso: Optional[Acesso] = None

    def __repr__(self) -> str:
        return f"{type(self).__name__}(***)"


class _ContaTrocada(Exception):
    """A pessoa saiu, ou entrou com outra conta, enquanto a renovação corria."""


class ContaDaLoja:
    loja: str  # o nome nas mensagens de log
    arquivo: str  # em `contas/`
    campo: str = "renovacao"  # onde vai, no JSON, a parte cifrada
    recusas: tuple[type[Exception], ...]  # o que `_renovar` levanta quando só um novo login resolve

    def __init__(self) -> None:
        # `_trava` guarda a sessão e o arquivo (só memória e disco, nunca rede: quem sai está na thread principal);
        # `_renovando` serializa as renovações, que vão à rede.
        self._trava = threading.Lock()
        self._renovando = threading.Lock()
        self._sessao: Any = None
        self._avisou = False
        self._avisou_da_falha = False
        self._ouvintes: list[Callable[[], None]] = []
        # A chave da sessão é mais nova que a do disco, e a loja já pode ter invalidado a antiga.
        self._sem_gravar = False
        # O arquivo existe, mas não deu para ler: quando tentar de novo.
        self._reler_em: Optional[float] = None
        self._sem_conexao = False

    # --- o que cada loja define ---

    def _aviso(self) -> str:
        """O aviso de que a conta foi desconectada."""
        raise NotImplementedError

    def _em_claro(self, sessao: Any) -> dict[str, str]:
        """Os campos do arquivo que não são segredo."""
        raise NotImplementedError

    def _segredo(self, sessao: Any) -> str:
        """O texto que vai cifrado."""
        raise NotImplementedError

    def _montar(self, dados: dict, segredo: str) -> Any:
        """A sessão a partir do arquivo. Levanta ``ValueError``, ``KeyError`` ou ``TypeError``."""
        raise NotImplementedError

    def _renovar(self, sessao: Any, forcar: bool) -> Acesso:
        """Vai à rede e devolve o acesso novo; a chave que vier trocada passa por `_trocar` antes de qualquer outra coisa."""
        raise NotImplementedError

    # --- o arquivo ---

    def _caminho(self) -> Path:
        return shared.contas_dir / self.arquivo

    def _salvar(self, sessao: Any) -> bool:
        """Grava a conta; ``False`` (logado) se não deu para cifrar ou gravar."""
        protegido = dpapi.proteger(self._segredo(sessao).encode("utf-8"))
        if protegido is None:
            logging.warning("Conta %s: não foi possível cifrar a chave", self.loja)
            return False
        conteudo = {**self._em_claro(sessao), self.campo: base64.b64encode(protegido).decode("ascii")}
        try:
            gravar_atomico(self._caminho(), json.dumps(conteudo, ensure_ascii=False))
        except (OSError, ValueError) as erro:
            logging.warning("Conta %s não gravada: %s", self.loja, type(erro).__name__)
            return False
        return True

    def carregar(self) -> None:
        with self._trava:
            self._ler()

    def _ler(self) -> None:
        """Chamar com `_trava` tomada."""
        self._reler_em = None
        try:
            dados = ler_json(self._caminho())
            aberto = dpapi.abrir(base64.b64decode(dados[self.campo], validate=True))
            if aberto is None:
                raise ValueError("não decifra")
            self._sessao = self._montar(dados, aberto.decode("utf-8"))
        except FileNotFoundError:
            pass
        except OSError as erro:
            # Preso por outro programa: a conta continua lá, e `conectada` tenta de novo.
            logging.warning("Conta %s não lida agora (%s)", self.loja, type(erro).__name__)
            self._reler_em = time.monotonic() + _RELER
        except (ValueError, KeyError, TypeError, AttributeError, RecursionError) as erro:
            logging.info("Conta %s guardada ilegível (%s)", self.loja, type(erro).__name__)

    def gravar_pendente(self) -> bool:
        """Tenta de novo a gravação que falhou. ``True`` se não há nada pendente ou gravou."""
        with self._trava:
            if self._sem_gravar and self._sessao is not None:
                self._sem_gravar = not self._salvar(self._sessao)
                if self._sem_gravar:
                    logging.warning("Conta %s: a chave nova não foi gravada", self.loja)
            return not self._sem_gravar

    # --- o estado ---

    def conectada(self) -> bool:
        reler_em = self._reler_em
        if reler_em is not None and time.monotonic() >= reler_em:
            with self._trava:
                # Outra thread pode ter acabado de ler: uma sessão nova no lugar da dela descartaria a chave que ela está renovando.
                leu = self._reler_em == reler_em
                if leu:
                    self._ler()
            if leu and self._sessao is not None:
                na_thread_principal(self._notificar, False)
        return self._sessao is not None

    def nome(self) -> Optional[str]:
        sessao = self._sessao
        return sessao.nome if sessao is not None else None

    def id_da_conta(self) -> Optional[str]:
        self.conectada()  # relê a conta que estava presa na abertura: a sincronização da PSN só pergunta por aqui
        sessao = self._sessao
        return sessao.conta if sessao is not None else None

    def sem_conexao(self) -> bool:
        """Se a última renovação falhou por falta de conexão (e não por uma resposta da loja)."""
        return self._sem_conexao

    def ao_mudar(self, ouvinte: Callable[[], None]) -> Callable[[], None]:
        """Registra `ouvinte` (chamado na thread principal a cada conexão ou desconexão) e devolve a função que o remove."""
        return aviso_da_conta.inscrever(self._ouvintes, ouvinte)

    def _notificar(self, avisar: bool) -> None:
        """Na thread principal: aviso (uma vez), ouvintes e o cartão do jogo aberto."""
        self._avisou = aviso_da_conta.notificar(avisar, self._avisou, self._ouvintes, self._aviso(), self.loja)

    def _avisar_da_falha(self) -> None:
        """Na thread principal: a conta continua conectada, mas a loja não aceita o pedido."""
        if self._sessao is None or self._avisou_da_falha:
            return
        texto = _(
            "Não foi possível atualizar os dados da conta {}. Se o problema persistir, saia da conta nas Preferências e entre novamente."
        ).format(self.loja)
        self._avisou_da_falha = aviso_da_conta.notificar(True, False, [], texto, self.loja)

    # --- conectar, renovar e sair ---

    def _publicar(self, sessao: Any) -> None:
        """Guarda e conecta. Levanta ``OSError`` se não gravou: a conta sumiria na próxima abertura."""
        with self._trava:
            if not self._salvar(sessao):
                raise OSError(f"conta {self.loja} não gravada")
            self._sessao = sessao
            self._avisou = self._avisou_da_falha = self._sem_gravar = False
            self._reler_em = None
        na_thread_principal(self._notificar, False)

    def _trocar(self, sessao: Any, **novos: Any) -> None:
        """Põe na sessão o que a loja trocou e grava, se o que vai ao disco mudou. Levanta ``_ContaTrocada``."""
        with self._trava:
            if self._sessao is not sessao:
                raise _ContaTrocada()
            antes = self._em_claro(sessao), self._segredo(sessao)
            for campo, valor in novos.items():
                setattr(sessao, campo, valor)
            if self._sem_gravar or antes != (self._em_claro(sessao), self._segredo(sessao)):
                # Falhando, a conta segue na sessão e a gravação é refeita depois (`gravar_pendente`).
                self._sem_gravar = not self._salvar(sessao)

    def autorizacao(self, forcar: bool = False, recusado: Any = None) -> Any:
        """O acesso para a API da loja, renovando se venceu.

        ``forcar`` renova mesmo sem vencer; ``recusado`` é o acesso que a loja recusou (se outra thread já o trocou, vale o novo, sem gastar outra chave). Roda em thread. ``None``: sem conta, falha (logada) ou renovação recusada (conta desconectada e usuário avisado).
        """
        with self._renovando:
            with self._trava:
                sessao = self._sessao
                if sessao is None:
                    return None
                acesso = sessao.acesso
            if acesso is not None and (
                (not forcar and acesso.vence - time.time() >= MARGEM)
                or (recusado is not None and acesso.valor != recusado)
            ):
                return acesso.valor
            self._sem_conexao = False
            try:
                acesso = self._renovar(sessao, forcar)
                self._trocar(sessao, acesso=acesso)
            except _ContaTrocada:
                return None
            except self.recusas:
                with self._trava:
                    if self._sessao is not sessao:
                        return None
                    logging.info("Conta %s: renovação recusada; desconectando", self.loja)
                    self._desconectar(avisar=True)
                return None
            except Exception as erro:  # pylint: disable=broad-exception-caught
                # Rede fora, resposta fora do formato, o que for: a conta continua conectada e a próxima tentativa renova de novo.
                self._sem_conexao = isinstance(erro, requests.ConnectionError)
                logging.info("Conta %s: renovação falhou (%s)", self.loja, type(erro).__name__)
                # Uma resposta de erro é falsa num `if`.
                resposta = getattr(erro, "response", None)
                if resposta is not None and resposta.status_code in (400, 401):
                    na_thread_principal(self._avisar_da_falha)
                return None
            return acesso.valor

    def _desconectar(self, avisar: bool) -> None:
        """Chamar com `_trava` tomada."""
        self._sessao = None
        self._sem_gravar = False
        try:
            apagar_insistindo(self._caminho())
        except OSError as erro:
            logging.warning("Conta %s não apagada: %s", self.loja, type(erro).__name__)
        na_thread_principal(self._notificar, avisar)

    def sair(self) -> Any:
        """Desconecta sem aviso (o usuário pediu) e devolve a sessão encerrada.

        Levanta ``OSError``, ainda conectada, se o arquivo não pôde ser apagado: a conta voltaria na próxima abertura."""
        with self._trava:
            try:
                apagar_insistindo(self._caminho())
            except OSError as erro:
                logging.warning("Conta %s não apagada: %s", self.loja, type(erro).__name__)
                raise
            sessao, self._sessao = self._sessao, None
            self._sem_gravar = False
            self._reler_em = None
        na_thread_principal(self._notificar, False)
        return sessao
