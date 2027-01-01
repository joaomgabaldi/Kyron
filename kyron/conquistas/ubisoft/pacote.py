"""O catálogo de um jogo da Ubisoft Connect, a partir do ZIP do cache do launcher.

O ZIP (`cache\\achievements\\<productId>_<hash>`, sem extensão) traz `<idioma>_loc.txt` (UTF-8 com BOM, uma conquista por linha: `id⇥nome⇥descrição`) e `<id>.png`. Não há raridade nem conquista oculta, e o ícone é um só: a bloqueada usa o mesmo, em cinza (a página aplica o filtro). Os ícones são extraídos para o cache do app, pois a página só abre arquivo ou URL.

Só disco: roda em thread (varredura). O vigia, na thread principal, só lê o cache.
"""

import logging
import re
import zipfile
import zlib
from pathlib import Path
from typing import Optional

from kyron import idioma, shared
from kyron.conquistas import catalogo
from kyron.conquistas.catalogo import Catalogo, ConquistaInfo
from kyron.conquistas.ubisoft import locais
from kyron.conquistas.ubisoft.spool import PREFIXO
from kyron.conquistas.saneamento import limpo
from kyron.utils.gravar_atomico import gravar_atomico

_ZIP_MAXIMO = 20 * 1024 * 1024
_ENTRADAS_MAXIMAS = 2000
# O que se lê de um ZIP, já expandido: 180 KB adulterados viram centenas de MB.
_EXPANDIDO_MAXIMO = 64 * 1024 * 1024
_LOC_MAXIMO = 1024 * 1024
# O mesmo teto dos ícones baixados (`icones._MAX_BYTES`).
_PNG_MAXIMO = 512 * 1024
_ID_MAXIMO = 2**31
_LOC = re.compile(r"([A-Za-z]{2}(?:-[A-Za-z0-9]{2,4})?)_loc\.txt")
_PNG = re.compile(r"([0-9]{1,10})\.png", re.IGNORECASE)
_ID = re.compile(r"[0-9]{1,10}")
_ERROS_DO_ZIP = (
    OSError,
    zipfile.BadZipFile,
    zipfile.LargeZipFile,
    RuntimeError,
    NotImplementedError,
    EOFError,
    zlib.error,
    ValueError,
)


class _Ilegivel(Exception):
    """O ZIP não serve: grande demais, com entradas demais ou sem nenhum idioma legível."""


def chave(produto: str) -> str:
    return f"ubisoft-{produto}"


def pasta_dos_icones(produto: str) -> Path:
    return shared.conquistas_cache_dir / "ubisoft" / produto


def _ler_entrada(arquivo: zipfile.ZipFile, info: zipfile.ZipInfo, teto: int) -> Optional[bytes]:
    if info.file_size > teto:
        return None
    with arquivo.open(info) as entrada:
        dados = entrada.read(teto + 1)
    return dados if len(dados) <= teto else None


def _linhas_do_loc(dados: bytes) -> dict[int, tuple[str, str]]:
    conquistas: dict[int, tuple[str, str]] = {}
    for linha in dados.decode("utf-8-sig", errors="replace").splitlines():
        partes = linha.split("\t", 2)
        if len(partes) != 3 or not _ID.fullmatch(partes[0].strip()):
            continue
        id_ = int(partes[0].strip())
        if 0 < id_ <= _ID_MAXIMO and id_ not in conquistas:
            conquistas[id_] = (limpo(partes[1]), limpo(partes[2]))
    return conquistas


def _escolher(idiomas: dict[str, dict[int, tuple[str, str]]]) -> dict[int, tuple[str, str]]:
    por_nome = {nome.casefold(): conquistas for nome, conquistas in idiomas.items()}
    for preferido in idioma.preferidos_ubisoft():
        if por_nome.get(preferido):
            return por_nome[preferido]
    for nome in sorted(por_nome):
        if por_nome[nome]:
            return por_nome[nome]
    return {}


def _gravar_icone(destino: Path, dados: bytes) -> bool:
    """Grava como `icones._resolver`: duas varreduras podem gravar o mesmo ícone."""
    try:
        gravar_atomico(destino, dados, outro_igual_basta=True)
    except OSError as erro:
        logging.info("Ícone de conquista da Ubisoft não gravado: %s", type(erro).__name__)
        return False
    return True


def _montar(produto: str, caminho: Path, gravado_em: int) -> Catalogo:
    if caminho.stat().st_size > _ZIP_MAXIMO:
        raise _Ilegivel("ZIP grande demais")
    idiomas: dict[str, dict[int, tuple[str, str]]] = {}
    pngs: dict[int, zipfile.ZipInfo] = {}
    icones: dict[int, str] = {}
    restam = _EXPANDIDO_MAXIMO
    with zipfile.ZipFile(caminho) as arquivo:
        entradas = arquivo.infolist()
        if len(entradas) > _ENTRADAS_MAXIMAS:
            raise _Ilegivel("entradas demais")
        for entrada in entradas:
            # Só nomes simples: nada de pasta, `..` ou barra casa com os dois padrões.
            if achado := _LOC.fullmatch(entrada.filename):
                dados = _ler_entrada(arquivo, entrada, min(_LOC_MAXIMO, restam))
                if dados is None:
                    logging.info("Catálogo de conquistas da Ubisoft: idioma grande demais; ignorado")
                    continue
                restam -= len(dados)
                idiomas[achado.group(1)] = _linhas_do_loc(dados)
            elif achado := _PNG.fullmatch(entrada.filename):
                pngs[int(achado.group(1))] = entrada
        conquistas = _escolher(idiomas)
        if not conquistas:
            raise _Ilegivel("sem idioma legível")
        # Um ícone por vez, só os das conquistas do idioma escolhido, direto para o disco.
        for id_ in sorted(conquistas.keys() & pngs.keys()):
            dados = _ler_entrada(arquivo, pngs[id_], min(_PNG_MAXIMO, restam))
            if dados is None:
                logging.info("Catálogo de conquistas da Ubisoft: ícone grande demais; ignorado")
                continue
            restam -= len(dados)
            destino = pasta_dos_icones(produto) / f"{id_}.png"
            if _gravar_icone(destino, dados):
                icones[id_] = str(destino)
    infos = (
        ConquistaInfo(f"{PREFIXO}{id_}", titulo or str(id_), descricao, icones.get(id_, ""), "", False)
        for id_, (titulo, descricao) in sorted(conquistas.items())
    )
    # A data do ZIP, não a de agora: é ela que diz se ele mudou, mesmo com o relógio errado.
    return Catalogo(tuple(infos), gravado_em, False)


def obter(produto: str) -> tuple[Optional[Catalogo], bool]:
    """O catálogo do produto e se foi refeito agora. Nunca levanta. Refaz só quando a data do ZIP não é a do guardado (o Ubisoft Connect o regrava ao fechar o jogo); sem ZIP, ou com ZIP ruim, vale o guardado."""
    guardado = catalogo.em_cache(chave(produto))
    try:
        caminho = locais.pacote(produto)
        if caminho is None:
            return guardado, False
        gravado_em = int(caminho.stat().st_mtime)
        if guardado is not None and guardado.obtido_em == gravado_em:
            return guardado, False
        novo = _montar(produto, caminho, gravado_em)
        catalogo.guardar(chave(produto), novo)
        return novo, True
    except (_Ilegivel, *_ERROS_DO_ZIP) as erro:
        logging.info("Catálogo de conquistas da Ubisoft ilegível (%s): %s", produto, type(erro).__name__)
        return guardado, False
    except Exception:  # pylint: disable=broad-exception-caught
        logging.warning("Falha ao montar o catálogo de conquistas da Ubisoft (%s)", produto, exc_info=True)
        return guardado, False
