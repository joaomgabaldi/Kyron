"""A API da Epic: catálogo de conquistas, progresso da conta e a biblioteca.

É o GraphQL da loja (`store.epicgames.com/graphql`), que só aceita consultas registradas (*persisted queries*, pelo hash), por GET; os hashes são os do achievist (`app/platforms/epic.py`).

- O catálogo é pedido por namespace (o ``sandboxId``), sem login, e traz o ``productId``.
- O progresso é por ``productId`` e só reconhece a conta com o token no cookie ``EPIC_EG1``; a resposta diz se reconheceu (``relationship: SELF``), e com a conta reconhecida ``ServiceError`` é "nunca jogou".
- A biblioteca da conta (token no cabeçalho) liga o ``AppName`` dos atalhos antigos ao namespace.

Roda só em thread (faz rede e pode esperar o limitador). Dado da rede ou do cache é não confiável; nada de token, variáveis ou corpo vai para o log, só o tipo da exceção e o status.
"""

import json
import logging
import re
import time
from typing import Any, Optional

from kyron import idioma
from kyron.conquistas import catalogo
from kyron.conquistas.catalogo import ConquistaInfo
from kyron.conquistas.cliente_da_loja import Cliente, FalhaDeRede  # noqa: F401  (`loja.py` a reexporta)
from kyron.conquistas.contas import Leitura
from kyron.conquistas.epic import conta
from kyron.conquistas.formatos import Desbloqueio
from kyron.conquistas.saneamento import chave_valida, codifica, limpo, numero_finito, segundos_iso, url_https

PREFIXO = "EPIC:"
_LOJA = "https://store.epicgames.com/graphql"
_BIBLIOTECA = "https://library-service.live.use1a.on.epicgames.com/library/api/public/items"
_CATALOGO = ("Achievement", "9284d2fe200e351d1496feda728db23bb52bfd379b236fc3ceca746c1f1b33f2")
_PROGRESSO = (
    "playerProfileAchievementsByProductId",
    "70ff714976f88a85aafa3cb5abb9909d52e12a3ff585d7b49550d2493a528fb0",
)
# Sem User-Agent, o Cloudflare da loja responde 403.
_NAVEGADOR = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/129.0.0.0 Safari/537.36"
)
_SUCESSO = "PlayerProductAchievementsResponseSuccess"
_PAGINAS_DA_BIBLIOTECA = 100
_BIBLIOTECA_VALE = 24 * 3600
_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")


# Os índices no cache têm `.`, que nenhum namespace tem: `epic-<namespace>.json` é o catálogo.
_PRODUTOS = "epic.produtos.json"

_cliente = Cliente("Epic", conta)


def namespace_valido(valor: Any) -> bool:
    return isinstance(valor, str) and _ID.fullmatch(valor) is not None


def chave_do_catalogo(ns: str) -> str:
    return f"epic-{ns}"


def _caminho(dados: Any, *chaves: str) -> Any:
    for chave in chaves:
        if not isinstance(dados, dict):
            return None
        dados = dados.get(chave)
    return dados


def _consulta(operacao: tuple[str, str], variaveis: dict[str, str], acesso: Optional[str] = None) -> Optional[dict]:
    nome, hash_ = operacao
    compacto = {"separators": (",", ":")}
    params = {
        "operationName": nome,
        "variables": json.dumps(variaveis, **compacto),
        "extensions": json.dumps({"persistedQuery": {"version": 1, "sha256Hash": hash_}}, **compacto),
    }
    cabecalhos = {
        "User-Agent": _NAVEGADOR,
        "Origin": "https://store.epicgames.com",
        "X-Requested-With": "XMLHttpRequest",
        "Accept": "application/json",
    }
    if acesso:
        cabecalhos["Cookie"] = f"EPIC_EG1={acesso}"
    corpo = _cliente.json(_cliente.pedir("GET", _LOJA, params=params, headers=cabecalhos))
    if corpo is None:
        return None
    if not isinstance(corpo, dict) or corpo.get("errors"):
        # Nunca a mensagem: ela pode repetir as variáveis.
        logging.info("Epic: a consulta voltou com erro ou fora do formato")
        return None
    dados = corpo.get("data")
    return dados if isinstance(dados, dict) else None


def _texto(item: dict, chave: str, reserva: str) -> str:
    return limpo(item.get(chave)) or limpo(item.get(reserva))


def _porcentagem(item: dict) -> Optional[float]:
    valor = _caminho(item, "rarity", "percent")
    if not numero_finito(valor) or not 0 <= valor <= 100:
        return None
    return float(valor)


def _info(item: Any) -> Optional[ConquistaInfo]:
    if not isinstance(item, dict):
        return None
    nome = item.get("name")
    if not chave_valida(nome) or not any(
        isinstance(item.get(campo), str) for campo in ("unlockedDisplayName", "lockedDisplayName")
    ):
        return None
    return ConquistaInfo(
        nome=f"{PREFIXO}{nome}",
        titulo=_texto(item, "unlockedDisplayName", "lockedDisplayName") or limpo(nome),
        descricao=_texto(item, "unlockedDescription", "lockedDescription"),
        icone=url_https(item.get("unlockedIconLink")),
        icone_cinza=url_https(item.get("lockedIconLink")),
        oculta=item.get("hidden") is True,
        porcentagem=_porcentagem(item),
    )


def _catalogo(ns: str) -> Optional[tuple[str, list[ConquistaInfo]]]:
    """``(productId, conquistas)``; ``("", [])`` = jogo sem conquistas. Sem login."""
    dados = _consulta(_CATALOGO, {"sandboxId": ns, "locale": idioma.para_loja("epic")})
    registro = _caminho(dados, "Achievement", "productAchievementsRecordBySandbox")
    if not isinstance(registro, dict):
        if dados is not None:
            logging.info("Epic: catálogo fora do formato")
        return None
    itens = registro.get("achievements")
    if itens is None:
        return "", []
    produto = registro.get("productId")
    if not isinstance(itens, list) or not namespace_valido(produto):
        logging.info("Epic: catálogo fora do formato")
        return None
    infos = []
    for item in itens:
        info = _info(item.get("achievement") if isinstance(item, dict) else None)
        if info is not None:
            infos.append(info)
        else:
            logging.info("Epic: conquista com campo inválido descartada")
    return produto, infos


def _feitas(lista: Any) -> list[Desbloqueio]:
    achados = []
    for item in lista if isinstance(lista, list) else []:
        feita = item.get("playerAchievement") if isinstance(item, dict) else None
        if not isinstance(feita, dict) or feita.get("unlocked") is not True:
            continue
        nome = feita.get("achievementName")
        if not chave_valida(nome):
            continue
        achados.append(Desbloqueio(f"{PREFIXO}{nome}", segundos_iso(feita.get("unlockDate"))))
    return achados


def _desbloqueios(produto: str) -> Optional[list[Desbloqueio]]:
    conta_id = conta.account_id()
    if not conta_id:
        return None
    variaveis = {"epicAccountId": conta_id, "productId": produto}
    dados = _cliente.com_acesso(
        lambda acesso: _consulta(_PROGRESSO, variaveis, acesso),
        # A loja responde 200 sem reconhecer a conta: o token pode ter vencido antes da hora.
        lambda recebidos: isinstance(perfil := _caminho(recebidos, "PlayerProfile", "playerProfile"), dict)
        and perfil.get("relationship") != "SELF",
    )
    if dados is None:
        return None
    resultado = _caminho(dados, "PlayerProfile", "playerProfile", "productAchievements")
    tipo = resultado.get("__typename") if isinstance(resultado, dict) else None
    if tipo == "ServiceError":
        # Com a conta reconhecida, é o jogo que nunca foi jogado nesta conta.
        return []
    if tipo != _SUCESSO:
        logging.info("Epic: progresso fora do formato")
        return None
    return _feitas(_caminho(resultado, "data", "playerAchievements"))


def _produto_guardado(ns: str) -> Optional[str]:
    produto = _cliente.ler_indice(_PRODUTOS).get(ns)
    return produto if namespace_valido(produto) else None


def ler(ns: str) -> Optional[Leitura]:
    """Catálogo e progresso da conta; guarda o catálogo no cache. Levanta ``FalhaDeRede``; ``None``: sem conta, desconectou, namespace ou resposta inválidos."""
    if not namespace_valido(ns):
        return None
    lido = _catalogo(ns)
    if lido is None:
        return None
    produto, infos = lido
    if produto:
        _cliente.anotar_no_indice(_PRODUTOS, ns, produto)
        desbloqueios = _desbloqueios(produto)
        if desbloqueios is None:
            return None
    else:
        desbloqueios = []
    return Leitura(catalogo.guardar_da_loja(chave_do_catalogo(ns), infos), desbloqueios)


def desbloqueadas(ns: str) -> Optional[list[Desbloqueio]]:
    if not namespace_valido(ns):
        return None
    produto = _produto_guardado(ns)
    if produto is None:
        lido = _catalogo(ns)
        if lido is None:
            return None
        produto = lido[0]
        if not produto:
            return []
        _cliente.anotar_no_indice(_PRODUTOS, ns, produto)
    return _desbloqueios(produto)


def _ler_biblioteca() -> tuple[dict[str, str], float, bool]:
    """``(AppName sem caixa → namespace, quando foi buscada, se veio inteira)``; ilegível = vazia e velha."""
    dados = _cliente.ler_indice(conta.BIBLIOTECA)
    apps, em = dados.get("apps"), dados.get("em")
    if not isinstance(apps, dict):
        return {}, 0.0, True
    limpos = {k: v for k, v in apps.items() if isinstance(k, str) and namespace_valido(v)}
    return limpos, float(em) if numero_finito(em) else 0.0, dados.get("cortada") is not True


def _buscar_biblioteca() -> Optional[tuple[dict[str, str], bool]]:
    """A biblioteca da conta e se veio inteira, já no cache. Levanta ``FalhaDeRede``; ``None`` = sem conta ou fora do formato."""
    apps: dict[str, str] = {}
    cursor: Optional[str] = None
    cortada = False
    for _pagina in range(_PAGINAS_DA_BIBLIOTECA):
        params = {"includeMetadata": "true"}
        if cursor:
            params["cursor"] = cursor
        corpo = _cliente.autorizado(
            "GET",
            _BIBLIOTECA,
            lambda acesso: {"Authorization": f"bearer {acesso}", "Accept": "application/json"},
            params=params,
        )
        registros = corpo.get("records") if isinstance(corpo, dict) else None
        if not isinstance(registros, list):
            if corpo is not None:
                logging.info("Epic: biblioteca fora do formato")
            return None
        for registro in registros:
            if not isinstance(registro, dict):
                continue
            app, ns = registro.get("appName"), registro.get("namespace")
            if isinstance(app, str) and app and codifica(app) and namespace_valido(ns):
                apps[app.casefold()] = ns
        anterior, cursor = cursor, _caminho(corpo, "responseMetadata", "nextCursor")
        if not isinstance(cursor, str) or not cursor:
            break
        if cursor == anterior:
            cortada = True
            break
    else:
        cortada = True
    if cortada:
        logging.info("Epic: a biblioteca não veio inteira; o que falta nela fica como desconhecido")
    _cliente.gravar_indice(conta.BIBLIOTECA, {"apps": apps, "em": int(time.time()), "cortada": cortada})
    return apps, not cortada


def namespace_local_do_app(app_name: str) -> Optional[str]:
    """O namespace do ``AppName`` pelo cache da biblioteca, sem rede; None se não está lá."""
    if not isinstance(app_name, str) or not app_name:
        return None
    return _ler_biblioteca()[0].get(app_name.casefold())


def namespace_do_app(app_name: str) -> Optional[str]:
    """O namespace do ``AppName``: o cache e, se faltar e ele tiver mais de um dia, a
    biblioteca da conta. ``""`` = fora da biblioteca (até a próxima busca);
    ``None`` = não se sabe (sem conta, ou a biblioteca não veio inteira). Levanta ``FalhaDeRede``."""
    if not isinstance(app_name, str) or not app_name:
        return ""
    chave = app_name.casefold()
    apps, em, inteira = _ler_biblioteca()
    if chave not in apps and not 0 <= time.time() - em < _BIBLIOTECA_VALE:
        novos = _buscar_biblioteca()
        if novos is None:
            return None
        apps, inteira = novos
    return apps.get(chave, "" if inteira else None)
