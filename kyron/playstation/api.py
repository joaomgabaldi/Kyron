# api.py
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""O cliente da PSN: NPSSO → código → tokens, renovação, conta e a lista de títulos com o tempo de jogo.

Os endpoints, o client id e o par do Basic auth são os do app móvel da PlayStation, documentados pela
comunidade (psn-api); ``tools/conferir_psn.py`` confere o formato das respostas com uma conta real.

Roda só em thread. Tudo o que vem da Sony é não confiável: cada título é validado e o que não serve é
ignorado. No log vão só o tipo da exceção, o status HTTP, o nome do endpoint e o código de erro da Sony;
nunca token, NPSSO, código, ``Authorization`` nem corpo de resposta.
"""

import datetime
import json
import logging
import re
import time
import unicodedata
import urllib.parse
from dataclasses import dataclass
from typing import Any, NamedTuple

import requests

from kyron import idioma
from kyron.utils import download

CLIENT_ID = "09515159-7237-4370-9b40-3806e67c0891"
# `CLIENT_ID:ucPjka5tntB2KqsP` em base64 (segredo público do app móvel; psn-api).
_BASICO = "Basic MDk1MTUxNTktNzIzNy00MzcwLTliNDAtMzgwNmU2N2MwODkxOnVjUGprYTV0bnRCMktxc1A="
PAGINA_DO_NPSSO = "https://ca.account.sony.com/api/v1/ssocookie"
PAGINA_DE_LOGIN = "https://www.playstation.com/"
_OAUTH = "https://ca.account.sony.com/api/authz/v3/oauth"
AUTORIZAR = f"{_OAUTH}/authorize"
TOKEN = f"{_OAUTH}/token"
PERFIL = "https://us-prof.np.community.playstation.net/userProfile/v1/users/me/profile2"
TITULOS = "https://m.np.playstation.com/api/gamelist/v2/users/me/titles"
_REDIRECIONAR = "com.scee.psxandroid.scecompcall://redirect"
_ESCOPO = "psn:mobile.v2.core psn:clientapp"
_TEMPO = 15
_TAMANHO_MAXIMO_COLADO = 64 * 1024
_POR_PAGINA = 200
_MAXIMO_DE_PAGINAS = 50
_NOME_MAXIMO = 300
_URL_MAXIMA = 2048
_DURACAO_MAXIMA = 100 * 365 * 86400
# Ano 3000, como em `session_log`: além disso o fromtimestamp do Windows recusa.
INSTANTE_MAXIMO = 32503680000
_PLATAFORMAS = {"ps4_game": "ps4", "ps5_native_game": "ps5"}
_NPSSO = re.compile(r"[A-Za-z0-9]{16,256}")
_TITLE_ID = re.compile(r"[A-Za-z0-9_]{1,32}")
_CONJUNTO = re.compile(r"NPWR[0-9]{5}_[0-9]{2}")  # o `npCommunicationId`: um conjunto de troféus
_ACCOUNT_ID = re.compile(r"[0-9]{1,32}")
# Até 9 dígitos por parte: nada de número gigante virando segundos.
_DURACAO = re.compile(r"P(?:(\d{1,9})D)?(?:T(?:(\d{1,9})H)?(?:(\d{1,9})M)?(?:(\d{1,9})(?:\.\d{1,9})?S)?)?")
_SEGURO_NO_LOG = re.compile(r"[^A-Za-z0-9_.:-]")


class NpssoRecusado(Exception):
    """A Sony recusou o NPSSO (vencido ou errado) ou o código que veio dele: só um novo NPSSO resolve."""


class RenovacaoRecusada(Exception):
    """A Sony recusou a chave de renovação: só um novo login resolve."""


class Tokens(NamedTuple):
    acesso: str
    renovacao: str
    vence: float
    renovacao_vence: float

    def __repr__(self) -> str:
        # Um token num traceback ou num log por engano não aparece.
        return f"Tokens(acesso=***, renovacao=***, vence={self.vence!r}, renovacao_vence={self.renovacao_vence!r})"


@dataclass(frozen=True)
class Titulo:
    title_id: str
    nome: str
    plataforma: str  # "ps4" | "ps5"
    imagem: str
    vezes: int
    primeira: int | None
    ultima: int | None
    segundos: int


def _pedir(endpoint: str, metodo: str, url: str, **kwargs: Any) -> requests.Response:
    """O único ponto de rede. ``endpoint`` é o nome curto que vai para o log."""
    try:
        return download.request_capped(metodo, url, timeout=_TEMPO, **kwargs)
    except requests.RequestException as erro:
        logging.info("PSN: %s falhou (%s)", endpoint, type(erro).__name__)
        raise


def _no_log(valor: Any) -> str:
    """Um valor da Sony pronto para o log: sem quebra de linha nem caractere estranho, com teto."""
    return _SEGURO_NO_LOG.sub("?", str(valor))[:120]


def _corpo(resposta: Any) -> Any:
    try:
        return resposta.json()
    except (ValueError, RecursionError):
        return None


def _codigo_da_sony(corpo: Any) -> Any:
    """O código de erro da Sony: ``error_code`` no OAuth, ``error.code`` nas APIs de dados."""
    if not isinstance(corpo, dict):
        return None
    erro = corpo.get("error")
    if isinstance(erro, dict):
        return erro.get("code")
    return corpo.get("error_code", erro)


def _falhou(endpoint: str, status: Any, codigo: Any) -> None:
    logging.info("PSN: %s recusado (HTTP %s, código %s)", endpoint, _no_log(status), _no_log(codigo))


def _conferir(endpoint: str, resposta: requests.Response) -> Any:
    """O corpo de uma resposta 2xx; senão loga e levanta ``requests.HTTPError``."""
    if resposta.status_code >= 400:
        _falhou(endpoint, resposta.status_code, _codigo_da_sony(_corpo(resposta)))
        resposta.raise_for_status()
    return _corpo(resposta)


def extrair_npsso(texto: Any) -> str | None:
    """O NPSSO no texto colado: o JSON da página da Sony (``{"npsso": "…"}``) ou o valor sozinho (com ou sem aspas)."""
    if not isinstance(texto, str) or len(texto) > _TAMANHO_MAXIMO_COLADO:
        return None
    texto = texto.strip()
    if texto.startswith("{"):
        try:
            texto = json.loads(texto).get("npsso")
        except (ValueError, RecursionError, AttributeError):
            return None
        if not isinstance(texto, str):
            return None
    texto = texto.strip().strip("\"'")
    # Vai para o cabeçalho `Cookie`: só letras e números.
    return texto if _NPSSO.fullmatch(texto) else None


def duracao_iso(texto: str) -> int:
    """Os segundos de uma duração ISO 8601 da PSN (``PT228H56M33S``, ``P1DT2H``). Levanta ``ValueError``."""
    achado = _DURACAO.fullmatch(texto) if isinstance(texto, str) else None
    if achado is None or not any(achado.groups()) or texto.endswith("T"):
        raise ValueError("duração fora do formato")
    dias, horas, minutos, segundos = (int(parte or 0) for parte in achado.groups())
    total = ((dias * 24 + horas) * 60 + minutos) * 60 + segundos
    if total > _DURACAO_MAXIMA:
        raise ValueError("duração implausível")
    return total


def _instante(texto: Any) -> int | None:
    """O instante de uma data da Sony; ``None`` fora do formato ou do calendário que o Windows converte."""
    if not isinstance(texto, str) or len(texto) > 40:
        return None
    try:
        data = datetime.datetime.fromisoformat(texto)
    except ValueError:
        return None
    if data.tzinfo is None:
        data = data.replace(tzinfo=datetime.timezone.utc)
    try:
        instante = int(data.timestamp())
    except (OverflowError, OSError, ValueError):
        return None
    return instante if 0 <= instante < INSTANTE_MAXIMO else None


def _invisivel(caractere: str) -> bool:
    """Controle (Cc) ou formatação, como os de direção do texto (Cf)."""
    return unicodedata.category(caractere) in ("Cc", "Cf")


def _limpo(valor: Any) -> str:
    """O texto sem caracteres de controle nem de formatação, inclusive no meio; ``""`` se não for texto."""
    if not isinstance(valor, str):
        return ""
    return "".join(caractere for caractere in valor if not _invisivel(caractere)).strip()


def _nome(bruto: dict) -> str:
    """O ``localizedName`` (no idioma do app, pelo ``Accept-Language``) ou, sem ele, o ``name``."""
    return (_limpo(bruto.get("localizedName")) or _limpo(bruto.get("name")))[:_NOME_MAXIMO]


def _url(valor: Any) -> str:
    """A URL, se for https, com teto, sem espaço nem controle; senão ``""``."""
    if (
        isinstance(valor, str)
        and len(valor) <= _URL_MAXIMA
        and valor.startswith("https://")
        and not any(caractere.isspace() or _invisivel(caractere) for caractere in valor)
    ):
        return valor
    return ""


def _imagem(bruto: dict) -> str:
    """A ``localizedImageUrl`` ou, se ela não servir, a ``imageUrl``."""
    return _url(bruto.get("localizedImageUrl")) or _url(bruto.get("imageUrl"))


def ler_titulo(bruto: Any) -> Titulo | None:
    """Um título da resposta da PSN, validado; ``None`` se faltar o essencial (id, nome, plataforma, duração)."""
    if not isinstance(bruto, dict):
        return None
    title_id = bruto.get("titleId")
    plataforma = _PLATAFORMAS.get(bruto.get("category")) if isinstance(bruto.get("category"), str) else None
    nome = _nome(bruto)
    if not isinstance(title_id, str) or not _TITLE_ID.fullmatch(title_id) or plataforma is None or not nome:
        return None
    try:
        segundos = duracao_iso(bruto.get("playDuration"))
    except ValueError:
        return None
    vezes = bruto.get("playCount")
    return Titulo(
        title_id=title_id,
        nome=nome,
        plataforma=plataforma,
        imagem=_imagem(bruto),
        vezes=vezes if type(vezes) is int and vezes >= 0 else 0,
        primeira=_instante(bruto.get("firstPlayedDateTime")),
        ultima=_instante(bruto.get("lastPlayedDateTime")),
        segundos=segundos,
    )


def codigo_do_npsso(npsso: str) -> str:
    """Troca o NPSSO por um código de autorização (vem no ``Location`` do 302). Levanta ``NpssoRecusado``."""
    resposta = _pedir(
        "authorize",
        "GET",
        AUTORIZAR,
        params={
            "access_type": "offline",
            "client_id": CLIENT_ID,
            "redirect_uri": _REDIRECIONAR,
            "response_type": "code",
            "scope": _ESCOPO,
        },
        cookies={"npsso": npsso},
        allow_redirects=False,
    )
    consulta = urllib.parse.parse_qs(urllib.parse.urlsplit(resposta.headers.get("Location", "")).query)
    codigo = consulta.get("code", [""])[0]
    if codigo:
        return codigo
    _falhou(
        "authorize",
        resposta.status_code,
        consulta.get("error_code", consulta.get("error", [None]))[0] or _codigo_da_sony(_corpo(resposta)),
    )
    raise NpssoRecusado()


def _tokens(endpoint: str, dados: dict[str, str], recusa: type[Exception]) -> Tokens:
    resposta = _pedir(
        endpoint,
        "POST",
        TOKEN,
        data={**dados, "token_format": "jwt"},
        headers={"Authorization": _BASICO, "Content-Type": "application/x-www-form-urlencoded"},
    )
    if resposta.status_code in (400, 401):
        _falhou(endpoint, resposta.status_code, _codigo_da_sony(_corpo(resposta)))
        raise recusa()
    corpo = _conferir(endpoint, resposta)
    if not isinstance(corpo, dict):
        raise ValueError("resposta do token fora do formato")
    acesso, renovacao = corpo.get("access_token"), corpo.get("refresh_token")
    vence, renovacao_vence = corpo.get("expires_in"), corpo.get("refresh_token_expires_in")
    if not isinstance(acesso, str) or not isinstance(renovacao, str) or not acesso or not renovacao:
        raise ValueError("resposta do token fora do formato")
    if type(vence) is not int or type(renovacao_vence) is not int:
        raise ValueError("resposta do token sem validade")
    agora = time.time()
    return Tokens(acesso, renovacao, agora + vence, agora + renovacao_vence)


def tokens_do_codigo(codigo: str) -> Tokens:
    """Levanta ``NpssoRecusado``, ``requests.RequestException`` ou ``ValueError``."""
    return _tokens(
        "token",
        {"code": codigo, "redirect_uri": _REDIRECIONAR, "grant_type": "authorization_code"},
        NpssoRecusado,
    )


def renovar(renovacao: str) -> Tokens:
    """Levanta ``RenovacaoRecusada``, ``requests.RequestException`` ou ``ValueError``."""
    return _tokens(
        "token (renovação)",
        {"refresh_token": renovacao, "grant_type": "refresh_token", "scope": _ESCOPO},
        RenovacaoRecusada,
    )


def _cabecalhos(acesso: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {acesso}", "Accept-Language": idioma.para_loja("playstation")}


def id_e_nome(acesso: str) -> tuple[str, str]:
    """O id da conta e o Online ID. Levanta ``requests.RequestException`` ou ``ValueError``."""
    corpo = _conferir(
        "profile2",
        _pedir("profile2", "GET", PERFIL, params={"fields": "accountId,onlineId"}, headers=_cabecalhos(acesso)),
    )
    perfil = corpo.get("profile") if isinstance(corpo, dict) else None
    conta = perfil.get("accountId") if isinstance(perfil, dict) else None
    nome = _limpo(perfil.get("onlineId") if isinstance(perfil, dict) else None)[:64]
    if not isinstance(conta, str) or not _ACCOUNT_ID.fullmatch(conta):
        raise ValueError("perfil sem id da conta")
    if not nome:
        raise ValueError("perfil sem Online ID")
    return conta, nome


def _pagina(acesso: str, offset: int) -> dict:
    """Uma página crua de títulos. Levanta ``requests.RequestException`` ou, sem a lista de títulos, ``ValueError``."""
    corpo = _conferir(
        "gamelist",
        _pedir(
            "gamelist",
            "GET",
            TITULOS,
            params={"categories": ",".join(_PLATAFORMAS), "limit": _POR_PAGINA, "offset": offset},
            headers=_cabecalhos(acesso),
        ),
    )
    if not isinstance(corpo, dict) or not isinstance(corpo.get("titles"), list):
        # Aceita como o fim da lista, os títulos que faltaram entrariam na sincronização seguinte como jogados hoje.
        raise ValueError("página de títulos fora do formato")
    return corpo


def listar_titulos(acesso: str) -> list[Titulo]:
    """Todos os títulos de PS4 e PS5 da conta, página a página até o fim. Levanta ``requests.RequestException`` ou ``ValueError``."""
    titulos: list[Titulo] = []
    offset = 0
    for _ in range(_MAXIMO_DE_PAGINAS):
        pagina = _pagina(acesso, offset)
        titulos.extend(titulo for titulo in map(ler_titulo, pagina["titles"]) if titulo is not None)
        proximo = pagina.get("nextOffset")
        # Só segue se o offset avança: uma resposta que repete a página não prende o laço.
        if type(proximo) is not int or proximo <= offset:
            break
        offset = proximo
    else:
        logging.info("PSN: gamelist parou no teto de %s páginas", _MAXIMO_DE_PAGINAS)
    return titulos
