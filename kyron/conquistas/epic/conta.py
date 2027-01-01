"""A conta Epic do usuário: guarda, renovação e desconexão.

O login é o do Epic Games Launcher, como no legendary e no Heroic: a página de login da Epic mostra um código, que o usuário cola na janela do app (`epic/janela.py`). O app nunca vê a senha.

Só a chave de renovação é guardada, em ``contas/epic.json``, pelas regras de `conta_da_loja`. A Epic troca a chave a cada uso e a antiga ainda foi aceita logo depois, sem garantia de por quanto tempo.

Nada de token, código, chave, ``account_id`` ou corpo de resposta vai para o log: só o tipo da exceção, o status HTTP e o ``errorCode`` da Epic.
"""

import logging
import re
import threading
import urllib.parse
from dataclasses import dataclass
from typing import Any, Callable, Optional

import requests

from kyron import shared
from kyron.conquistas.conta_da_loja import Acesso, ContaDaLoja, Sessao
from kyron.conquistas.saneamento import no_log, vence_em
from kyron.utils import download
from kyron.utils.gravar_atomico import apagar_insistindo

# O client do Epic Games Launcher (segredo público; legendary `egs.py`).
CLIENT_ID = "34a02cf8f4414e29b15921876da36f9a"
SEGREDO = "daafbccc737745039dffe53d94fc76cf"
_REDIRECIONAR = f"https://www.epicgames.com/id/api/redirect?clientId={CLIENT_ID}&responseType=code"
PAGINA_DE_LOGIN = "https://www.epicgames.com/id/login?redirectUrl=" + urllib.parse.quote(
    _REDIRECIONAR, safe=""
)
_OAUTH = "https://account-public-service-prod03.ol.epicgames.com/account/api/oauth"
TOKEN = f"{_OAUTH}/token"
ENCERRAR = f"{_OAUTH}/sessions/kill/"
_TEMPO = 15
_CODIGO = re.compile(r"[0-9A-Fa-f]{32}")
_CODIGO_NO_JSON = re.compile(r'"authorizationCode"\s*:\s*"([0-9A-Fa-f]{32})"')
_TAMANHO_MAXIMO_COLADO = 64 * 1024
# A biblioteca da conta em `conquistas_cache_dir` (quem a lê e grava é `epic/api.py`).
BIBLIOTECA = "epic.biblioteca.json"


class Recusada(Exception):
    """A Epic recusou a chave de renovação: só um novo login resolve."""


class CodigoRecusado(Exception):
    """O código colado não vale (vencido, já usado ou errado)."""


@dataclass(repr=False)
class _Sessao(Sessao):
    renovacao: str = ""


def _pedir(metodo: str, url: str, **kwargs: Any) -> requests.Response:
    return download.request_capped(metodo, url, timeout=_TEMPO, allow_redirects=False, **kwargs)


def _em_segundo_plano(funcao: Callable[..., None], *args: Any) -> None:
    threading.Thread(target=funcao, args=args, daemon=True).start()


def extrair_codigo(texto: Any) -> Optional[str]:
    """O código de autorização no texto colado: o código sozinho (com ou sem
    aspas) ou a página inteira da Epic. Nunca o ``sid`` nem outro número solto."""
    if not isinstance(texto, str) or len(texto) > _TAMANHO_MAXIMO_COLADO:
        return None
    texto = texto.strip()
    if "authorizationCode" in texto:
        achado = _CODIGO_NO_JSON.search(texto)
        return achado.group(1) if achado else None
    texto = texto.strip("\"'")
    return texto if _CODIGO.fullmatch(texto) else None


def _corpo(resposta: Any) -> dict:
    try:
        corpo = resposta.json()
    except (ValueError, RecursionError):
        return {}
    return corpo if isinstance(corpo, dict) else {}


def _token(dados: dict[str, str]) -> dict:
    """Pede um token. Levanta ``Recusada``, ``requests.RequestException`` ou ``ValueError``."""
    resposta = _pedir("POST", TOKEN, data={**dados, "token_type": "eg1"}, auth=(CLIENT_ID, SEGREDO))
    corpo = _corpo(resposta)
    if resposta.status_code in (400, 401) and corpo.get("error") == "invalid_grant":
        logging.info("Conta Epic: pedido recusado (%s)", no_log(corpo.get("errorCode")))
        raise Recusada()
    resposta.raise_for_status()
    if not isinstance(corpo.get("access_token"), str) or not isinstance(corpo.get("refresh_token"), str):
        raise ValueError("resposta do token fora do formato")
    return corpo


class _Conta(ContaDaLoja):
    loja = "Epic"
    arquivo = "epic.json"
    recusas = (Recusada,)

    def _aviso(self) -> str:
        return _("A conta Epic foi desconectada. Entre novamente nas Preferências.")

    def _em_claro(self, sessao: _Sessao) -> dict[str, str]:
        return {"nome": sessao.nome, "conta": sessao.conta}

    def _segredo(self, sessao: _Sessao) -> str:
        return sessao.renovacao

    def _montar(self, dados: dict, segredo: str) -> _Sessao:
        conta = dados["conta"]
        if not isinstance(conta, str) or not conta:
            raise ValueError("sem conta")
        return _Sessao(str(dados.get("nome", "")), conta, renovacao=segredo)

    def _renovar(self, sessao: _Sessao, forcar: bool) -> Acesso:
        corpo = _token({"grant_type": "refresh_token", "refresh_token": sessao.renovacao})
        self._trocar(sessao, renovacao=corpo["refresh_token"], nome=str(corpo.get("displayName") or sessao.nome))
        return Acesso(corpo["access_token"], vence_em(corpo.get("expires_in")))

    def conectar(self, codigo: str) -> None:
        """Troca o código colado pelas chaves, guarda e conecta. Levanta ``CodigoRecusado``, ``requests.RequestException``, ``ValueError``, ``KeyError`` ou ``OSError`` (não gravou: a conta sumiria na próxima abertura); a janela de login mostra o que aconteceu."""
        try:
            corpo = _token({"grant_type": "authorization_code", "code": codigo})
        except Recusada:
            raise CodigoRecusado() from None
        conta = corpo.get("account_id")
        if not isinstance(conta, str) or not conta:
            raise ValueError("resposta do token sem conta")
        acesso = Acesso(corpo["access_token"], vence_em(corpo.get("expires_in")))
        sessao = _Sessao(str(corpo.get("displayName") or ""), conta, acesso, corpo["refresh_token"])
        _esquecer_a_biblioteca()
        self._publicar(sessao)

    def sair(self) -> None:
        """Desconecta sem aviso (o usuário pediu) e tenta encerrar a sessão na Epic. Levanta ``OSError`` se não deu para apagar a conta."""
        sessao = super().sair()
        if sessao is not None and sessao.acesso is not None:
            _em_segundo_plano(_encerrar, sessao.acesso.valor)


def _esquecer_a_biblioteca() -> None:
    """A biblioteca guardada é de uma conta só: outra conta não herda o "fora da
    biblioteca" da primeira. Só log em caso de erro."""
    try:
        apagar_insistindo(shared.conquistas_cache_dir / BIBLIOTECA)
    except OSError as erro:
        logging.info("Conta Epic: biblioteca guardada não apagada (%s)", type(erro).__name__)


def _encerrar(acesso: str) -> None:
    try:
        resposta = _pedir("DELETE", ENCERRAR + acesso, headers={"Authorization": f"bearer {acesso}"})
        logging.info("Conta Epic: sessão encerrada na Epic (%s)", resposta.status_code)
    except Exception as erro:  # pylint: disable=broad-exception-caught
        logging.info("Conta Epic: sessão não encerrada na Epic (%s)", type(erro).__name__)


_conta = _Conta()
carregar = _conta.carregar
conectar = _conta.conectar
conectada = _conta.conectada
nome = _conta.nome
account_id = _conta.id_da_conta
sem_conexao = _conta.sem_conexao
ao_mudar = _conta.ao_mudar
autorizacao = _conta.autorizacao
gravar_pendente = _conta.gravar_pendente
sair = _conta.sair
