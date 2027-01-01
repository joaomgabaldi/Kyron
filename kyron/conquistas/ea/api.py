"""A API da EA: biblioteca e conjunto de conquistas (Juno), catálogo e progresso (API antiga).

- A Juno (``service-aggregation-layer.juno.ea.com``, GraphQL) dá o ``psd`` da conta, a biblioteca (título → ofertas) e, por oferta, o id do conjunto de conquistas.
- A API antiga (``achievements.gameservices.ea.com``) devolve num pedido só o catálogo e o progresso do conjunto, em português.

Roda só em thread (faz rede e pode esperar o limitador). Dado da rede ou do cache é não confiável; nada de token, persona, psd, consulta, corpo ou título vai para o log, só o tipo da exceção e o status.
"""

import logging
import re
import threading
import time
from dataclasses import replace
from typing import Any, Optional

from kyron import idioma
from kyron.conquistas import catalogo
from kyron.conquistas.catalogo import ConquistaInfo
from kyron.conquistas.cliente_da_loja import Cliente, FalhaDeRede  # noqa: F401  (`loja.py` a reexporta)
from kyron.conquistas.contas import Leitura
from kyron.conquistas.ea import conta
from kyron.conquistas.ea.jogo import normalizar
from kyron.conquistas.formatos import Desbloqueio
from kyron.conquistas.saneamento import chave_valida, codifica, limpo, numero_finito, url_https

PREFIXO = "EA:"
JUNO = "https://service-aggregation-layer.juno.ea.com/graphql"
ANTIGA = "https://achievements.gameservices.ea.com/achievements/personas"
_PSD = "query { me { player { psd } } }"
# Os títulos da biblioteca só identificam o jogo (nunca aparecem): o idioma é fixo, igual em qualquer idioma do app.
_BIBLIOTECA = (
    'query { me { ownedGameProducts(locale: "pt-BR", entitlementEnabled: true, storefronts: [EA], '
    "platforms: [PC], type: [DIGITAL_FULL_GAME, PACKAGED_FULL_GAME], paging: {limit: 9999}) "
    "{ items { originOfferId product { id name gameSlug } } } } }"
)


def _conjunto() -> str:
    """Oferta e psd vão como variáveis, nunca dentro do texto; o idioma, só da tabela fixa de `idioma`."""
    locale = idioma.para_loja("ea")
    assert locale in ("pt-BR", "en-US")
    return (
        "query ($o: String!, $p: String!) { achievements(offerId: $o, playerPsd: $p, "
        f'showHidden: true, locale: "{locale}") {{ id }} }}'
    )


_UM_DIA = 24 * 3600
_DESDE_1971 = 365 * 2 * 24 * 3600
_ID = re.compile(r"[0-9A-Za-z_-]{1,64}")


# (token com que foi pedido, psd): esquecido quando o token muda.
_psd: Optional[tuple[str, str]] = None
_trava_do_psd = threading.Lock()

# 403 também: é como a API antiga recusa um token vencido.
_cliente = Cliente("EA", conta, frozenset({401, 403}))


def conjunto_valido(valor: Any) -> bool:
    return isinstance(valor, str) and _ID.fullmatch(valor) is not None


def chave_do_catalogo(conjunto: str) -> str:
    return f"ea-{conjunto}"


def _caminho(dados: Any, *chaves: str) -> Any:
    for chave in chaves:
        if not isinstance(dados, dict):
            return None
        dados = dados.get(chave)
    return dados


def _juno(consulta: str, variaveis: Optional[dict[str, str]] = None) -> Optional[dict]:
    """O ``data`` de uma consulta GraphQL; ``None`` = sem conta, recusa, ``errors`` ou fora do formato."""
    corpo = {"query": consulta}
    if variaveis:
        corpo["variables"] = variaveis
    resposta = _cliente.autorizado(
        "POST", JUNO, lambda token: {"Authorization": f"Bearer {token}", "User-Agent": conta.UA}, json=corpo
    )
    if resposta is None:
        return None
    if not isinstance(resposta, dict) or resposta.get("errors"):
        # Nunca a mensagem: ela pode repetir as variáveis.
        logging.info("EA: a consulta voltou com erro ou fora do formato")
        return None
    dados = resposta.get("data")
    return dados if isinstance(dados, dict) else None


def _psd_da_conta() -> Optional[str]:
    global _psd  # pylint: disable=global-statement
    token = conta.autorizacao()
    if token is None:
        # Sem token: deixa o pedido seguinte dizer se é sem conta ou falha de rede.
        return _psd_novo()
    with _trava_do_psd:
        if _psd is not None and _psd[0] == token:
            return _psd[1]
    valor = _psd_novo()
    if valor is not None:
        with _trava_do_psd:
            _psd = (token, valor)
    return valor


def _psd_novo() -> Optional[str]:
    valor = _caminho(_juno(_PSD), "me", "player", "psd")
    if not isinstance(valor, str) or not valor or not codifica(valor):
        if valor is not None:
            logging.info("EA: psd fora do formato")
        return None
    return valor


def conjunto_da_oferta(oferta: str) -> Optional[str]:
    """O id do conjunto de conquistas da oferta; ``""`` = oferta sem conquistas;
    ``None`` = sem conta ou resposta inválida. Levanta ``FalhaDeRede``."""
    if not isinstance(oferta, str) or not oferta or not codifica(oferta):
        return None
    psd = _psd_da_conta()
    if psd is None:
        return None
    dados = _juno(_conjunto(), {"o": oferta, "p": psd})
    lista = dados.get("achievements") if dados is not None else None
    if not isinstance(lista, list):
        if dados is not None:
            logging.info("EA: conjunto fora do formato")
        return None
    for item in lista:
        identificador = item.get("id") if isinstance(item, dict) else None
        if conjunto_valido(identificador):
            return identificador
    return ""


def _oferta_valida(oferta: Any) -> bool:
    return isinstance(oferta, str) and 0 < len(oferta) <= 256 and codifica(oferta)


def _ler_biblioteca() -> tuple[dict[str, list[str]], float]:
    """``(título normalizado → ofertas, quando foi buscada)``; ilegível = vazia e velha."""
    dados = _cliente.ler_indice(conta.BIBLIOTECA)
    titulos, em = dados.get("titulos"), dados.get("em")
    if not isinstance(titulos, dict):
        return {}, 0.0
    limpos = {
        k: v for k, v in titulos.items()
        if isinstance(k, str) and isinstance(v, list) and all(_oferta_valida(o) for o in v)
    }
    return limpos, float(em) if numero_finito(em) else 0.0


def _buscar_biblioteca() -> Optional[dict[str, list[str]]]:
    """A biblioteca da conta. Levanta ``FalhaDeRede``; ``None`` = sem conta ou fora do formato."""
    itens = _caminho(_juno(_BIBLIOTECA), "me", "ownedGameProducts", "items")
    if not isinstance(itens, list):
        if itens is not None:
            logging.info("EA: biblioteca fora do formato")
        return None
    titulos: dict[str, list[str]] = {}
    for item in itens:
        oferta = item.get("originOfferId") if isinstance(item, dict) else None
        nome = _caminho(item, "product", "name")
        if not _oferta_valida(oferta) or not isinstance(nome, str):
            continue
        chave = normalizar(nome)
        ofertas_ = titulos.setdefault(chave, []) if chave else []
        if oferta not in ofertas_:
            ofertas_.append(oferta)
    _cliente.gravar_indice(conta.BIBLIOTECA, {"titulos": titulos, "em": int(time.time())})
    return titulos


def ofertas(titulo: str) -> Optional[list[str]]:
    """As ofertas da biblioteca com esse título (já normalizado), em ordem. ``[]`` = fora da
    biblioteca; ``None`` = sem conta ou resposta inválida. Só busca de novo se o jogo faltar e
    o cache tiver mais de um dia. Levanta ``FalhaDeRede``."""
    titulos, em = _ler_biblioteca()
    if titulo in titulos:
        return titulos[titulo]
    if 0 <= time.time() - em < _UM_DIA:
        return []
    novos = _buscar_biblioteca()
    if novos is None:
        return None
    return novos.get(titulo, [])


def conjunto_guardado(pasta: str) -> Optional[str]:
    """O conjunto guardado para a pasta do jogo; ``""`` = sem conquistas (vale um dia);
    ``None`` = não se sabe."""
    item = _cliente.ler_indice(conta.JOGOS).get(pasta)
    if not isinstance(item, dict):
        return None
    conjunto, em = item.get("conjunto"), item.get("em")
    if conjunto == "":
        return "" if numero_finito(em) and 0 <= time.time() - em < _UM_DIA else None
    return conjunto if conjunto_valido(conjunto) else None


def guardar_conjunto(pasta: str, conjunto: str) -> None:
    if conjunto != "" and not conjunto_valido(conjunto):
        return
    _cliente.anotar_no_indice(conta.JOGOS, pasta, {"conjunto": conjunto, "em": int(time.time())})


def _porcentagem(valor: Any) -> Optional[float]:
    if not isinstance(valor, str):
        return None
    try:
        numero = float(valor)
    except ValueError:
        return None
    return numero if numero_finito(numero) and 0 <= numero <= 100 else None


def _icone(icones: Any) -> str:
    return url_https(icones.get("208")) if isinstance(icones, dict) else ""


def _quando(valor: Any) -> int:
    if isinstance(valor, bool) or not isinstance(valor, int):
        return 0
    return valor if _DESDE_1971 <= valor < 2**63 else 0


def _conquista(chave: Any, item: Any) -> Optional[tuple[ConquistaInfo, Optional[Desbloqueio]]]:
    if not chave_valida(chave) or not isinstance(item, dict):
        return None
    nome, desc = item.get("name"), item.get("desc")
    feita, oculta = item.get("complete"), item.get("hidden")
    if not (isinstance(nome, str) and isinstance(desc, str) and isinstance(feita, bool) and isinstance(oculta, bool)):
        return None
    if oculta and not feita:
        titulo, descricao = _("Conquista Escondida"), ""
    else:
        titulo, descricao = limpo(nome) or limpo(chave), limpo(desc)
    info = ConquistaInfo(
        nome=f"{PREFIXO}{chave}",
        titulo=titulo,
        descricao=descricao,
        icone=_icone(item.get("icons")),
        icone_cinza="",
        oculta=oculta,
        porcentagem=_porcentagem(item.get("achievedPercentage")),
    )
    # Na bloqueada o `u` é ignorado: a EA põe a hora da consulta.
    return info, Desbloqueio(info.nome, _quando(item.get("u"))) if feita else None


def _antiga(conjunto: str) -> Optional[tuple[list[ConquistaInfo], list[Desbloqueio]]]:
    persona = conta.persona()
    if not conjunto_valido(conjunto) or not persona:
        return None
    corpo = _cliente.autorizado(
        "GET", f"{ANTIGA}/{persona}/{conjunto}/all",
        lambda token: {
            "AuthToken": token, "X-Api-Version": "2", "X-Application-Key": "Origin", "User-Agent": conta.UA,
        },
        params={"lang": idioma.para_loja("ea_lang"), "metadata": "true", "fullset": "true"},
    )
    itens = corpo.get("achievements") if isinstance(corpo, dict) else None
    if not isinstance(itens, dict):
        if corpo is not None:
            logging.info("EA: conjunto de conquistas fora do formato")
        return None
    infos, feitas = [], []
    for chave, item in itens.items():
        lida = _conquista(chave, item)
        if lida is None:
            logging.info("EA: conquista com campo inválido descartada")
            continue
        infos.append(lida[0])
        if lida[1] is not None:
            feitas.append(lida[1])
    if not any(i.porcentagem for i in infos):
        # A EA não calcula raridade de alguns jogos (Battlefield 6): tudo vem
        # "0.00", e mostrar 0,0% em todas as conquistas seria enganoso.
        infos = [replace(i, porcentagem=None) for i in infos]
    return infos, feitas


def ler(conjunto: str) -> Optional[Leitura]:
    """Catálogo e progresso da conta; guarda o catálogo no cache. Levanta ``FalhaDeRede``; ``None``: sem conta, acesso recusado, conjunto ou resposta inválidos."""
    lido = _antiga(conjunto)
    if lido is None:
        return None
    infos, feitas = lido
    return Leitura(catalogo.guardar_da_loja(chave_do_catalogo(conjunto), infos), feitas)


def desbloqueadas(conjunto: str) -> Optional[list[Desbloqueio]]:
    lido = _antiga(conjunto)
    return None if lido is None else lido[1]
