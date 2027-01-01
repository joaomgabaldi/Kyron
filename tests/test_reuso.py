# test_reuso.py
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""Gravar arquivo, ler JSON e baixar só pelas funções do app: cada uma já resolve o arquivo preso, a queda no meio e o limite de tamanho.

Lê o código de `kyron/` com `ast`. Um uso direto legítimo entra em `EXCECOES`, com o motivo.
"""

import ast
import re
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent / "kyron"

GRAVAR, LER, BAIXAR = "grava", "lê JSON", "baixa"
USE = {
    GRAVAR: "use `gravar_atomico`, `copiar_atomico` ou `trocar_insistindo`, de kyron/utils/gravar_atomico.py",
    LER: "use `ler_json` (ou `ler_texto`), de kyron/utils/ler_json.py",
    BAIXAR: "use `get_capped`, `request_capped` ou `download_bytes`, de kyron/utils/download.py",
}

# Onde essas funções moram.
AS_PROPRIAS = {"utils/gravar_atomico.py", "utils/ler_json.py", "utils/download.py"}

_PROVISORIA = "provisória em %TEMP%, com nome só dela: ninguém a lê antes de pronta"
_DE_OUTRO_PROGRAMA = "arquivo de outro programa, lido com limite de tamanho (`ler_com_teto`)"
_UM_POR_LINHA = "um JSON por linha: o texto é lido com `insistir`, e a linha estragada não custa as outras"
_ACRESCENTA = "acrescenta uma linha ao fim, sem regravar o histórico inteiro"
_NOME_LIVRE = "um atalho pequeno, num nome que ainda não existe, com a data do original"

# (arquivo, função, o que faz): por que não usa a função do app.
EXCECOES: dict[tuple[str, str, str], str] = {
    ("carga.py", "_ler_jogo", LER): "a primeira passada da abertura não espera; o que estava preso é relido com `ler_json`",
    ("conquistas/catalogo.py", "ler_steam_settings", LER): _DE_OUTRO_PROGRAMA,
    ("conquistas/fontes.py", "_ler_manifests", LER): _DE_OUTRO_PROGRAMA,
    ("conquistas/formatos.py", "_ler_json", LER): _DE_OUTRO_PROGRAMA,
    ("importer/shortcuts_source.py", "resolve_lnk_targets", GRAVAR): _PROVISORIA,
    ("logging/session_file_handler.py", "SessionFileHandler.__init__", GRAVAR): "o log fica aberto a sessão inteira",
    ("logging/session_file_handler.py", "SessionFileHandler.compress_old", GRAVAR): "comprime em blocos; a troca é a `trocar_insistindo`",
    ("logging/session_file_handler.py", "SessionFileHandler.rotate_file", GRAVAR): "só renomeia, antes de haver log para avisar",
    ("modelos/regras_do_big_picture.py", "wav_do_embaralhar", GRAVAR): "escreve na memória",
    ("modelos/seletores.py", "SeletorDePapelDeParede._preparar", GRAVAR): _PROVISORIA,
    ("modelos/seletores.py", "_SeletorDoSteamGridDB._corpo_do_download", GRAVAR): _PROVISORIA,
    ("modelos/seletores.py", "_SeletorDoSteamGridDB._previa", GRAVAR): _PROVISORIA,
    ("modelos/seletores.py", "_SeletorDoSteamGridDB._thread_do_download", GRAVAR): _PROVISORIA,
    ("playstation/dados.py", "_anotar_sessoes", GRAVAR): _ACRESCENTA,
    ("playstation/dados.py", "_sessoes", LER): _UM_POR_LINHA,
    ("saves/ludusavi.py", "nomes_do_manifesto", LER): "o arquivo é YAML; só o nome entre aspas é lido como JSON",
    ("saves/pasta.py", "_levar", GRAVAR): "renomeia uma pasta que esta chamada acabou de criar",
    ("shared.py", "canal", LER): "roda antes de tudo, e arquivo ilegível é instalação danificada",
    ("utils/app_updater.py", "download_installer", BAIXAR): "mais de 100 MB, direto para o disco, com o hash conferido no caminho",
    ("utils/app_updater.py", "download_installer", GRAVAR): "a parte do download; a troca é a `trocar_insistindo`",
    ("utils/backup.py", "_extrair", GRAVAR): "extrai em pedaços para uma pasta que uma queda refaz",
    ("utils/backup.py", "_incluir_save", GRAVAR): "escreve dentro do .zip",
    ("utils/backup.py", "_sanear_jogos", GRAVAR): "a pasta ainda é a da extração, que uma queda refaz",
    ("utils/copias_animadas.py", "gerar", GRAVAR): "confere e troca sob a trava do módulo, onde não se pode esperar",
    ("utils/hltb.py", "HLTBHelper.__init__", BAIXAR): "cliente da loja: a sessão guarda os cabeçalhos; o corpo é lido com `read_capped`",
    ("utils/recuperacao_fitas.py", "_RequestsComPrazo.get", BAIXAR): "o `requests` que a tinytuya usa, só com tempo limite a mais",
    ("utils/restauracao.py", "copiar_para_a_pasta", GRAVAR): _NOME_LIVRE,
    ("utils/save_cover.py", "_convert_readable_cover", GRAVAR): _PROVISORIA,
    ("utils/session_log.py", "record", GRAVAR): _ACRESCENTA,
    ("utils/session_log.py", "load", LER): _UM_POR_LINHA,
    ("utils/session_log.py", "delete", LER): _UM_POR_LINHA,
    ("utils/session_log.py", "apagar_jogo", LER): _UM_POR_LINHA,
    ("utils/session_log.py", "mover_jogo", LER): _UM_POR_LINHA,
    ("utils/soltar_atalhos.py", "_por_na_pasta", GRAVAR): _NOME_LIVRE,
    ("utils/steamgriddb.py", "SgdbHelper._baixar_capa", GRAVAR): _PROVISORIA,
}

_MODO_DE_ESCRITA = re.compile(r"(?=.*[wax+])[rwaxbt+]{1,3}")
_LEITURAS = {"read_text", "read_bytes", "ler_texto", "ler_com_teto", "readlines"}


def _nome(no: ast.AST, apelidos: dict[str, str]) -> str:
    """`os.replace` para `os.replace(...)`, mesmo importado por outro nome; "" quando não sai de um nome simples."""
    if isinstance(no, ast.Name):
        return apelidos.get(no.id, no.id)
    if isinstance(no, ast.Attribute) and (base := _nome(no.value, apelidos)):
        return f"{base}.{no.attr}"
    return ""


def _modos(chamada: ast.Call) -> list[str]:
    onde = [*chamada.args[:2], *(k.value for k in chamada.keywords if k.arg == "mode")]
    return [no.value for arg in onde for no in ast.walk(arg) if isinstance(no, ast.Constant) and isinstance(no.value, str)]


def _grava(chamada: ast.Call, nome: str, metodo: str) -> bool:
    if metodo in ("write_text", "write_bytes") or nome in ("os.replace", "os.rename") or re.fullmatch(r"shutil\.(copy\w*|move)", nome):
        return True
    if metodo in ("replace", "rename"):  # `Path.replace(destino)`; o `str.replace` pede dois argumentos
        return len(chamada.args) == 1 and not chamada.keywords and nome != "dataclasses.replace"
    return metodo == "open" and any(_MODO_DE_ESCRITA.fullmatch(modo) for modo in _modos(chamada))


def usos(codigo: str) -> set[tuple[str, str]]:
    """(função, o que faz) de cada uso direto. Ler JSON de arquivo é `json.load`, ou `json.loads` na função que lê um arquivo."""
    arvore = ast.parse(codigo)
    apelidos = {}
    for no in ast.walk(arvore):
        if isinstance(no, ast.Import):
            apelidos |= {item.asname or item.name.split(".")[0]: item.name if item.asname else item.name.split(".")[0] for item in no.names}
        elif isinstance(no, ast.ImportFrom) and no.module:
            apelidos |= {item.asname or item.name: f"{no.module}.{item.name}" for item in no.names}
    achados: set[tuple[str, str]] = set()

    def visitar(no: ast.AST, funcao: str, da_funcao: set[str]) -> None:
        if isinstance(no, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            funcao, da_funcao = f"{funcao}.{no.name}".lstrip("."), set()
        if isinstance(no, ast.Call):
            nome = _nome(no.func, apelidos)
            metodo = no.func.attr if isinstance(no.func, ast.Attribute) else nome.rpartition(".")[2]
            if _grava(no, nome, metodo):
                achados.add((funcao, GRAVAR))
            elif metodo in _LEITURAS or metodo == "open":
                da_funcao.add("arquivo")
            if nome == "json.load":
                achados.add((funcao, LER))
            elif nome == "json.loads":
                da_funcao.add("json")
            if re.fullmatch(r"requests\.(sessions\.)?(get|post|put|patch|delete|head|request|Session|session)", nome):
                achados.add((funcao, BAIXAR))
        for filho in ast.iter_child_nodes(no):
            visitar(filho, funcao, da_funcao)
        if da_funcao >= {"arquivo", "json"}:
            achados.add((funcao, LER))

    visitar(arvore, "", set())
    return achados


def _no_app() -> set[tuple[str, str, str]]:
    return {
        (arquivo.relative_to(RAIZ).as_posix(), *uso)
        for arquivo in sorted(RAIZ.rglob("*.py"))
        if arquivo.relative_to(RAIZ).as_posix() not in AS_PROPRIAS
        for uso in usos(arquivo.read_text(encoding="utf-8"))
    }


def test_arquivos_e_downloads_so_pelas_funcoes_do_app():
    novos = sorted(_no_app() - EXCECOES.keys())
    linhas = [f"kyron/{arquivo}, {funcao or 'módulo'}: {o_que} por conta própria; {USE[o_que]}" for arquivo, funcao, o_que in novos]
    assert not novos, "\n".join(["", *linhas, "Se nenhuma serve, ou se a função só mudou de nome, ponha-a em EXCECOES com o motivo."])


def test_excecoes_ainda_existem():
    sobrando = sorted(EXCECOES.keys() - _no_app())
    assert not sobrando, f"tire de EXCECOES o que já não existe no código: {sobrando}"


@pytest.mark.parametrize(
    ("codigo", "o_que"),
    [
        ("p.write_text('x')", GRAVAR), ("p.write_bytes(b'x')", GRAVAR), ("open(p, 'w')", GRAVAR), ("p.open('ab')", GRAVAR),
        ("open(p, mode='r+')", GRAVAR), ("import os\nos.replace(a, b)", GRAVAR), ("from os import replace as r\nr(a, b)", GRAVAR),
        ("a.replace(b)", GRAVAR), ("a.rename(b)", GRAVAR), ("import shutil\nshutil.move(a, b)", GRAVAR),
        ("from shutil import copyfile\ncopyfile(a, b)", GRAVAR),
        ("import json\njson.load(f)", LER), ("import json as j\nj.loads(p.read_text())", LER),
        ("import json\nwith open(p) as f:\n    t = f.read()\njson.loads(t)", LER),
        ("import requests\nrequests.get(u)", BAIXAR), ("from requests import Session\nSession()", BAIXAR),
        ("import requests\nrequests.sessions.Session()", BAIXAR),
    ],
)  # fmt: skip
def test_reconhece_o_uso_direto(codigo, o_que):
    corpo = "\n".join(f"    {linha}" for linha in codigo.splitlines())
    assert usos(f"def f():\n{corpo}") == {("f", o_que)}


@pytest.mark.parametrize(
    "codigo",
    [
        "s.replace('a', 'b')", "d.replace(hour=1)", "import dataclasses\ndataclasses.replace(f)", "open(p)", "p.open('rb')",
        "import json\njson.loads(resposta)", "import requests\nraise requests.RequestException", "Image.open(p)",
    ],
)  # fmt: skip
def test_nao_confunde_com_outra_coisa(codigo):
    assert usos(codigo) == set()
