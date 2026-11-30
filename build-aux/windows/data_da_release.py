# data_da_release.py
#
# Copyright 2026 joaomgabaldi
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""Põe a data na <release> do topo do metainfo, para a CI do instalador.

A versão vem de ``kyron/shared.py: VERSION`` e as novidades já estão
escritas na <release> do topo; aqui só muda a data.

Quando a versão já saiu como final, ``--abrir-patch`` sobe o PATCH na VERSION e abre
uma <release> sem itens no topo; o atualizador de versões a preenche. ``--tem-itens``
diz (código de saída 0) se a <release> do topo tem algum item.

Uso: python data_da_release.py <metainfo.xml.in> <versão> <AAAA-MM-DD>
     python data_da_release.py --abrir-patch <metainfo.xml.in> <shared.py> <AAAA-MM-DD>
     python data_da_release.py --tem-itens <metainfo.xml.in>
"""

import re
import sys

# A primeira <release>, com os atributos em qualquer ordem e a indentação como estiver.
TOPO = re.compile(r"^([ \t]*)<release\b([^>]*)>", re.M)
_VERSAO = re.compile(r'\bversion="([^"]*)"')
_DATA = re.compile(r'\bdate="[^"]*"')
_SEMVER = re.compile(r"(\d+)\.(\d+)\.(\d+)")
_VERSION_PY = re.compile(r'^VERSION = "([^"]*)"', re.M)


def versao_do_topo(texto: str) -> str:
    topo = TOPO.search(texto)
    if not topo:
        raise SystemExit("Não há <release> no metainfo.")
    achou = _VERSAO.search(topo.group(2))
    return achou.group(1) if achou else ""


def datar(texto: str, versao: str, data: str) -> str:
    if versao_do_topo(texto) != versao:
        raise SystemExit(
            f'A <release> do topo do metainfo não é a {versao}: '
            f'escreva as novidades numa <release version="{versao}"> no topo.'
        )
    topo = TOPO.search(texto)
    atributo = f'date="{data}"'
    atributos = _DATA.sub(atributo, topo.group(2), 1) if _DATA.search(topo.group(2)) else f"{topo.group(2)} {atributo}"
    return f"{texto[: topo.start()]}{topo.group(1)}<release{atributos}>{texto[topo.end() :]}"


def proxima_patch(versao: str) -> str:
    achou = _SEMVER.fullmatch(versao)
    if not achou:
        raise SystemExit(f"A versão {versao!r} não está no formato X.Y.Z.")
    major, minor, patch = achou.groups()
    return f"{major}.{minor}.{int(patch) + 1}"


def abrir_proxima(texto: str, versao: str, data: str) -> str:
    """Uma <release> da `versao`, com a data e as listas vazias em português e em inglês, acima da do topo, no
    mesmo recuo e fim de linha."""
    topo = TOPO.search(texto)
    if not topo:
        raise SystemExit("Não há <release> no metainfo.")
    quebra = "\r\n" if "\r\n" in texto else "\n"
    recuo = topo.group(1)
    listas = "".join(
        f"{recuo}  {abertura}{quebra}{recuo}    <ul>{quebra}{recuo}    </ul>{quebra}{recuo}  </description>{quebra}"
        for abertura in ('<description translate="no">', '<description xml:lang="en">'))
    nova = f'{recuo}<release version="{versao}" date="{data}">{quebra}{listas}{recuo}</release>{quebra}'
    return texto[: topo.start()] + nova + texto[topo.start() :]


def topo_tem_itens(texto: str) -> bool:
    topo = TOPO.search(texto)
    if not topo:
        return False
    fim = texto.find("</release>", topo.end())
    return "<li>" in texto[topo.end() : fim if fim != -1 else None]


def _ler(caminho: str) -> str:
    with open(caminho, encoding="utf-8", newline="") as f:
        return f.read()


def _gravar(caminho: str, texto: str) -> None:
    with open(caminho, "w", encoding="utf-8", newline="") as f:
        f.write(texto)


def _abrir_patch(metainfo: str, shared_py: str, data: str) -> str:
    texto, codigo = _ler(metainfo), _ler(shared_py)
    achou = _VERSION_PY.search(codigo)
    if not achou:
        raise SystemExit(f"Não achei VERSION em {shared_py}.")
    atual = achou.group(1)
    if versao_do_topo(texto) != atual:
        raise SystemExit(f"A <release> do topo do metainfo não é a {atual}: suba a versão à mão.")
    nova = proxima_patch(atual)
    # Tudo calculado antes de gravar: uma recusa não pode deixar um arquivo trocado e o outro não.
    novo_texto = abrir_proxima(texto, nova, data)
    novo_codigo = codigo[: achou.start(1)] + nova + codigo[achou.end(1) :]
    _gravar(metainfo, novo_texto)
    _gravar(shared_py, novo_codigo)
    return nova


if __name__ == "__main__":
    if sys.argv[1] == "--abrir-patch":
        print(_abrir_patch(*sys.argv[2:5]))
    elif sys.argv[1] == "--tem-itens":
        sys.exit(0 if topo_tem_itens(_ler(sys.argv[2])) else 1)
    else:
        caminho, versao, data = sys.argv[1:4]
        novo = datar(_ler(caminho), versao, data)  # antes do open("w"): uma recusa não pode truncar o arquivo
        _gravar(caminho, novo)
