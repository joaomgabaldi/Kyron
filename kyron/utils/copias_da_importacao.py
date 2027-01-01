# copias_da_importacao.py
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""A cópia da biblioteca feita antes de cada importação que muda algo: os registros dos jogos, as sessões e o PlayStation, sem imagens.

Guarda as últimas `_GUARDADAS`, um .zip por importação. Voltar a uma delas é agendado (`restaurar`) e acontece na abertura
seguinte (`aplicar_agendada`, chamada por `backup.aplicar_pendente`), antes de a biblioteca ser lida: com o app aberto, a próxima gravação de um jogo cobriria o que
voltou. A troca é inteira ou nenhuma, e o estado de antes dela vira também uma cópia.
"""

import json
import logging
import re
import shutil
import zipfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Optional
from uuid import uuid4

from kyron import shared
from kyron.store.managers import async_manager
from kyron.utils.gravar_atomico import apagar_insistindo, copiar_atomico, gravar_atomico, insistir, trocar_insistindo
from kyron.utils.ler_json import ler_texto

_GUARDADAS = 5
# As sessões do PlayStation antes dos totais: com uma sincronização entre as duas cópias, o tempo fica sem data, nunca dobrado.
_SOLTOS = ("sessions.jsonl", "playstation_sessions.jsonl", "playstation.json")
_NOME = re.compile(r"(\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2})(?:_(\d+))?\.zip")
_REGISTRO = re.compile(r"games/[A-Za-z0-9_-]+\.json")
# Bem acima de qualquer biblioteca: um .zip maior que isto, aberto, não foi feito aqui.
_TAMANHO_MAXIMO = 512 * 1024 * 1024
# Em `_antes()`: tudo o que havia já saiu do lugar, e o que estiver nele veio da cópia.
_COMPLETO = ".completo"

# A última tentativa de voltar a uma cópia, na abertura, falhou (a biblioteca ficou como estava).
falhou = False  # pylint: disable=invalid-name


@dataclass(frozen=True)
class Copia:
    nome: str  # o que `restaurar` recebe
    quando: datetime  # hora local
    jogos: int


def _pasta() -> Path:
    return shared.app_dir / "copias_antes_de_importar"


def _agendada() -> Path:
    return _pasta() / "restaurar.txt"


def _nova() -> Path:
    return _pasta() / "nova"


def _antes() -> Path:
    return _pasta() / "antes"


def _nomes() -> list[str]:
    """Da mais nova à mais velha."""
    try:
        nomes = [arquivo.name for arquivo in _pasta().iterdir() if _NOME.fullmatch(arquivo.name)]
    except FileNotFoundError:
        return []
    return sorted(nomes, key=_ordem, reverse=True)


def _ordem(nome: str) -> tuple[str, int]:
    """O instante e, para as do mesmo segundo, a vez."""
    instante, vez = _NOME.fullmatch(nome).groups()
    return instante, int(vez or 1)


def listar() -> list[Copia]:
    """As cópias guardadas, da mais nova à mais velha; a que não abre fica de fora, com uma linha no log."""
    copias = []
    for nome in _nomes():
        try:
            with zipfile.ZipFile(_pasta() / nome) as arquivo:
                jogos = sum(1 for entrada in arquivo.namelist() if _REGISTRO.fullmatch(entrada))
            copias.append(Copia(nome, datetime.strptime(nome[:19], "%Y-%m-%d_%H-%M-%S"), jogos))
        except (OSError, ValueError, zipfile.BadZipFile) as erro:
            logging.warning("Cópia %s ilegível: %s", nome, erro)
    return copias


def guardar(manter: str = "") -> Path:
    """Copia o estado de agora e apaga as cópias que passam do limite, menos ``manter``. Levanta ``OSError``; uma cópia pela metade não fica."""
    async_manager.esperar_gravacoes()
    _pasta().mkdir(parents=True, exist_ok=True)
    agora = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    vez = max((n for instante, n in map(_ordem, _nomes()) if instante == agora), default=0) + 1
    destino = _pasta() / (f"{agora}.zip" if vez == 1 else f"{agora}_{vez}.zip")
    temporario = destino.with_name(f"{destino.name}.{uuid4().hex}.tmp")
    # Um arquivo alheio na pasta ("x - Copia.json") faria a cópia ser recusada na volta.
    entradas = [(arquivo, f"games/{arquivo.name}") for arquivo in sorted(shared.games_dir.glob("*.json"))]
    entradas = [(arquivo, nome) for arquivo, nome in entradas if _REGISTRO.fullmatch(nome)]
    entradas += [(shared.app_dir / nome, nome) for nome in _SOLTOS]
    try:
        with zipfile.ZipFile(temporario, "w", zipfile.ZIP_DEFLATED) as arquivo:
            for caminho, nome in entradas:
                try:
                    arquivo.writestr(nome, insistir(caminho.read_bytes))
                except FileNotFoundError:
                    continue
        trocar_insistindo(temporario, destino)
    finally:
        temporario.unlink(missing_ok=True)
    for velha in [nome for nome in _nomes() if nome != manter][_GUARDADAS - (1 if manter else 0) :]:
        try:
            apagar_insistindo(_pasta() / velha)
        except OSError as erro:
            logging.warning("Cópia antiga %s não apagada: %s", velha, erro)
    return destino


def _conferir(arquivo: zipfile.ZipFile) -> None:
    """Levanta ``ValueError`` se a cópia tem algo além do que `guardar` põe, ou está danificada."""
    total = 0
    for entrada in arquivo.infolist():
        if entrada.filename not in _SOLTOS and not _REGISTRO.fullmatch(entrada.filename):
            raise ValueError(f"entrada inesperada: {entrada.filename!r}")
        total += entrada.file_size
    if total > _TAMANHO_MAXIMO:
        raise ValueError("cópia grande demais")
    if len(set(arquivo.namelist())) != len(arquivo.namelist()):
        raise ValueError("entrada repetida")
    for entrada in arquivo.infolist():
        conteudo = arquivo.read(entrada)  # confere também o CRC
        if entrada.filename.endswith(".json"):
            json.loads(conteudo)


def _abrir_e_conferir(nome: str) -> zipfile.ZipFile:
    if not _NOME.fullmatch(nome):
        raise ValueError(f"não é o nome de uma cópia: {nome!r}")
    try:
        arquivo = zipfile.ZipFile(_pasta() / nome)
    except zipfile.BadZipFile as erro:
        raise ValueError(str(erro)) from erro
    try:
        _conferir(arquivo)
    except (zipfile.BadZipFile, RecursionError, NotImplementedError, RuntimeError) as erro:
        arquivo.close()
        raise ValueError(str(erro)) from erro
    except BaseException:
        arquivo.close()
        raise
    return arquivo


def restaurar(nome: str) -> None:
    """Confere a cópia e agenda a volta a ela: quem chama reinicia o app em seguida.

    Levanta ``ValueError`` (cópia danificada ou nome que não é de uma) ou ``OSError``; nada muda na biblioteca.
    """
    _abrir_e_conferir(nome).close()
    gravar_atomico(_agendada(), nome)


def cancelar() -> None:
    """Desiste da volta agendada. Levanta ``OSError``."""
    apagar_insistindo(_agendada())


def _itens() -> tuple[str, ...]:
    return ("games", *_SOLTOS)


def _desfazer() -> None:
    """Devolve ao lugar o que uma troca interrompida tirou. Levanta ``OSError``."""
    from kyron.utils.backup import _por_de_volta  # noqa: PLC0415  (importa este módulo)

    antes = _antes()
    if not antes.is_dir():
        return
    if (antes / _COMPLETO).exists():
        for nome in _itens():
            no_lugar = shared.app_dir / nome
            if no_lugar.is_dir():
                shutil.rmtree(no_lugar)
            else:
                apagar_insistindo(no_lugar)
        # Feita a limpeza, a marca não vale mais: outra queda daqui em diante não pode apagar o que já voltou.
        apagar_insistindo(antes / _COMPLETO)
    for nome in _itens():
        if (antes / nome).exists():
            _por_de_volta(antes / nome, shared.app_dir / nome)
    shutil.rmtree(antes, ignore_errors=True)


def aplicar_agendada() -> Optional[bool]:
    """Na abertura, antes de carregar a biblioteca. ``None``: nada agendado. ``True``: voltou à cópia. ``False``: falhou, e tudo ficou como estava.

    Levanta ``OSError`` se os dados de uma troca interrompida ainda não puderam voltar ao lugar: a biblioteca não pode ser aberta."""
    global falhou  # pylint: disable=global-statement
    falhou = False
    _desfazer()
    if not _agendada().is_file():
        return None
    try:
        nome = ler_texto(_agendada()).strip()
        shutil.rmtree(_nova(), ignore_errors=True)
        with _abrir_e_conferir(nome) as arquivo:
            (_nova() / "games").mkdir(parents=True)
            arquivo.extractall(_nova())
        guardar(manter=nome)
        _trocar()
    except Exception:  # pylint: disable=broad-exception-caught
        logging.exception("Não foi possível voltar à cópia de antes da importação")
        falhou = True
        _desfazer()
    finally:
        shutil.rmtree(_nova(), ignore_errors=True)
        try:
            cancelar()
        except OSError:
            logging.exception("Não foi possível apagar o agendamento da cópia")
    return not falhou


def _trocar() -> None:
    antes, nova = _antes(), _nova()
    antes.mkdir()
    for nome in _itens():
        if (shared.app_dir / nome).exists():
            trocar_insistindo(shared.app_dir / nome, antes / nome)
    (antes / _COMPLETO).touch()
    for nome in _itens():
        if (nova / nome).exists():
            trocar_insistindo(nova / nome, shared.app_dir / nome)
    # O que não é registro (os `.corrompido`, postos de lado) não entra nas cópias: fica. Copiado, para `antes` seguir inteira até o fim.
    for sobra in (antes / "games").iterdir() if (antes / "games").is_dir() else ():
        if sobra.is_file() and sobra.suffix != ".tmp" and not _REGISTRO.fullmatch(f"games/{sobra.name}"):
            copiar_atomico(sobra, shared.games_dir / sobra.name)
    # A troca deu certo: daqui em diante `antes` é descarte, e sem a pasta com este nome nada o devolve.
    lixo = antes.with_name(f"lixo-{uuid4().hex}")
    trocar_insistindo(antes, lixo)
    for pasta in _pasta().glob("lixo-*"):
        shutil.rmtree(pasta, ignore_errors=True)
