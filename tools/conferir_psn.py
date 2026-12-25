# conferir_psn.py
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""Confere o cliente da PSN (`kyron/playstation/api.py`) com a conta real, no PC de quem roda.

Pede o NPSSO sem eco (abra https://www.playstation.com/, entre na conta e depois abra
https://ca.account.sony.com/api/v1/ssocookie para ver o NPSSO) e passa por todas as etapas:
código, tokens, conta, títulos, renovação e troféus. Não grava nada e não imprime token, NPSSO nem código:
só OK ou o erro de cada etapa, o formato das respostas e um título de exemplo.

Uso:  .venv/Scripts/python tools/conferir_psn.py
"""

import getpass
import logging
import sys
import time
from pathlib import Path

import requests

TROFEUS = "https://m.np.playstation.com/api/trophy/v1"

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from kyron.playstation import api  # noqa: E402


def _etapa(nome, funcao, *args, **kwargs):
    """Roda uma etapa e imprime OK ou o erro (tipo e status; o código da Sony sai no log, logo acima)."""
    try:
        resultado = funcao(*args, **kwargs)
    except requests.HTTPError as erro:
        status = erro.response.status_code if erro.response is not None else "?"
        print(f"[ERRO] {nome}: HTTP {status}")
        sys.exit(1)
    except Exception as erro:  # pylint: disable=broad-exception-caught
        print(f"[ERRO] {nome}: {type(erro).__name__}")
        sys.exit(1)
    print(f"[OK]   {nome}")
    return resultado


def _trofeus(acesso, caminho, **params):
    """Uma resposta da API de troféus (a do app ainda não existe: este script decide se ela serve)."""
    # pylint: disable=protected-access
    resposta = api._pedir("trophy", "GET", f"{TROFEUS}/{caminho}", params=params, headers=api._cabecalhos(acesso))
    return api._conferir("trophy", resposta)


def _formato(nome, item):
    print(f"       {nome}:")
    for chave, valor in item.items():
        print(f"         {chave}: {type(valor).__name__}")


def conferir_trofeus(acesso, titulos):
    """Do título da biblioteca aos troféus dele: o conjunto (npCommunicationId), o catálogo e os desbloqueados."""
    # De um em um: um id sem troféus não esconde os outros; cinco bastam para achar um com troféus.
    for titulo in titulos[:5]:
        corpo = _etapa(f"conjunto de troféus de {titulo.plataforma}", _trofeus, acesso, "users/me/titles/trophyTitles",
                       npTitleIds=titulo.title_id)
        achados = corpo.get("titles") or []
        conjuntos = (achados[0].get("trophyTitles") or []) if achados else []
        print(f"       títulos na resposta: {len(achados)}; conjuntos: {len(conjuntos)}")
        if conjuntos:
            break
    else:
        print("[ERRO] nenhum dos cinco primeiros títulos tem troféus")
        return
    conjunto = conjuntos[0]
    _formato("conjunto", conjunto)
    id_ = conjunto.get("npCommunicationId")
    servico = {"npServiceName": "trophy"} if conjunto.get("npServiceName") == "trophy" else {}
    catalogo = _etapa("catálogo de troféus", _trofeus, acesso, f"npCommunicationIds/{id_}/trophyGroups/all/trophies", **servico)
    lista = catalogo.get("trophies") or []
    print(f"       troféus no catálogo: {len(lista)} de {catalogo.get('totalItemCount')}")
    if lista:
        _formato("troféu do catálogo", lista[0])
        print(f"       exemplo: {lista[0].get('trophyName')!r} ({lista[0].get('trophyType')})")
    meus = _etapa("troféus desbloqueados", _trofeus, acesso,
                  f"users/me/npCommunicationIds/{id_}/trophyGroups/all/trophies", **servico)
    lista = meus.get("trophies") or []
    ganhos = [t for t in lista if t.get("earned") is True]
    print(f"       desbloqueados: {len(ganhos)} de {len(lista)}")
    if ganhos:
        _formato("troféu desbloqueado", ganhos[0])
        print(f"       raridade de exemplo: {ganhos[0].get('trophyEarnedRate')}")


def main() -> None:
    # Só o log do api.py (endpoint, status e código da Sony); nada do urllib3.
    logging.basicConfig(level=logging.INFO, format="       log: %(message)s")
    logging.getLogger("urllib3").setLevel(logging.WARNING)
    npsso = api.extrair_npsso(getpass.getpass("Cole o NPSSO (ou o JSON inteiro) e tecle Enter: "))
    if npsso is None:
        print("[ERRO] NPSSO: o texto colado não tem um NPSSO válido")
        sys.exit(1)
    codigo = _etapa("código (authorize)", api.codigo_do_npsso, npsso)
    tokens = _etapa("tokens (token)", api.tokens_do_codigo, codigo)
    print(f"       acesso vale por {round((tokens.vence - time.time()) / 60)} min")
    conta, nome = _etapa("conta (profile2)", api.id_e_nome, tokens.acesso)
    print(f"       id da conta: {len(conta)} dígitos; Online ID: {nome}")
    bruta = _etapa("primeira página crua (gamelist)", api._pagina, tokens.acesso, 0)  # pylint: disable=protected-access
    print(f"       chaves da página: {sorted(bruta)}")
    brutos = bruta.get("titles")
    if isinstance(brutos, list) and brutos and isinstance(brutos[0], dict):
        print("       primeiro título bruto:")
        for chave, valor in brutos[0].items():
            print(f"         {chave}: {type(valor).__name__}")
    titulos = _etapa("títulos (gamelist, todas as páginas)", api.listar_titulos, tokens.acesso)
    print(f"       títulos lidos: {len(titulos)} (crus na primeira página: {len(brutos) if isinstance(brutos, list) else '?'})")
    if titulos:
        print(f"       primeiro título lido: {titulos[0]}")
    novos = _etapa("renovação (token)", api.renovar, tokens.renovacao)
    print(f"       renovação vale por {(novos.renovacao_vence - time.time()) / 86400:.1f} dias")
    conferir_trofeus(novos.acesso, titulos)


if __name__ == "__main__":
    main()
