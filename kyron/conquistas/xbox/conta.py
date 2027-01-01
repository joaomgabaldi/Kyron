"""A conta Microsoft do usuário: guarda, renovação e desconexão.

É o caminho documentado pela Microsoft ("Xbox services sign-in for title websites", GDK): o login da conta Microsoft (MSA) vira um token de usuário do Xbox e este um token XSTS para ``http://xboxlive.com``; a API de conquistas recebe o par ``(uhs, xsts)``.

Só a chave de renovação é guardada, em ``contas/microsoft.json``, pelas regras de `conta_da_loja`. Nada de token, código, chave de renovação ou corpo de resposta da autenticação vai para o log: só o tipo da exceção, o status HTTP e o ``XErr`` do Xbox.
"""

import logging
import time
from dataclasses import dataclass
from typing import Any, Optional

import requests

from kyron.conquistas.conta_da_loja import MARGEM, Acesso, ContaDaLoja, Sessao
from kyron.conquistas.saneamento import no_log, segundos_iso, vence_em
from kyron.utils import download

CLIENT_ID = "6a0af9cc-6dce-49d8-a53d-bcc9130275f0"
AUTORIZAR = "https://login.microsoftonline.com/consumers/oauth2/v2.0/authorize"
TOKEN = "https://login.microsoftonline.com/consumers/oauth2/v2.0/token"
ESCOPO = "XboxLive.signin XboxLive.offline_access"
PREFIXO_DO_TICKET = "d="
_USUARIO = "https://user.auth.xboxlive.com/user/authenticate"
_XSTS = "https://xsts.auth.xboxlive.com/xsts/authorize"
SEM_PERFIL_XBOX = 2148916233
CONTA_INFANTIL = 2148916238
_TEMPO = 15
_ERROS_DE_RECUSA = frozenset({"invalid_grant", "interaction_required", "invalid_client", "unauthorized_client"})


class Recusada(Exception):
    """A Microsoft recusou a renovação: só um novo login resolve."""


class SemPerfilXbox(Exception):
    """A conta Microsoft não tem perfil Xbox."""


class ContaInfantil(Exception):
    """A conta é de menor e precisa de permissão de um responsável."""


@dataclass(repr=False)
class _Sessao(Sessao):
    """``nome`` é o gamertag, ``conta`` o XUID e ``acesso`` o par ``(uhs, xsts)``."""

    renovacao: str = ""
    msa: Optional[Acesso] = None


def _post(url: str, **kwargs: Any) -> requests.Response:
    return download.request_capped("POST", url, timeout=_TEMPO, allow_redirects=False, **kwargs)


def _corpo(resposta: Any) -> dict:
    try:
        corpo = resposta.json()
    except (ValueError, RecursionError):
        return {}
    return corpo if isinstance(corpo, dict) else {}


def _msa(dados: dict[str, str]) -> tuple[Acesso, str]:
    resposta = _post(TOKEN, data={"client_id": CLIENT_ID, "scope": ESCOPO, **dados})
    if resposta.status_code in (400, 401) and _corpo(resposta).get("error") in _ERROS_DE_RECUSA:
        raise Recusada()
    resposta.raise_for_status()
    corpo = _corpo(resposta)
    acesso = Acesso(str(corpo["access_token"]), vence_em(corpo.get("expires_in")))
    return acesso, str(corpo.get("refresh_token") or dados.get("refresh_token", ""))


def _xbox(acesso_msa: str) -> tuple[Acesso, str, str]:
    """``(acesso, xuid, gamertag)``, com o par ``(uhs, xsts)`` no acesso.

    Um 401 daqui só é recusa da conta quando o Xbox diz o motivo (``XErr``): a chave da Microsoft acabou de ser aceita."""
    cabecalho = {"x-xbl-contract-version": "1"}
    resposta = _post(
        _USUARIO,
        json={
            "RelyingParty": "http://auth.xboxlive.com",
            "TokenType": "JWT",
            "Properties": {
                "AuthMethod": "RPS",
                "SiteName": "user.auth.xboxlive.com",
                "RpsTicket": PREFIXO_DO_TICKET + acesso_msa,
            },
        },
        headers=cabecalho,
    )
    resposta.raise_for_status()
    usuario = str(_corpo(resposta)["Token"])
    resposta = _post(
        _XSTS,
        json={
            "RelyingParty": "http://xboxlive.com",
            "TokenType": "JWT",
            "Properties": {"SandboxId": "RETAIL", "UserTokens": [usuario]},
        },
        headers=cabecalho,
    )
    if resposta.status_code == 401:
        xerr = _corpo(resposta).get("XErr")
        logging.info("Conta Microsoft: XSTS recusado (XErr %s)", no_log(xerr))
        if xerr == SEM_PERFIL_XBOX:
            raise SemPerfilXbox()
        if xerr == CONTA_INFANTIL:
            raise ContaInfantil()
        if type(xerr) is int:
            raise Recusada()
    resposta.raise_for_status()
    corpo = _corpo(resposta)
    xui = corpo["DisplayClaims"]["xui"][0]
    emitido = segundos_iso(corpo.get("IssueInstant")) or time.time()
    return (
        Acesso((str(xui["uhs"]), str(corpo["Token"])), vence_em(segundos_iso(corpo.get("NotAfter")) - emitido)),
        str(xui.get("xid", "")),
        str(xui.get("gtg", "")),
    )


class _Conta(ContaDaLoja):
    loja = "Microsoft"
    arquivo = "microsoft.json"
    recusas = (Recusada, SemPerfilXbox, ContaInfantil)

    def _aviso(self) -> str:
        return _("A conta Microsoft foi desconectada. Entre novamente nas Preferências.")

    def _em_claro(self, sessao: _Sessao) -> dict[str, str]:
        return {"gamertag": sessao.nome, "xuid": sessao.conta}

    def _segredo(self, sessao: _Sessao) -> str:
        return sessao.renovacao

    def _montar(self, dados: dict, segredo: str) -> _Sessao:
        return _Sessao(str(dados.get("gamertag", "")), str(dados.get("xuid", "")), renovacao=segredo)

    def _renovar(self, sessao: _Sessao, forcar: bool) -> Acesso:
        msa = sessao.msa
        if forcar or msa is None or msa.vence - time.time() < MARGEM:
            msa, nova = _msa({"grant_type": "refresh_token", "refresh_token": sessao.renovacao})
            self._trocar(sessao, msa=msa, renovacao=nova or sessao.renovacao)
        acesso, xuid_, gamertag_ = _xbox(msa.valor)
        self._trocar(sessao, conta=xuid_, nome=gamertag_)
        return acesso

    def conectar(self, codigo: str, verificador: str, retorno: str) -> None:
        """Troca o código do login pelas chaves, guarda e conecta. Levanta ``SemPerfilXbox``, ``ContaInfantil``, ``Recusada``, ``requests.RequestException``, ``ValueError``, ``KeyError`` ou ``OSError`` (não gravou: a conta sumiria na próxima abertura); o login mostra o que aconteceu."""
        msa, renovacao = _msa(
            {
                "grant_type": "authorization_code",
                "code": codigo,
                "redirect_uri": retorno,
                "code_verifier": verificador,
            }
        )
        acesso, xuid_, gamertag_ = _xbox(msa.valor)
        self._publicar(_Sessao(gamertag_, xuid_, acesso, renovacao, msa))


_conta = _Conta()
carregar = _conta.carregar
conectar = _conta.conectar
conectada = _conta.conectada
gamertag = _conta.nome
xuid = _conta.id_da_conta
sem_conexao = _conta.sem_conexao
ao_mudar = _conta.ao_mudar
autorizacao = _conta.autorizacao
gravar_pendente = _conta.gravar_pendente
sair = _conta.sair
