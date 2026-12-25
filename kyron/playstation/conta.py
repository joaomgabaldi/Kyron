# conta.py
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""A conta PSN do usuário: guarda, renovação e desconexão.

O login é o do app móvel da PlayStation: o usuário entra em playstation.com no navegador e cola o NPSSO
(``playstation/janela.py``); o app o troca por um código e o código pelas chaves. O app nunca vê a senha.

Só a chave de renovação, a validade dela, o id da conta e o Online ID são guardados, cifrados pelo DPAPI
(``utils/dpapi.py``) em ``contas/playstation.json``, fora do backup; o token de acesso fica só na memória. A chave
dura poucos dias e cada renovação devolve outra: a nova é gravada antes de o token ser publicado, e as renovações
vão uma de cada vez. Desconectar (pelo usuário ou porque a Sony recusou a chave) nunca apaga os dados do
PlayStation (``playstation/dados.py``).

Nada de token, NPSSO, código, id da conta ou corpo de resposta vai para o log: só o tipo da exceção (o resto é de
``playstation/api.py``).
"""

import base64
import json
import logging
import threading
import time
from dataclasses import dataclass
from typing import Callable, Optional

from kyron import shared
from kyron.conquistas import aviso_da_conta
from kyron.playstation import api, dados
from kyron.utils import dpapi
from kyron.utils.gravar_atomico import gravar_atomico
from kyron.utils.thread_principal import na_thread_principal

PAGINA_DE_LOGIN = api.PAGINA_DE_LOGIN
_MARGEM = 5 * 60


@dataclass
class _Acesso:
    valor: str
    vence: float

    def __repr__(self) -> str:
        return f"_Acesso(***, vence={self.vence!r})"


@dataclass
class _Sessao:
    renovacao: str
    renovacao_vence: float
    conta: str
    nome: str
    acesso: Optional[_Acesso] = None

    def __repr__(self) -> str:
        return "_Sessao(***)"


# `_trava` guarda `_sessao` e o arquivo (só memória e disco, nunca rede);
# `_renovando` serializa as renovações, que vão à rede.
_trava = threading.Lock()
_renovando = threading.Lock()
_sessao: Optional[_Sessao] = None
_avisou = False
_ouvintes: list[Callable[[], None]] = []
# A chave da sessão é mais nova que a do disco (a gravação falhou) e a Sony já invalidou a antiga. Regravada na
# próxima renovação e ao fechar o app; se nunca der, a próxima abertura desconecta com aviso.
_sem_gravar = False


def _arquivo():
    return shared.contas_dir / "playstation.json"


def _salvar(sessao: _Sessao) -> bool:
    """Grava a conta; ``False`` (logado) se não deu para cifrar ou gravar."""
    protegido = dpapi.proteger(
        json.dumps(
            {
                "renovacao": sessao.renovacao,
                "renovacao_vence": sessao.renovacao_vence,
                "id": sessao.conta,
                "nome": sessao.nome,
            },
            ensure_ascii=False,
        ).encode("utf-8")
    )
    if protegido is None:
        logging.warning("Conta PlayStation: não foi possível cifrar a chave de renovação")
        return False
    try:
        gravar_atomico(_arquivo(), json.dumps({"cifrado": base64.b64encode(protegido).decode("ascii")}))
    except OSError as erro:
        logging.warning("Conta PlayStation não gravada: %s", type(erro).__name__)
        return False
    return True


def carregar() -> None:
    global _sessao  # pylint: disable=global-statement
    try:
        aberto = dpapi.abrir(base64.b64decode(json.loads(_arquivo().read_text(encoding="utf-8"))["cifrado"], validate=True))
        if aberto is None:
            raise ValueError("não decifra")
        guardado = json.loads(aberto.decode("utf-8"))
        renovacao, vence, conta_, nome_ = (guardado[chave] for chave in ("renovacao", "renovacao_vence", "id", "nome"))
        if not (isinstance(renovacao, str) and renovacao and isinstance(nome_, str)):
            raise ValueError("chave ou nome fora do formato")
        if not isinstance(conta_, str) or not api._ACCOUNT_ID.fullmatch(conta_):  # noqa: SLF001
            raise ValueError("id fora do formato")
        if type(vence) not in (int, float):
            raise ValueError("validade fora do formato")
        sessao = _Sessao(renovacao, float(vence), conta_, nome_[:64])
    except FileNotFoundError:
        return
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError) as erro:
        logging.info("Conta PlayStation guardada ilegível (%s)", type(erro).__name__)
        return
    with _trava:
        _sessao = sessao


def conectada() -> bool:
    return _sessao is not None


def nome() -> Optional[str]:
    sessao = _sessao
    return sessao.nome if sessao is not None else None


def id_da_conta() -> Optional[str]:
    sessao = _sessao
    return sessao.conta if sessao is not None else None


def ao_mudar(ouvinte: Callable[[], None]) -> Callable[[], None]:
    """Registra `ouvinte` (chamado na thread principal a cada conexão ou desconexão) e devolve a função que o remove."""
    return aviso_da_conta.inscrever(_ouvintes, ouvinte)


def _notificar(avisar: bool) -> None:
    """Na thread principal: aviso (uma vez) e ouvintes."""
    global _avisou  # pylint: disable=global-statement
    _avisou = aviso_da_conta.notificar(
        avisar,
        _avisou,
        _ouvintes,
        _("A conta PlayStation foi desconectada. Entre novamente para atualizar os jogos, o tempo de jogo e os troféus."),
        "PlayStation",
    )


def _desconectar(avisar: bool) -> None:
    """Chamar com `_trava` tomada. Apaga só a conta guardada: os dados do PlayStation ficam."""
    global _sessao, _sem_gravar  # pylint: disable=global-statement
    _sessao = None
    _sem_gravar = False
    try:
        _arquivo().unlink(missing_ok=True)
    except OSError as erro:
        logging.warning("Conta PlayStation não apagada: %s", type(erro).__name__)
    na_thread_principal(_notificar, avisar)


def conectar(npsso: str) -> None:
    """Troca o NPSSO pelas chaves, confere a conta, guarda e conecta.

    Levanta ``api.NpssoRecusado``, ``requests.RequestException``, ``ValueError`` ou ``OSError`` (não gravou: a conta
    sumiria na próxima abertura); quem chama é a janela de login, que mostra o que aconteceu.
    """
    global _sessao, _avisou, _sem_gravar  # pylint: disable=global-statement
    tokens = api.tokens_do_codigo(api.codigo_do_npsso(npsso))
    conta_, nome_ = api.id_e_nome(tokens.acesso)
    sessao = _Sessao(tokens.renovacao, tokens.renovacao_vence, conta_, nome_, _Acesso(tokens.acesso, tokens.vence))
    # A primeira sincronização depois do login é só o ponto de partida. Antes de gravar a conta: se o app morrer entre os
    # dois, a marca sem a conta não faz nada, e a conta sem a marca daria o tempo do intervalo como jogado hoje.
    dados.marcar_partida(conta_, nome_)
    if not _salvar(sessao):
        raise OSError("conta PlayStation não gravada")
    with _trava:
        _sessao = sessao
        _avisou = False
        _sem_gravar = False
    na_thread_principal(_notificar, False)


def gravar_pendente() -> bool:
    """Tenta de novo a gravação da chave que falhou. ``True`` se não há nada pendente ou gravou."""
    global _sem_gravar  # pylint: disable=global-statement
    with _trava:
        if _sem_gravar and _sessao is not None:
            _sem_gravar = not _salvar(_sessao)
            if _sem_gravar:
                logging.warning("Conta PlayStation: a chave de renovação nova não foi gravada")
        return not _sem_gravar


def autorizacao(forcar: bool = False, recusado: Optional[str] = None) -> Optional[str]:
    """O token de acesso para a API da PSN, renovando se venceu.

    ``forcar`` renova mesmo sem vencer; ``recusado`` é o token que a PSN recusou (se outra thread já o trocou, vale o
    novo, sem gastar outra chave). Roda em thread. ``None``: sem conta, falha (logada) ou chave recusada ou vencida
    (conta desconectada e usuário avisado).
    """
    global _sem_gravar  # pylint: disable=global-statement
    # Rede fora de `_trava`; `_renovando` serializa as renovações; a publicação confere que a sessão ainda é a mesma.
    with _renovando:
        with _trava:
            sessao = _sessao
            if sessao is None:
                return None
            acesso, renovacao, renovacao_vence = sessao.acesso, sessao.renovacao, sessao.renovacao_vence
        if acesso is not None and (
            (not forcar and acesso.vence - time.time() >= _MARGEM)
            or (recusado is not None and acesso.valor != recusado)
        ):
            return acesso.valor
        try:
            if renovacao_vence <= time.time():
                raise api.RenovacaoRecusada()
            tokens = api.renovar(renovacao)
            with _trava:
                if _sessao is not sessao:
                    return None
                # A chave usada já não vale: a nova é gravada antes de o token ser publicado.
                sessao.renovacao, sessao.renovacao_vence = tokens.renovacao, tokens.renovacao_vence
                # Falhando, a conta segue na sessão e a gravação é refeita depois (`gravar_pendente`).
                _sem_gravar = not _salvar(sessao)
                sessao.acesso = _Acesso(tokens.acesso, tokens.vence)
        except api.RenovacaoRecusada:
            with _trava:
                if _sessao is not sessao:
                    return None
                logging.info("Conta PlayStation: chave de renovação recusada ou vencida; desconectando")
                _desconectar(avisar=True)
            return None
        except Exception as erro:  # pylint: disable=broad-exception-caught
            logging.info("Conta PlayStation: renovação falhou (%s)", type(erro).__name__)
            return None
        return tokens.acesso


def sair() -> None:
    """Desconecta sem aviso (o usuário pediu); os dados do PlayStation ficam."""
    with _trava:
        _desconectar(avisar=False)
