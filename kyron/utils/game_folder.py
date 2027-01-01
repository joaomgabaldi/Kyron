# game_folder.py
#
# Copyright 2026 joaomgabaldi
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program.  If not, see <http://www.gnu.org/licenses/>.
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""Onde fica um jogo, a partir do comando que o abre: o único lugar que responde isso.

* :func:`pasta_do_jogo`: a raiz do jogo, para vigiar processos e medir o tamanho; "" sem certeza.
* :func:`game_folder`: a pasta do que o comando abre, para o botão "abrir a pasta" e a busca de arquivos.

Só três tipos de comando dizem: o clássico, que nomeia o executável; o empacotado (Microsoft Store / Game Pass), cujo AUMID leva à pasta que o Windows registra; e o atalho do GOG Galaxy, que a traz em ``/path="..."``. O resto (``steam://``, URIs de Epic e GOG, ``steam.exe -applaunch``, ``.lnk`` do Menu Iniciar) pede a outro programa que abra o jogo: a pasta desse programa não é a do jogo.
"""

import itertools
import logging
import os
import re
import winreg
from typing import Optional

from kyron.utils.run_executable import aumid_from_command

# Os caminhos do comando, entre aspas ou soltos, na ordem em que aparecem ("o último executável é o jogo").
# Um caminho solto para no espaço, pois não se distingue dos argumentos.
_PATH = re.compile(
    r'"(?P<quoted>[A-Za-z]:[\\/][^"]*)"'
    r'|(?<!\S)(?P<bare>[A-Za-z]:[\\/][^\s"]*)(?!\S)'
)

# `.lnk` e `.url` ficam de fora: são ponteiros, e a pasta deles é o Menu Iniciar, não o jogo.
_LAUNCHABLE_SUFFIXES = (".exe", ".bat", ".cmd", ".com")

# Os programas das lojas que abrem um jogo por outro: seguem abertos depois dele, então nem o processo nem a pasta deles valem como o jogo.
CLIENTES_DE_LOJA = frozenset(
    {
        "steam.exe", "epicgameslauncher.exe", "upc.exe", "ubisoftconnect.exe", "ubisoftgamelauncher.exe", "eadesktop.exe",
        "ealauncher.exe", "origin.exe", "galaxyclient.exe", "battle.net.exe", "battle.net launcher.exe", "xboxpcapp.exe",
        "riotclientservices.exe",
    }
)
# O nome do cliente em qualquer forma do comando: entre aspas, depois do `start`, ou num caminho com espaços e sem aspas. Dentro de aspas,
# depois de um espaço, é só o fim do nome de outro programa ("Meu Origin.exe").
_NOMES_DE_CLIENTE = "|".join(map(re.escape, sorted(CLIENTES_DE_LOJA)))
_CLIENTE = re.compile(
    rf'(?:^|[\\/"])(?:{_NOMES_DE_CLIENTE})(?=["\s]|$)|\s(?:{_NOMES_DE_CLIENTE})(?=\s|$)', re.IGNORECASE
)
# A pasta do jogo no atalho do GOG Galaxy. Só em disco local: um caminho de rede faria o Windows conectar à máquina e enviar as credenciais.
_PASTA_DO_GALAXY = re.compile(
    r'"/path=(?P<inteiro>[A-Za-z]:[\\/][^"]*)"|/path="(?P<aspas>[A-Za-z]:[\\/][^"]*)"|/path=(?P<solto>[A-Za-z]:[\\/][^\s"]*)',
    re.IGNORECASE,
)

# Uma subchave por nome completo de pacote (``Name_Version_Architecture_ResourceId_PublisherId``), com a pasta de instalação.
_PACKAGES_KEY = (
    r"Software\Classes\Local Settings\Software\Microsoft\Windows"
    r"\CurrentVersion\AppModel\Repository\Packages"
)


# Pastas que guardam muitos jogos: vigiá-las contaria os processos dos outros como tempo deste, então valem como "sem pasta".
_CONTAINER_DIRS = frozenset(
    {
        "program files",
        "program files (x86)",
        "games",
        "gog games",
        "steamlibrary",
        "steamapps",
        "common",
        "xboxgames",
        "windowsapps",
    }
)
_PROGRAM_FILES_DIRS = frozenset({"program files", "program files (x86)"})
# Pastas que guardam uma biblioteca inteira: quem tem uma dentro é onde os jogos moram, não um jogo. Subconjunto de
# `_CONTAINER_DIRS` de propósito: um nome ambíguo como "common" ou "games" apareceria dentro de algum jogo.
_LIBRARY_DIRS = frozenset({"steamapps", "xboxgames", "windowsapps"})

# Pasta do Windows, do ambiente e não fixa: nenhum jogo mora nela, e os hosts do sistema dividem a identidade do pacote com o jogo.
PASTA_DO_WINDOWS = os.path.join(os.environ.get("SystemRoot", "C:\\Windows"), "").replace("/", "\\").casefold()


def eh_cliente_de_loja(comando: str) -> bool:
    """O comando passa pelo programa de uma loja? Só olha o texto."""
    return bool(_CLIENTE.search(comando or ""))


def game_folder(command: str) -> Optional[str]:
    """A pasta para a qual o comando aponta, ou None. Só devolve pasta que existe: jogo desinstalado ou movido não tem pasta a oferecer."""
    if not (command := (command or "").strip()):
        return None

    if aumid := aumid_from_command(command):
        return _package_folder(aumid)

    alvo = _alvo_do_comando(command)
    if os.path.isfile(alvo):
        return os.path.dirname(alvo)
    return alvo if os.path.isdir(alvo) else None


def pasta_do_jogo(comando: str) -> str:
    """A raiz do jogo que o comando abre, ou "" sem certeza: vigiar a pasta errada credita processo alheio como tempo de jogo, e
    medi-la diz que o jogo ocupa uma biblioteca inteira.

    Não exige que a pasta exista. É "" também a pasta ampla demais (raiz do disco, Program Files) e a de uma loja.
    """
    comando = (comando or "").strip()
    if aumid := aumid_from_command(comando):
        pasta = _package_folder(aumid) or ""
    elif eh_cliente_de_loja(comando):
        pasta = _pasta_do_galaxy(comando)
    else:
        alvo = _alvo_do_comando(comando, do_processo=True)
        pasta = _game_root(os.path.dirname(alvo) if _eh_executavel(alvo) else alvo)
    return pasta if _vigiavel(pasta) and not _de_loja(pasta) else ""


def _pasta_do_galaxy(comando: str) -> str:
    if not (achado := _PASTA_DO_GALAXY.search(comando)):
        return ""
    pasta = barras_do_windows(os.path.normpath(achado["inteiro"] or achado["aspas"] or achado["solto"]))
    return pasta if _vigiavel(pasta) else ""


def _eh_executavel(caminho: str) -> bool:
    return caminho.casefold().endswith(_LAUNCHABLE_SUFFIXES)


def _alvo_do_comando(command: str, do_processo: bool = False) -> str:
    """O executável que o comando abre, a pasta de trabalho quando ele não traz o caminho do executável, ou "".

    ``do_processo``: o que vai aparecer na lista de processos. Num emulador (``"dosbox.exe" "DOOM.BAT"``) é ele, e não o jogo que recebe.
    """
    if eh_cliente_de_loja(command):
        return _pasta_do_galaxy(command)

    candidates = []
    for match in _PATH.finditer(command):
        if quoted := match.group("quoted"):
            candidates.append(quoted)
        elif _eh_executavel(match.group("bare")):
            # Caminho solto só vale inteiro: cortado no espaço ("C:\Games\Halo"), viraria a pasta de um vizinho.
            candidates.append(match.group("bare"))

    # O executável do jogo vem depois do que o precede (título do `start`, `/D`) e antes de argumentos que também são caminhos.
    launchable = [candidate for candidate in candidates if _eh_executavel(candidate)]
    if do_processo:
        exes = [candidate for candidate in launchable if candidate.casefold().endswith(".exe")]
        launchable = [exe for exe in exes if f'"{exe}"' in command] or exes or launchable
    if launchable:
        # Nenhum no disco: o jogo se foi, e a `/D` ou um caminho de configuração nos argumentos não é a pasta dele.
        return barras_do_windows(next(filter(os.path.isfile, reversed(launchable)), launchable[-1]))

    # Sem executável absoluto (forma do importador, `start "" /D "<workdir>" "game.exe"`): a primeira pasta existente é a de trabalho.
    return next((barras_do_windows(c) for c in candidates if os.path.isdir(c)), "")


# Quantos níveis subir atrás da raiz do jogo; só impede um caminho malformado de andar para sempre.
_MAX_ROOT_WALK = 8


def _game_root(directory: str) -> str:
    """A pasta do próprio jogo, subindo para fora de subpastas de launcher ou engine.

    O comando aponta para quem inicia o jogo, muitas vezes fora da raiz (Poppy Playtime: ``PlaytimeLauncher\\PlaytimeLauncher.exe`` com os capítulos em pastas irmãs; Battlefield 6: ``SP\\bf6.exe``; Unreal: ``Binaries\\Win64``). Sobe até a primeira pasta com desinstalador, ou até a que tem um contêiner conhecido de jogos como pai; "" se nenhuma for alcançada (adivinhar mediria o jogo errado ou vigiaria jogos alheios).
    """
    if not directory:
        return ""

    current = os.path.normpath(directory)
    below = ""  # the folder one level under `current` on the way up
    for _ in range(_MAX_ROOT_WALK):
        parent = os.path.dirname(current)
        if parent == current:
            return ""  # hit the drive root without ever finding a root marker
        if tem_desinstalador(current):
            return barras_do_windows(current)
        container = os.path.basename(parent).casefold()
        if container in _CONTAINER_DIRS:
            # Program Files guarda editoras tanto quanto jogos (`Epic Games`, `EA Games`, `Rockstar Games`, cujo launcher
            # fica na bandeja depois do jogo): lá a raiz é o segundo nível.
            # shortcut: um jogo direto em Program Files, com o exe dois níveis abaixo e sem desinstalador, vigia a subpasta e não a raiz.
            if container in _PROGRAM_FILES_DIRS and below:
                current = below
            # Barras invertidas na saída: é o formato dos caminhos dos processos.
            return barras_do_windows(current)
        below, current = current, parent
    return ""


def tem_desinstalador(directory: str) -> bool:
    """``directory`` foi instalada como um programa só, e não guarda vários?

    ``unins000.exe`` é do Inno Setup (repacks, instaladores offline da GOG), ``uninstall.exe`` do NSIS e ``__Installer``
    é o que o app da EA deixa na raiz do jogo. Uma pasta de editora guarda os instaladores dos jogos, não o próprio.
    """
    try:
        with os.scandir(directory) as entries:
            return any(
                entry.name.casefold() == "__installer"
                or (
                    entry.name.casefold().startswith("unins")
                    and entry.name.casefold().endswith(".exe")
                )
                for entry in entries
            )
    except OSError:
        return False


def _vigiavel(directory: str) -> bool:
    if not directory:
        return False

    # Renormalizado aqui: o `normpath` reintroduz barras normais no build da versão anterior, e o teste de `PASTA_DO_WINDOWS` compararia convenções diferentes.
    resolved = barras_do_windows(os.path.normpath(directory))
    _drive, tail = os.path.splitdrive(resolved)
    if not tail.strip("\\/"):
        return False  # a drive root matches every process on the disk
    if os.path.basename(resolved).casefold() in _CONTAINER_DIRS:
        return False
    # Nenhum jogo mora na pasta do Windows, e os hosts do shell que moram contariam como tempo de jogo para sempre.
    return not resolved.casefold().startswith(PASTA_DO_WINDOWS)


def _de_loja(directory: str) -> bool:
    """A pasta guarda uma biblioteca inteira ou o programa de uma loja: é onde os jogos moram, não um jogo."""
    try:
        with os.scandir(directory) as entries:
            return any(
                entry.name.casefold() in CLIENTES_DE_LOJA
                or (entry.name.casefold() in _LIBRARY_DIRS and entry.is_dir())
                for entry in entries
            )
    except OSError:
        # Ilegível: quem vai medir descobre a mesma coisa e devolve zero.
        return False


def _package_folder(aumid: str) -> Optional[str]:
    """A pasta de instalação do pacote de um AUMID.

    O registro usa o nome completo (com versão, arquitetura e recurso no meio), não a família
    (``Name_PublisherId``): percorre os pacotes e casa pelas duas pontas.
    """
    family = aumid.split("!", 1)[0]
    name, _sep, publisher = family.rpartition("_")
    if not name or not publisher:
        return None

    prefix = (name + "_").casefold()
    suffix = ("_" + publisher).casefold()

    # Uma família pode ter vários pacotes: de recursos (``split.language-pt``, sem executável) e versões antigas. Pula os primeiros e prefere o mais novo.
    best: Optional[tuple[tuple[int, ...], str]] = None
    try:
        packages = winreg.OpenKey(winreg.HKEY_CURRENT_USER, _PACKAGES_KEY)
    except OSError:
        logging.debug("No package repository in the registry")
        return None

    with packages:
        for index in itertools.count():
            try:
                full_name = winreg.EnumKey(packages, index)
            except OSError:
                break  # fim da lista

            folded = full_name.casefold()
            if not (folded.startswith(prefix) and folded.endswith(suffix)):
                continue

            middle = full_name[len(prefix) : len(full_name) - len(suffix)].split("_")
            if len(middle) != 3 or middle[2].casefold().startswith("split."):
                continue

            try:
                with winreg.OpenKey(packages, full_name) as package:
                    root = winreg.QueryValueEx(package, "PackageRootFolder")[0]
            except OSError:
                continue

            if not root or not os.path.isdir(root):
                continue

            try:
                version = tuple(int(part) for part in middle[0].split("."))
            except ValueError:
                version = ()

            if best is None or version > best[0]:
                best = (version, root)

    return barras_do_windows(best[1]) if best else None


def barras_do_windows(directory: str) -> str:
    """``directory`` no formato do shell do Windows.

    A versão anterior (GTK) rodava no MSYS2, onde `os.path.dirname` devolvia barra normal, que o Explorer não abre;
    as bibliotecas gravadas por ela ainda guardam esses caminhos.
    """
    return directory.replace("/", "\\")


def open_folder(directory: str) -> bool:
    if not directory:
        return False

    logging.info("Opening folder `%s`", directory)
    try:
        os.startfile(directory)  # type: ignore[attr-defined]  # Windows-only
    except OSError:
        logging.exception("Could not open folder `%s`", directory)
        return False
    return True
