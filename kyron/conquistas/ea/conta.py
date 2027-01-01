"""A conta EA do usuário: guarda, renovação e desconexão.

A EA não tem OAuth para apps de terceiros: o usuário entra em ea.com no navegador e cola o pedido copiado ("Copiar como cURL", ``ea/janela.py``), do qual o app tira só os cookies ``remid`` e ``_nx_mpcid``; com eles ``accounts.ea.com`` emite o token de acesso, como o EA app. O app nunca vê a senha.

Os cookies ficam em ``contas/ea.json``, pelas regras de `conta_da_loja`. O ``remid`` é de uso único: cada renovação devolve um novo no ``Set-Cookie`` e o antigo pode ser recusado logo depois.

Nada de token, cookie, texto colado, pid, persona, nome da conta ou corpo de resposta vai para o log: só o tipo da exceção, o status HTTP e o ``error`` da EA.
"""

import json
import logging
import re
from dataclasses import dataclass
from typing import Any, NamedTuple, Optional

import requests

from kyron import shared
from kyron.conquistas.conta_da_loja import Acesso, ContaDaLoja, Sessao
from kyron.conquistas.saneamento import no_log, vence_em
from kyron.utils import download
from kyron.utils.gravar_atomico import apagar_insistindo

# O User-Agent do EA app: a Juno e o token o exigem.
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Origin/10.6.0.00000 EAApp/13.805.11.6320 Chrome/109.0.5414.120 Safari/537.36"
)
TOKEN = "https://accounts.ea.com/connect/auth?client_id=ORIGIN_JS_SDK&response_type=token&redirect_uri=nucleus:rest&prompt=none"
PAGINA_DE_LOGIN = "https://www.ea.com/login"
IDENTIDADE = "https://gateway.ea.com/proxy/identity"
_TEMPO = 15
# O que é de uma conta só, em `conquistas_cache_dir` (quem lê e grava é `ea/api.py`): a biblioteca e o conjunto de cada jogo.
BIBLIOTECA = "ea-biblioteca.json"
JOGOS = "ea-jogos.json"
# Sem letra, número, `_` ou `-` antes: `ak_remid=` e `xremid=` não são o cookie.
_REMID = re.compile(r"(?<![\w-])remid=([^;'\"\s^]+)", re.IGNORECASE)
_NX_MPCID = re.compile(r"(?<![\w-])_nx_mpcid=([^;'\"\s^]+)", re.IGNORECASE)
# O "Copiar como cURL (cmd)" escapa com `^`: `^"`, `^%`, `^^`.
_ESCAPE_DO_CMD = re.compile(r'\^(["%^])')
_NUMERO = re.compile(r"[0-9]{1,30}")
_TAMANHO_MAXIMO_COLADO = 64 * 1024


class Cookies(NamedTuple):
    remid: str
    nx_mpcid: str


    def __repr__(self) -> str:
        return "Cookies(***)"


class LoginRecusado(Exception):
    """A EA não reconheceu os cookies (``login_required``): só um novo login resolve."""


@dataclass(repr=False)
class _Sessao(Sessao):
    """``conta`` é a persona, o número que a API das conquistas pede."""

    remid: str = ""
    nx_mpcid: str = ""


def _pedir(metodo: str, url: str, **kwargs: Any) -> requests.Response:
    """O único ponto de rede da conta. O corpo é lido sob um teto antes de devolver."""
    return download.request_capped(metodo, url, timeout=_TEMPO, allow_redirects=False, **kwargs)


def extrair(texto: Any) -> Optional[Cookies]:
    """Os cookies ``remid`` e ``_nx_mpcid`` do texto colado (cURL de bash ou cmd, ou só o cabeçalho ``Cookie``); vale o primeiro valor de cada. ``None`` se faltar algum. Nunca loga o texto."""
    if not isinstance(texto, str) or len(texto) > _TAMANHO_MAXIMO_COLADO:
        return None
    texto = _ESCAPE_DO_CMD.sub(r"\1", texto)
    remid, nx_mpcid = _REMID.search(texto), _NX_MPCID.search(texto)
    if remid is None or nx_mpcid is None:
        return None
    return Cookies(remid.group(1), nx_mpcid.group(1))


def _corpo(resposta: Any) -> dict:
    try:
        corpo = resposta.json()
    except (ValueError, RecursionError):
        return {}
    return corpo if isinstance(corpo, dict) else {}


def _remid_da_resposta(resposta: Any) -> Optional[str]:
    """O ``remid`` do ``Set-Cookie``; com dois cookies de mesmo nome, o primeiro."""
    try:
        return resposta.cookies.get("remid")
    except requests.cookies.CookieConflictError:
        return next((c.value for c in resposta.cookies if c.name == "remid"), None)


def _renovar(remid: str, nx_mpcid: str) -> tuple[Acesso, str]:
    """Troca os cookies por um token; devolve-o com o ``remid`` seguinte (o mesmo, se a EA não mandou outro). Levanta ``LoginRecusado``, ``requests.RequestException`` ou ``ValueError``."""
    resposta = _pedir(
        "GET",
        TOKEN,
        headers={"User-Agent": UA, "Cookie": f"remid={remid}; _nx_mpcid={nx_mpcid}"},
    )
    corpo = _corpo(resposta)
    token = corpo.get("access_token")
    if isinstance(token, str) and token:
        return Acesso(token, vence_em(corpo.get("expires_in"))), _remid_da_resposta(resposta) or remid
    # Só `login_required` e 401 são recusa do `remid`; 403 e 429 (limite de uso) não desconectam.
    if corpo.get("error") == "login_required" or resposta.status_code == 401:
        logging.info("Conta EA: pedido recusado (%s, %s)", resposta.status_code, no_log(corpo.get("error")))
        raise LoginRecusado()
    resposta.raise_for_status()
    raise ValueError("resposta do token fora do formato")


def _identidade(acesso: str) -> tuple[str, str]:
    autorizado = {"Authorization": f"Bearer {acesso}", "User-Agent": UA}
    resposta = _pedir("GET", f"{IDENTIDADE}/pids/me", headers=autorizado)
    resposta.raise_for_status()
    try:
        pid = str(_corpo(resposta)["pid"]["pidId"])
    except (KeyError, TypeError) as erro:
        raise ValueError("resposta de pids/me fora do formato") from erro
    if not _NUMERO.fullmatch(pid):
        raise ValueError("pid fora do formato")
    resposta = _pedir(
        "GET", f"{IDENTIDADE}/pids/{pid}/personas", headers={**autorizado, "X-Expand-Results": "true"}
    )
    resposta.raise_for_status()
    try:
        persona = _corpo(resposta)["personas"]["persona"][0]
        persona_id, nome_ = str(persona["personaId"]), str(persona["displayName"])
    except (KeyError, IndexError, TypeError) as erro:
        raise ValueError("resposta de personas fora do formato") from erro
    if not _NUMERO.fullmatch(persona_id):
        raise ValueError("persona fora do formato")
    return nome_, persona_id


class _Conta(ContaDaLoja):
    loja = "EA"
    arquivo = "ea.json"
    campo = "cookies"
    recusas = (LoginRecusado,)

    def __init__(self) -> None:
        super().__init__()
        # (`remid` colado e já gasto, cookies devolvidos pela renovação): se o `conectar` falha depois de renovar, a nova tentativa com o mesmo texto parte dos cookies novos.
        self._pendente: Optional[tuple[str, Cookies]] = None

    def _aviso(self) -> str:
        return _("A conta EA foi desconectada. Entre novamente nas Preferências.")

    def _em_claro(self, sessao: _Sessao) -> dict[str, str]:
        return {"nome": sessao.nome, "persona": sessao.conta}

    def _segredo(self, sessao: _Sessao) -> str:
        return json.dumps({"remid": sessao.remid, "nx_mpcid": sessao.nx_mpcid})

    def _montar(self, dados: dict, segredo: str) -> _Sessao:
        persona_ = dados["persona"]
        # Vai no endereço do pedido, e o arquivo a guarda em claro.
        if not isinstance(persona_, str) or not _NUMERO.fullmatch(persona_):
            raise ValueError("persona fora do formato")
        cookies = json.loads(segredo)
        remid, nx_mpcid = cookies["remid"], cookies["nx_mpcid"]
        if not (isinstance(remid, str) and remid and isinstance(nx_mpcid, str) and nx_mpcid):
            raise ValueError("cookies fora do formato")
        return _Sessao(str(dados.get("nome", "")), persona_, remid=remid, nx_mpcid=nx_mpcid)

    def _renovar(self, sessao: _Sessao, forcar: bool) -> Acesso:
        acesso, remid = _renovar(sessao.remid, sessao.nx_mpcid)
        self._trocar(sessao, remid=remid)
        return acesso

    def conectar(self, texto: str) -> None:
        """Tira os cookies do texto colado, confere com a EA, guarda e conecta.

        Levanta ``LoginRecusado``, ``requests.RequestException``, ``ValueError``, ``KeyError`` ou ``OSError`` (não gravou: a conta sumiria na próxima abertura); quem chama é a janela de login, que mostra o que aconteceu.
        """
        cookies = extrair(texto)
        if cookies is None:
            raise ValueError("faltam os cookies no texto colado")
        colado = cookies.remid
        with self._trava:
            if self._pendente is not None and self._pendente[0] == colado:
                cookies = self._pendente[1]
        acesso, remid = _renovar(*cookies)
        if remid != cookies.remid:
            # O `remid` usado já não vale: se o resto falhar, o novo é o que o usuário ainda tem.
            with self._trava:
                self._pendente = (colado, Cookies(remid, cookies.nx_mpcid))
        nome_, persona_ = _identidade(acesso.valor)
        _esquecer_a_biblioteca()
        self._publicar(_Sessao(nome_, persona_, acesso, remid, cookies.nx_mpcid))
        with self._trava:
            self._pendente = None

    def sair(self) -> None:
        super().sair()
        _esquecer_a_biblioteca()


def _esquecer_a_biblioteca() -> None:
    """A biblioteca e o "sem conquistas" guardados são de uma conta só: outra conta não os herda."""
    try:
        for nome_ in (BIBLIOTECA, JOGOS):
            apagar_insistindo(shared.conquistas_cache_dir / nome_)
    except OSError as erro:
        logging.info("Conta EA: caches não apagados (%s)", type(erro).__name__)


_conta = _Conta()
carregar = _conta.carregar
conectar = _conta.conectar
conectada = _conta.conectada
nome = _conta.nome
persona = _conta.id_da_conta
sem_conexao = _conta.sem_conexao
ao_mudar = _conta.ao_mudar
autorizacao = _conta.autorizacao
gravar_pendente = _conta.gravar_pendente
sair = _conta.sair
