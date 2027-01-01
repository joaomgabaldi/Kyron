# trofeus.py
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""Os troféus da PSN, no sistema de conquistas do app: catálogo no cache dele, desbloqueados no histórico do jogo.

São um extra da sincronização: nenhuma falha daqui chega ao tempo de jogo, aos jogos ou às capas, e o que já foi guardado
nunca é apagado (o histórico só soma). Cada título leva até três pedidos: o conjunto dele (``npCommunicationId``), o
catálogo e os desbloqueados, que também trazem a raridade. Só se pergunta por quem mudou desde a última leitura, anotada em
``playstation.json`` a cada `_LOTE` títulos e no fim: uma leitura interrompida continua quase de onde parou.

Roda na thread da sincronização; a store e o histórico, só na principal. O que vem da Sony é validado campo a campo.
"""

import logging
import threading
import time
from concurrent.futures import Future
from typing import Any, Callable

import requests

from kyron import shared
from kyron.conquistas import catalogo, fontes, historico
from kyron.conquistas.catalogo import Catalogo, ConquistaInfo
from kyron.conquistas.fontes import Fonte
from kyron.conquistas.formatos import Desbloqueio
from kyron.conquistas.saneamento import limpo, url_https
from kyron.playstation import api, biblioteca, conta, dados
from kyron.playstation.api import Titulo
from kyron.utils.thread_principal import na_thread_principal

_BASE = "https://m.np.playstation.com/api/trophy/v1"
_TIPOS = {"bronze": "bronze", "silver": "prata", "gold": "ouro", "platinum": "platina"}
_ID_MAXIMO = 9999
_DIA = 86400
_SEMANA = 7 * _DIA
_PAUSA = 0.5  # entre um título e outro
_LOTE = 20  # títulos lidos entre uma gravação e outra: cada uma regrava o arquivo inteiro
_FALHAS_SEGUIDAS = 3  # daí em diante o problema é do serviço, não do título

# Uma leitura por vez: a de uma conta recém-trocada espera a anterior, que para no título seguinte.
_trava = threading.Lock()
# Os títulos que falharam desde a abertura do app, da falha mais antiga à mais recente: vão para o fim nessa ordem, para os
# que sempre falham não prenderem os outros a cada leitura.
_falharam: dict[str, None] = {}


# --- a leitura das respostas -------------------------------------------------------------------------


def _trofeus(corpo: Any, conjunto: str) -> list[tuple[str, dict]]:
    """``(nome, troféu)`` de cada um com id válido. O nome leva o conjunto: os ids recomeçam do zero em cada um."""
    lista = corpo.get("trophies") if isinstance(corpo, dict) else None
    return [
        (f"{conjunto}:{bruto['trophyId']}", bruto)
        for bruto in (lista if isinstance(lista, list) else ())
        if isinstance(bruto, dict) and type(bruto.get("trophyId")) is int and 0 <= bruto["trophyId"] <= _ID_MAXIMO
    ]


def ler_catalogo(corpo: Any, conjunto: str) -> list[ConquistaInfo]:
    """Os troféus do conjunto, sem a raridade (que só vem com os desbloqueados)."""
    infos = {}
    for nome, bruto in _trofeus(corpo, conjunto):
        titulo, tipo = limpo(bruto.get("trophyName")), bruto.get("trophyType")
        if not titulo or not isinstance(tipo, str) or tipo not in _TIPOS:
            continue
        infos[nome] = ConquistaInfo(
            nome=nome,
            titulo=titulo,
            descricao=limpo(bruto.get("trophyDetail")),
            icone=url_https(bruto.get("trophyIconUrl")),
            icone_cinza="",
            oculta=bruto.get("trophyHidden") is True,
            tipo=_TIPOS[tipo],
        )
    return list(infos.values())


def ler_desbloqueados(corpo: Any, conjunto: str) -> list[Desbloqueio]:
    """Os ganhos; sem uma data válida da Sony, ficam sem data (0)."""
    return [
        Desbloqueio(nome, max(api._instante(bruto.get("earnedDateTime")) or 0, 0))  # noqa: SLF001
        for nome, bruto in _trofeus(corpo, conjunto)
        if bruto.get("earned") is True
    ]


def ler_raridades(corpo: Any, conjunto: str) -> dict[str, float]:
    raridades = {}
    for nome, bruto in _trofeus(corpo, conjunto):
        try:
            valor = float(bruto["trophyEarnedRate"]) if isinstance(bruto.get("trophyEarnedRate"), str) else -1.0
        except ValueError:
            continue
        if 0 <= valor <= 100:  # nem "nan" nem "inf" passam
            raridades[nome] = valor
    return raridades


# --- os pedidos --------------------------------------------------------------------------------------


def _pedir(acesso: str, nome: str, caminho: str, lista: str, params: dict[str, str]) -> dict:
    """O corpo, que tem de trazer a ``lista``. Levanta ``requests.RequestException`` ou ``ValueError``."""
    # pylint: disable=protected-access
    endpoint = f"trophy ({nome})"
    resposta = api._pedir(endpoint, "GET", f"{_BASE}/{caminho}", params=params, headers=api._cabecalhos(acesso))  # noqa: SLF001
    corpo = api._conferir(endpoint, resposta)  # noqa: SLF001
    if not isinstance(corpo, dict) or not isinstance(corpo.get(lista), list):
        raise ValueError("resposta de troféus fora do formato")
    return corpo


def _conjunto(acesso: str, title_id: str, conhecido: str) -> dict | None:
    """O conjunto de troféus do título (o já conhecido, se ainda vier; senão o primeiro); ``None`` se ele não tem."""
    titulos = _pedir(acesso, "conjunto", "users/me/titles/trophyTitles", "titles", {"npTitleIds": title_id})["titles"]
    brutos = []
    if titulos:
        brutos = titulos[0].get("trophyTitles") if isinstance(titulos[0], dict) else None
        if not isinstance(brutos, list):
            raise ValueError("título sem a lista de conjuntos")
    validos = [
        bruto
        for bruto in brutos
        if isinstance(bruto, dict)
        and isinstance(bruto.get("npCommunicationId"), str)
        and api._CONJUNTO.fullmatch(bruto["npCommunicationId"])  # noqa: SLF001
    ]
    if not validos:
        if brutos or conhecido:
            raise ValueError("nenhum conjunto válido")
        return None
    # shortcut: um conjunto por título (o histórico guarda uma fonte por jogo), rever se uma coletânea vier com vários.
    return next((bruto for bruto in validos if bruto["npCommunicationId"] == conhecido), validos[0])


def _definidos(bruto: dict) -> int | None:
    """Quantos troféus o conjunto tem, por ``definedTrophies``; ``None`` se fora do formato."""
    por_tipo = bruto.get("definedTrophies")
    valores = [por_tipo.get(tipo) for tipo in _TIPOS] if isinstance(por_tipo, dict) else [None]
    return sum(valores) if all(type(valor) is int and valor >= 0 for valor in valores) else None


# --- a atualização -----------------------------------------------------------------------------------


def _na_principal(funcao: Callable[..., Any], *args: Any) -> Any:
    """Roda na thread principal e espera o resultado (ou a exceção)."""
    resposta: Future = Future()

    def rodar() -> None:
        try:
            resposta.set_result(funcao(*args))
        except Exception as erro:  # pylint: disable=broad-exception-caught
            resposta.set_exception(erro)

    na_thread_principal(rodar)
    return resposta.result()


def _na_biblioteca(title_id: str) -> bool:
    jogo = shared.store.get(biblioteca.id_do_jogo(title_id))
    return jogo is not None and not jogo.blacklisted and (not jogo.removed or jogo.zerado)


def _da_biblioteca(titulos: list[Titulo]) -> list[Titulo]:
    return [titulo for titulo in titulos if _na_biblioteca(titulo.title_id)]


def _guardado(title_id: str, conjunto: str, conta_id: str) -> Catalogo | None:
    """O catálogo no idioma atual, se o app ainda tem o que leu desta conta; ``None`` se é preciso buscar de novo."""
    fonte, game_id = Fonte(fontes.PLAYSTATION, conjunto), biblioteca.id_do_jogo(title_id)
    # O jogo pode ter sido excluído e voltado por outra conta.
    if historico.fonte(game_id) != fonte.texto or historico.conta(game_id) != conta_id:
        return None
    return catalogo.em_cache(fontes.chave_do_catalogo(fonte))


def _falta(titulo: Titulo, anterior: dict[str, Any] | None, agora: int, conta_id: str) -> bool:
    """Se é preciso perguntar à Sony por este título."""
    if anterior is None or anterior["ultima"] != titulo.ultima:
        return True
    # O console pode mandar o troféu depois do tempo de jogo: quem foi jogado há pouco é perguntado de novo.
    if anterior["conferido_em"] < (titulo.ultima or 0) + _DIA:
        return True
    if anterior["conjunto"]:
        return _guardado(titulo.title_id, anterior["conjunto"], conta_id) is None
    return agora - anterior["conferido_em"] >= _SEMANA


def _gravar(conta_id: str, title_id: str, fonte: Fonte, desbloqueados: list[Desbloqueio]) -> bool:
    """Na thread principal: a conta e o jogo podem ter saído durante a busca."""
    if conta.id_da_conta() != conta_id or not _na_biblioteca(title_id):
        return False
    game_id = biblioteca.id_do_jogo(title_id)
    historico.registrar(game_id, desbloqueados, fonte=fonte.texto, conta=conta_id)
    if shared.conquistas is not None:
        shared.conquistas.mudou(game_id)
    return historico.fonte(game_id) == fonte.texto and historico.contem(game_id, desbloqueados)


def _ler(acesso: str, titulo: Titulo, anterior: dict[str, Any] | None, conta_id: str) -> dict[str, Any] | None:
    """Busca e guarda os troféus do título; devolve o que anotar da leitura, ou ``None`` se eles não foram gravados."""
    agora = int(time.time())
    conhecido = anterior["conjunto"] if anterior else ""
    bruto = _conjunto(acesso, titulo.title_id, conhecido)
    if bruto is None:
        return {"ultima": titulo.ultima, "conferido_em": agora, "conjunto": "", "atualizado": None}
    conjunto, atualizado = bruto["npCommunicationId"], api._instante(bruto.get("lastUpdatedDateTime"))  # noqa: SLF001
    leitura = {"ultima": titulo.ultima, "conferido_em": agora, "conjunto": conjunto, "atualizado": atualizado}
    # Só na conferência de quem foi jogado há pouco: jogado de novo, o conjunto pode ter crescido sem mudar o `atualizado`.
    if (
        conjunto == conhecido
        and anterior["ultima"] == titulo.ultima
        and atualizado is not None
        and atualizado == anterior["atualizado"]
        and (guardado := _guardado(titulo.title_id, conjunto, conta_id)) is not None
        and _definidos(bruto) in (None, len(guardado.conquistas))
    ):
        return leitura
    # Os do PS4 só respondem com o serviço deles.
    servico = {"npServiceName": "trophy"} if bruto.get("npServiceName") == "trophy" else {}
    caminho = f"npCommunicationIds/{conjunto}/trophyGroups/all/trophies"
    infos = ler_catalogo(_pedir(acesso, "catálogo", caminho, "trophies", servico), conjunto)
    if not infos:
        raise ValueError("catálogo de troféus vazio")
    meus = _pedir(acesso, "desbloqueados", f"users/me/{caminho}", "trophies", servico)
    infos = catalogo.com_porcentagens(infos, ler_raridades(meus, conjunto))
    fonte = Fonte(fontes.PLAYSTATION, conjunto)
    catalogo.guardar(fontes.chave_do_catalogo(fonte), Catalogo(tuple(infos), agora, False))
    gravou = _na_principal(_gravar, conta_id, titulo.title_id, fonte, ler_desbloqueados(meus, conjunto))
    return leitura if gravou else None


def _status(erro: Exception) -> int | None:
    resposta = getattr(erro, "response", None)
    return resposta.status_code if resposta is not None else None


def atualizar(acesso: str, titulos: list[Titulo], conta_id: str) -> None:
    """Lê os troféus dos títulos que mudaram desde a última vez, um por um, com o andamento na linha "PlayStation".

    O limite da Sony (429), a queda da rede, a troca da conta ou várias falhas seguidas param a leitura; a de um título, não.
    """
    with _trava:
        anteriores = dados.trofeus(conta_id)
        agora = int(time.time())
        faltam = [t for t in _na_principal(_da_biblioteca, titulos) if _falta(t, anteriores.get(t.title_id), agora, conta_id)]
        vez = {title_id: n for n, title_id in enumerate(_falharam)}
        faltam.sort(key=lambda titulo: vez.get(titulo.title_id, -1))
        na_thread_principal(biblioteca.somar, len(faltam))
        feitos = seguidas = 0
        por_anotar: dict[str, dict[str, Any]] = {}
        renovou = False
        try:
            for titulo in faltam:
                if feitos:
                    time.sleep(_PAUSA)
                if conta.id_da_conta() != conta_id:
                    return
                anterior = anteriores.get(titulo.title_id)
                leitura, falhou = None, False
                try:
                    try:
                        leitura = _ler(acesso, titulo, anterior, conta_id)
                    except requests.HTTPError as erro:
                        if _status(erro) != 401 or renovou:
                            raise
                        # O token venceu no meio: uma renovação por leitura, e o título de novo.
                        renovou = True
                        acesso = conta.autorizacao(forcar=True, recusado=acesso)
                        # Conferida depois de ter o token: ele pode ser o da conta que entrou no lugar desta.
                        if acesso is None or conta.id_da_conta() != conta_id:
                            return
                        leitura = _ler(acesso, titulo, anterior, conta_id)
                except (requests.ConnectionError, requests.Timeout):
                    return
                except Exception as erro:  # pylint: disable=broad-exception-caught
                    status = _status(erro)
                    if status in (401, 429):
                        return
                    # Só o tipo: a mensagem de um HTTPError traz a URL.
                    logging.info("PSN: troféus de um título não lidos (%s)", type(erro).__name__)
                    falhou = status not in (400, 404)
                    if not falhou and not (anterior and anterior["conjunto"]):
                        # A Sony não os dá: como os sem troféus, só se pergunta de novo dali a uma semana.
                        leitura = {
                            "ultima": titulo.ultima, "conferido_em": int(time.time()), "conjunto": "", "atualizado": None,
                        }  # fmt: skip
                if leitura is not None:
                    por_anotar[titulo.title_id] = leitura
                    if len(por_anotar) >= _LOTE:
                        dados.anotar_trofeus(conta_id, por_anotar)
                        por_anotar = {}
                feitos += 1
                na_thread_principal(biblioteca.avancar)
                _falharam.pop(titulo.title_id, None)
                if falhou:
                    _falharam[titulo.title_id] = None
                seguidas = seguidas + 1 if falhou else 0
                if seguidas >= _FALHAS_SEGUIDAS:
                    return
        finally:
            if por_anotar:
                dados.anotar_trofeus(conta_id, por_anotar)
            na_thread_principal(biblioteca.avancar, len(faltam) - feitos)
