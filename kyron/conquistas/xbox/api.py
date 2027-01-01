"""A API do Xbox: o titleId de um jogo, o catálogo de conquistas e o progresso.

Os endpoints são os do GDK (``achievements.xboxlive.com``, contrato 2; o 4 traz também a raridade) e o ``titlehub`` que o Playnite usa (``XboxAccountClient.cs``). Uma chamada traz o catálogo e o progresso da conta: nome, descrição, ícone, raridade e, se conseguida, quando. O PFN do pacote vira titleId pelo ``MicrosoftGame.config`` do jogo ou pelo titlehub, e o resultado fica em ``xbox-titulos.json`` no cache.

Roda só em thread (faz rede e pode esperar o limitador). Dado da rede, do jogo ou do cache é não confiável: o que não serve vira log e é descartado. Nada de token nem cabeçalho ``Authorization`` vai para o log, nem a mensagem de exceção do ``requests`` (pode trazer a URL): só o tipo e o status.
"""

import logging
import re
import time
from pathlib import Path
from typing import Any, Optional
from xml.etree import ElementTree

from kyron import idioma
from kyron.conquistas import arquivos, catalogo
from kyron.conquistas.catalogo import ConquistaInfo
from kyron.conquistas.cliente_da_loja import Cliente, FalhaDeRede  # noqa: F401  (`loja.py` a reexporta)
from kyron.conquistas.contas import Leitura
from kyron.conquistas.formatos import Desbloqueio
from kyron.conquistas.saneamento import chave_valida, ler_com_teto, limpo, numero_finito, segundos_iso, url_https
from kyron.conquistas.xbox import conta

# O contrato 4: as mesmas chaves do contrato 2, mais a raridade.
CONTRATO = "4"
PREFIXO = "XBOX:"
_CONQUISTAS = "https://achievements.xboxlive.com/users/xuid({xuid})/achievements"
_TITULOS = "https://titlehub.xboxlive.com/titles/batch/decoration/detail"
_PAGINAS = 10
_SEM_XBOX_LIVE_VALE = 7 * 24 * 3600
_TAMANHO_DO_CONFIG = 1024 * 1024
# Sem o tamanho, o serviço devolve a imagem inteira (1920x1080, alguns MB), acima
# do limite de download de ícones em icones.py.
_LADO_DO_ICONE = 128
_TITULO_EM_HEX = re.compile(r"[0-9A-Fa-f]{1,8}")


# O titleId de cada pacote, no cache.
_INDICE = "xbox-titulos.json"

_cliente = Cliente("Xbox", conta)


def chave_do_catalogo(titulo: str) -> str:
    return f"xbox-{titulo}"


def _chamar(metodo: str, url: str, contrato: str, **kwargs: Any) -> Optional[Any]:
    """O JSON da resposta. ``None``: sem conta, acesso recusado ou resposta 4xx. Levanta ``FalhaDeRede``."""

    def cabecalhos(acesso: tuple[str, str]) -> dict[str, str]:
        uhs, xsts = acesso
        return {
            "Authorization": f"XBL3.0 x={uhs};{xsts}",
            "x-xbl-contract-version": contrato,
            "Accept-Language": idioma.para_loja("xbox"),
            "Accept": "application/json",
        }

    return _cliente.autorizado(metodo, url, cabecalhos, **kwargs)


def _titulo_valido(valor: Any) -> bool:
    return isinstance(valor, str) and arquivos.appid_valido(valor)


def _do_config(bases: list[Path]) -> Optional[str]:
    """O titleId do ``MicrosoftGame.config`` do jogo (hex no arquivo, decimal na API)."""
    for base in bases:
        try:
            arquivo = Path(base) / "MicrosoftGame.config"
            if not arquivo.is_file():
                continue
            raiz = ElementTree.fromstring(ler_com_teto(arquivo, _TAMANHO_DO_CONFIG))
            elemento = next(
                (e for e in raiz.iter() if isinstance(e.tag, str) and e.tag.endswith("TitleId")),
                None,
            )
            texto = (elemento.text or "").strip() if elemento is not None else ""
            if not _TITULO_EM_HEX.fullmatch(texto):
                continue
            valor = int(texto, 16)
        except (OSError, ElementTree.ParseError, ValueError, RecursionError):
            continue
        if valor > 0:
            return str(valor)
    return None


def _guardar_titulo(pfn: str, titulo: Optional[str]) -> None:
    _cliente.anotar_no_indice(_INDICE, pfn, {"titulo": titulo, "em": int(time.time())})


def titulo_local(pfn: Optional[str], bases: list[Path]) -> Optional[str]:
    """O titleId sem rede: ``MicrosoftGame.config`` e depois o cache.

    ``"123"`` é o titleId; ``""`` é "sabidamente sem Xbox Live" (cache negativo
    de 7 dias); ``None`` é "não se sabe".
    """
    do_config = _do_config(bases)
    if do_config is not None:
        return do_config
    if not isinstance(pfn, str) or not pfn:
        return None
    entrada = _cliente.ler_indice(_INDICE).get(pfn)
    if not isinstance(entrada, dict):
        return None
    titulo = entrada.get("titulo")
    if _titulo_valido(titulo):
        return titulo
    em = entrada.get("em")
    if titulo is None and numero_finito(em) and 0 <= time.time() - em < _SEM_XBOX_LIVE_VALE:
        return ""
    return None


def titulo(pfn: Optional[str], bases: list[Path]) -> Optional[str]:
    """``titulo_local`` e, sem resposta, o titlehub (que grava o cache). Levanta ``FalhaDeRede``; ``None`` também sem conta conectada."""
    achado = titulo_local(pfn, bases)
    if achado is not None or not isinstance(pfn, str) or not pfn:
        return achado
    corpo = _chamar("POST", _TITULOS, "2", json={"pfns": [pfn], "windowsPhoneProductIds": []})
    if corpo is None:
        return None
    titulos = corpo.get("titles") if isinstance(corpo, dict) else None
    if not isinstance(titulos, list):
        # Não é a resposta do titlehub: nada se sabe, nada vai para o cache.
        logging.info("Xbox: resposta do titlehub fora do formato")
        return None
    # Só vale o item do pacote pedido: o primeiro da lista pode ser de outro.
    pedido = pfn.casefold()
    do_pacote = next(
        (
            item
            for item in titulos
            if isinstance(item, dict)
            and isinstance(item.get("pfn"), str)
            and item["pfn"].casefold() == pedido
        ),
        None,
    )
    achado = do_pacote.get("titleId") if do_pacote is not None else None
    if _titulo_valido(achado):
        _guardar_titulo(pfn, achado)
        return achado
    _guardar_titulo(pfn, None)
    return ""


def _no_tamanho(url: str) -> str:
    """A URL com ``w`` e ``h`` pedidos; os demais parâmetros mantêm a ordem (os vazios caem)."""
    base, cerquilha, ancora = url.partition("#")
    base, _, consulta = base.partition("?")
    resto = [p for p in consulta.split("&") if p and p.partition("=")[0].lower() not in ("w", "h")]
    resto += [f"w={_LADO_DO_ICONE}", f"h={_LADO_DO_ICONE}"]
    return f"{base}?{'&'.join(resto)}{cerquilha}{ancora}"


def _icone(item: dict) -> str:
    assets = item.get("mediaAssets")
    for asset in assets if isinstance(assets, list) else []:
        if not isinstance(asset, dict) or asset.get("type") != "Icon":
            continue
        if url := url_https(asset.get("url")):
            return _no_tamanho(url)
    return ""


def _porcentagem(item: dict) -> Optional[float]:
    if CONTRATO != "4":
        return None
    raridade = item.get("rarity")
    valor = raridade.get("currentPercentage") if isinstance(raridade, dict) else None
    if not numero_finito(valor) or not 0 <= valor <= 100:
        return None
    return float(valor)


def _info(item: Any) -> Optional[tuple[ConquistaInfo, Optional[Desbloqueio]]]:
    if not isinstance(item, dict):
        return None
    id_, nome = item.get("id"), item.get("name")
    if not chave_valida(id_) or not isinstance(nome, str):
        return None
    chave = f"{PREFIXO}{id_}"
    info = ConquistaInfo(
        nome=chave,
        titulo=limpo(nome) or limpo(id_),
        descricao=limpo(item.get("description")) or limpo(item.get("lockedDescription")),
        icone=_icone(item),
        icone_cinza="",
        oculta=item.get("isSecret") is True,
        porcentagem=_porcentagem(item),
    )
    desbloqueio = None
    # Só `Achieved`: `unlockedOnly=true` também devolve as `InProgress`.
    if item.get("progressState") == "Achieved":
        progresso = item.get("progression")
        quando = segundos_iso(progresso.get("timeUnlocked")) if isinstance(progresso, dict) else 0
        desbloqueio = Desbloqueio(chave, quando)
    return info, desbloqueio


def _todas(titulo: str, extra: dict[str, str]) -> Optional[list[tuple[ConquistaInfo, Optional[Desbloqueio]]]]:
    xuid = conta.xuid()
    if not _titulo_valido(xuid) or not _titulo_valido(titulo):
        return None
    url = _CONQUISTAS.format(xuid=xuid)
    achadas: list[tuple[ConquistaInfo, Optional[Desbloqueio]]] = []
    continuar: Optional[str] = None
    for _pagina in range(_PAGINAS):
        params: dict[str, Any] = {"titleId": titulo, "maxItems": 1000, **extra}
        if continuar:
            params["continuationToken"] = continuar
        corpo = _chamar("GET", url, CONTRATO, params=params)
        if not isinstance(corpo, dict) or not isinstance(corpo.get("achievements"), list):
            if corpo is not None:
                logging.info("Xbox: resposta de conquistas fora do formato")
            return None
        for item in corpo["achievements"]:
            lida = _info(item)
            if lida is not None:
                achadas.append(lida)
            else:
                logging.info("Xbox: conquista com campo inválido descartada")
        paginacao = corpo.get("pagingInfo")
        continuar = paginacao.get("continuationToken") if isinstance(paginacao, dict) else None
        if not isinstance(continuar, str) or not continuar:
            break
    else:
        logging.info("Xbox: conquistas de um título cortadas em %s páginas", _PAGINAS)
    return achadas


def ler(titulo: str) -> Optional[Leitura]:
    """Catálogo e progresso da conta numa chamada; guarda o catálogo no cache. Levanta ``FalhaDeRede``; ``None``: sem conta, desconectou ou resposta inválida."""
    achadas = _todas(titulo, {})
    if achadas is None:
        return None
    cat = catalogo.guardar_da_loja(chave_do_catalogo(titulo), [info for info, _ in achadas])
    return Leitura(cat, [d for _, d in achadas if d is not None])


def desbloqueadas(titulo: str) -> Optional[list[Desbloqueio]]:
    """Só o progresso (``unlockedOnly=true``), sem tocar no cache. Levanta ``FalhaDeRede``; ``None``: sem conta, desconectou ou resposta inválida."""
    achadas = _todas(titulo, {"unlockedOnly": "true"})
    if achadas is None:
        return None
    return [d for _, d in achadas if d is not None]
