# process_monitor.py
#
# Copyright 2024 kramo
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

"""Check whether a game is running, by executable name, folder or package, to track its playtime.

* :func:`is_process_running`: an executable name.
* :func:`is_process_running_under`: an install folder, at any depth. Needs no configuring and survives hand-offs between executables (``Diablo IV Launcher.exe`` to ``Diablo IV.exe``).
* :func:`is_package_running`: an MSIX/UWP *package family name* (Microsoft Store, Game Pass). They launch through ``shell:AppsFolder\\<AUMID>`` (no process to follow) and every GDK title declares the same ``GameLaunchHelper.exe``, so a name match would confuse two games.

Uses the Toolhelp snapshot API through ``ctypes``: no console-window flash, no dependency.
"""

import ctypes
import logging
import os
from ctypes import wintypes
from typing import Callable, Optional

from kyron.utils import win32
from kyron.utils.game_folder import PASTA_DO_WINDOWS, barras_do_windows

_TH32CS_SNAPPROCESS = 0x00000002
_INVALID_HANDLE = ctypes.c_void_p(-1).value
# Basta para consultar identidade e caminho e, ao contrário de PROCESS_QUERY_INFORMATION, é concedido para processo de
# integridade maior: um jogo elevado ("executar como administrador") segue visível.
_PROCESS_QUERY_LIMITED_INFORMATION = 0x00001000
_ERROR_INSUFFICIENT_BUFFER = 122

_kernel32 = win32.kernel32

# "Não deu para perguntar", ao contrário do None ("perguntei e não tem pacote"): sentinela e não exceção, pois é resultado comum ao percorrer todos os processos.
_UNREADABLE = "\x00unreadable"


def is_process_running(exe_name: str) -> Optional[bool]:
    """True se há um processo com esse executável, None se não deu para listar os processos; ``exe_name`` pode ser nome ou caminho (só o nome é comparado) e o ".exe" é opcional."""
    if not exe_name:
        return False

    name = os.path.basename(exe_name.strip().strip('"'))
    if not name:
        return False

    return _is_running_windows(name)


def _matches(candidate: str, targets: set[str]) -> bool:
    return candidate.casefold() in targets


def _name_variants(name: str) -> set[str]:
    lowered = name.casefold()
    variants = {lowered}
    if lowered.endswith(".exe"):
        variants.add(lowered[: -len(".exe")])
    else:
        variants.add(lowered + ".exe")
    return variants


def _is_running_windows(name: str) -> Optional[bool]:
    targets = _name_variants(name)
    return _any_process(lambda _pid, exe_file: _matches(exe_file, targets))


# Pseudoprocessos idle e system: sem caminho de imagem, e o `OpenProcess` os recusa. Por pid e não por nome (o `szExeFile` varia com o build/idioma).
_PSEUDO_PIDS = frozenset({0, 4})

# Processos do próprio Windows, pelo `szExeFile` do snapshot: todos moram só em %SystemRoot%, e `_process_package_family` os descartaria pelo caminho de qualquer forma; pular antes poupa um `OpenProcess`. Nenhum nome que um jogo possa ter entra aqui (o nome é olhado *antes* da identidade). Não vira filtro positivo: todo título GDK declara o mesmo `GameLaunchHelper.exe`.
_SYSTEM_PROCESS_NAMES = frozenset(
    {
        "system",
        "registry",
        "memory compression",
        "memcompression",
        "smss.exe",
        "csrss.exe",
        "wininit.exe",
        "winlogon.exe",
        "services.exe",
        "lsass.exe",
        "lsaiso.exe",
        "svchost.exe",
        "fontdrvhost.exe",
        "dwm.exe",
        "audiodg.exe",
        "spoolsv.exe",
        "taskhostw.exe",
        "sihost.exe",
        "ctfmon.exe",
        "explorer.exe",
        "conhost.exe",
        "dllhost.exe",
        "runtimebroker.exe",
        "wmiprvse.exe",
        "searchindexer.exe",
        "searchhost.exe",
        "startmenuexperiencehost.exe",
        "shellexperiencehost.exe",
        "applicationframehost.exe",
        "textinputhost.exe",
        "backgroundtaskhost.exe",
        "wudfhost.exe",
        "werfault.exe",
        "smartscreen.exe",
    }
)

# O que a última consulta apurou: pid -> (nome do executável, família do pacote ou None). Refeito do snapshot a cada chamada, não podado: um processo encerrado não permanece.
_package_family_cache: dict[int, tuple[str, Optional[str]]] = {}


def is_package_running(package_family: str) -> Optional[bool]:
    """True se há um processo do pacote MSIX/UWP, None se não deu para listar os processos; ``package_family`` é a parte do AUMID antes do ``!``.

    Perguntar por processo é caro (`OpenProcess` e mais três chamadas) e, com o jogo parado, os ~300 processos eram interrogados a cada 2 s, com o Defender na frente: a janela engasgava. Daí o pré-filtro e este cache.
    A chave é pid *e* nome do executável (o Windows reaproveita pids). Só "não tem pacote" é lembrado; quem tem pacote é perguntado de novo (um pid reciclado entre dois `GameLaunchHelper.exe` casaria pelo nome com outro jogo).
    Um `OpenProcess` recusado não é lembrado (é propriedade da chamada, não do processo): cachear viraria veredicto permanente, e um jogo empacotado nunca visto encerra a sessão.
    """
    global _package_family_cache  # pylint: disable=global-statement

    if not (family := package_family.strip().casefold()):
        return False

    previous = _package_family_cache
    current: dict[int, tuple[str, Optional[str]]] = {}

    def matches(pid: int, exe_file: str) -> bool:
        name = exe_file.casefold()
        if pid in _PSEUDO_PIDS or name in _SYSTEM_PROCESS_NAMES:
            return False
        cached = previous.get(pid)
        if cached is not None and cached[0] == name and cached[1] is None:
            current[pid] = cached
            return False
        found = _process_package_family(pid)
        if found is not _UNREADABLE:
            current[pid] = (name, found)
        return found == family

    running = _any_process(matches)
    # O que a varredura não alcançou é descartado, e essa é a evicção; a cauda não cacheada após um acerto não custa nada.
    _package_family_cache = current
    return running


def is_process_running_under(directory: str) -> Optional[bool]:
    """True se o executável de algum processo em execução está dentro de ``directory``, em qualquer profundidade; None se não deu
    para listar os processos.

    O executável vivo muda na sessão (Call of Duty troca o binário por ``sp23\\sp23-cod.exe`` na campanha; Battlefield 6
    tem um ``bf6.exe`` na raiz e outro em ``SP\\``), mas todos ficam sob a pasta do jogo.
    """
    if not (prefix := _as_path_prefix(directory)):
        return False

    def matches(pid: int, exe_file: str) -> bool:
        # O pré-filtro de `is_package_running`: sem ele cada poll pagava um `OpenProcess` por processo da máquina. Vale aqui porque
        # `game_folder._vigiavel` garante que o prefixo vigiado nunca está sob %SystemRoot%, onde todo nome do conjunto mora.
        if pid in _PSEUDO_PIDS or exe_file.casefold() in _SYSTEM_PROCESS_NAMES:
            return False
        path = _process_path(pid)
        return path is not None and path.casefold().startswith(prefix)

    return _any_process(matches)


def _as_path_prefix(directory: str) -> str:
    """``directory`` como prefixo casefold terminando em exatamente um separador.

    Links e junções são resolvidos antes: ``QueryFullProcessImageNameW`` dá o caminho real, e uma pasta alcançada por
    junção nunca casaria (as do Game Pass passam por duas junções encadeadas).
    """
    if not (cleaned := directory.strip().strip('"')):
        return ""

    try:
        resolved = os.path.realpath(cleaned)
    except (OSError, ValueError):
        return ""

    # O separador final impede ".../Battlefield 1" de casar com ".../Battlefield 11/game.exe".
    return barras_do_windows(os.path.join(resolved, "")).casefold()


def _process_path(pid: int) -> Optional[str]:
    handle = _kernel32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return None
    try:
        return _process_image_path(handle)
    finally:
        _kernel32.CloseHandle(handle)


def _process_package_family(pid: int) -> Optional[str]:
    """A família de pacote de um processo, casefold.

    None para processo sem pacote ou que só hospeda o pacote pelo Windows (a razão da checagem do caminho:
    ``RuntimeBroker.exe`` reporta a família do app que intermedia e vive além dele, inflando o tempo de jogo).
    ``_UNREADABLE`` (distinto de None) se o processo nem abriu: não deve ser cacheado (ver `is_package_running`).
    """
    handle = _kernel32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return _UNREADABLE

    try:
        family = _query_string(_kernel32.GetPackageFamilyName, handle)
        if family is None:
            return None  # unpackaged: APPMODEL_ERROR_NO_PACKAGE
        path = _process_image_path(handle)
        if path and path.casefold().startswith(PASTA_DO_WINDOWS):
            return None
        return family.casefold()
    finally:
        _kernel32.CloseHandle(handle)


def _query_string(function: Callable, handle: int) -> Optional[str]:
    length = ctypes.c_uint32(0)
    if function(handle, ctypes.byref(length), None) != _ERROR_INSUFFICIENT_BUFFER:
        return None
    buffer = ctypes.create_unicode_buffer(length.value)
    if function(handle, ctypes.byref(length), buffer) != 0:
        return None
    return buffer.value


def _process_image_path(handle: int) -> Optional[str]:
    size = wintypes.DWORD(win32.MAX_PATH * 4)
    buffer = ctypes.create_unicode_buffer(size.value)
    if _kernel32.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size)):
        return buffer.value
    return None


def _any_process(predicate: Callable[[int, str], bool]) -> Optional[bool]:
    """True se ``predicate(pid, exe name)`` vale para algum processo, parando no primeiro acerto (snapshot Toolhelp aberto: não pode bloquear).
    None se a lista não pôde ser lida: "não sei" não é "não há".
    """
    try:
        snapshot = _kernel32.CreateToolhelp32Snapshot(_TH32CS_SNAPPROCESS, 0)
        if not snapshot or snapshot == _INVALID_HANDLE:
            logging.warning("Could not enumerate running processes (error %s)", ctypes.get_last_error())
            return None

        try:
            entry = win32.PROCESSENTRY32W()
            entry.dwSize = ctypes.sizeof(win32.PROCESSENTRY32W)
            if not _kernel32.Process32FirstW(snapshot, ctypes.byref(entry)):
                return None
            while True:
                if predicate(entry.th32ProcessID, entry.szExeFile):
                    return True
                if not _kernel32.Process32NextW(snapshot, ctypes.byref(entry)):
                    break
        finally:
            _kernel32.CloseHandle(snapshot)
    except Exception as error:  # pylint: disable=broad-exception-caught
        logging.warning("Could not enumerate running processes: %s", error)
        return None
    return False


