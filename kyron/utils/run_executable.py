# run_executable.py
#
# Copyright 2023 kramo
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

import ctypes
import logging
import os
import re
import subprocess
import threading
from ctypes import wintypes
from collections.abc import Callable
from typing import Optional

from kyron import shared
from kyron.utils import win32

# O que o `cmd` devolve quando o `start` não achou o arquivo, foi barrado ou não tem quem o abra. Só estes: um código desconhecido
# não prova que o jogo ficou sem abrir, e encerraria uma sessão de verdade.
_FALHAS_DO_START = frozenset({2, 3, 5, 1155, 9009, 9059})
_RECUSADO = 1223  # ERROR_CANCELLED: a pessoa respondeu "Não" ao pedido de administrador
# O programa de um comando que começa pelo próprio caminho. Com espaços e sem aspas, vale até a primeira extensão de programa.
_PROGRAMA = re.compile(r'"?([A-Za-z]:[\\/][^"]*?\.(?:exe|bat|cmd|com))(?=["\s]|$)', re.IGNORECASE)
_NOME_DO_PROGRAMA = re.compile(r'([^\\/"]+\.(?:exe|bat|cmd|com))"|([^\\/"\s]+\.(?:exe|bat|cmd|com))(?=\s|$)', re.IGNORECASE)


def _para_o_log(comando: str) -> str:
    """Só o programa (ou o tipo do endereço): os argumentos podem trazer senha ou token, e o log é mandado a outras pessoas."""
    if aumid := aumid_from_command(comando):
        return aumid
    if nome := _NOME_DO_PROGRAMA.search(comando):
        return nome[1] or nome[2]
    endereco = re.search(r"[\w.+-]+://", comando)
    return endereco[0] if endereco else "?"


def _nao_abriu(comando: str, codigo: int) -> bool:
    """O código de saída do `cmd` diz que o jogo nem abriu? Chamado direto (sem `start`), o código é o do jogo: aí só conta o programa que sumiu."""
    if codigo == 0:
        return False
    if codigo == _RECUSADO:
        return True
    comando = comando.strip()
    if re.match(r"start\s", comando, re.IGNORECASE):
        if re.search(r"\s/w(ait)?\s", comando, re.IGNORECASE):
            return False
        # 1: a pessoa recusou o administrador que o Windows pede por causa de uma marca no próprio .exe (um programa aberto dá 0).
        return codigo in _FALHAS_DO_START or (codigo == 1 and _NOME_DO_PROGRAMA.search(comando) is not None)
    programa = _PROGRAMA.match(comando)
    return programa is not None and not os.path.isfile(programa[1])


def run_executable(
    executable: str, run_as_admin: bool = False, ao_falhar: Optional[Callable[[], None]] = None
) -> None:
    """Abre o jogo. Levanta `OSError` se o Windows recusa o comando na hora; o que só se sabe depois (pedido de administrador recusado,
    programa que sumiu) chega por ``ao_falhar``, chamado noutra thread.
    """
    if run_as_admin:
        _run_elevated(executable, ao_falhar)
        return

    logging.info("Launching `%s`", _para_o_log(executable))
    # CREATE_NO_WINDOW esconde o console do cmd.exe do shell=True; CREATE_NEW_PROCESS_GROUP solta o jogo do Ctrl+C do app.
    # pylint: disable=consider-using-with
    processo = subprocess.Popen(
        executable,
        cwd=shared.home,
        shell=True,
        creationflags=(
            subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW  # type: ignore
        ),
    )

    threading.Thread(
        target=lambda: _conferir(executable, processo.wait(), ao_falhar), name="abertura-do-jogo", daemon=True
    ).start()


def _conferir(comando: str, codigo: int, ao_falhar: Optional[Callable[[], None]]) -> None:
    if _nao_abriu(comando, codigo):
        logging.warning("`%s` did not open (code %s)", _para_o_log(comando), codigo)
        if ao_falhar is not None:
            ao_falhar()


def _run_elevated(executable: str, ao_falhar: Optional[Callable[[], None]]) -> None:
    """Abre o jogo elevado (pede o UAC), numa thread daemon porque o prompt bloqueia até ser respondido.

    UWP / Game Pass: ``runas`` no item ``shell:AppsFolder``, que mantém a identidade do pacote (elevar o .exe
    solto não abre nada). Jogos comuns passam por um ``cmd /c`` elevado, cujos filhos herdam o token.
    """
    threading.Thread(
        target=_elevate_worker, args=(executable, ao_falhar), daemon=True
    ).start()


def _elevate_worker(executable: str, ao_falhar: Optional[Callable[[], None]] = None) -> None:
    if aumid := aumid_from_command(executable):
        codigo = _shell_execute_runas(f"shell:AppsFolder\\{aumid}", None, None, 1)
    else:
        # As aspas externas são as do `shell=True` normal: sem elas, um comando com dois pares de aspas cai na regra do cmd
        # que tira a primeira e a última e se parte ao meio.
        codigo = _shell_execute_runas(str(win32.pasta_do_sistema() / "cmd.exe"), f'/c "{executable}"', str(shared.home), 0)
    _conferir(executable, codigo, ao_falhar)


# Mesma classe de caracteres que o importador valida (`importer/shortcuts_source.py`); aspas, espaço ou argumento encerram o AUMID.
_AUMID_CHARS = re.compile(r"[\w.!+\-]+")

# Sem diferenciar maiúsculas, como o shell. Regex e não casefold: o casefold pode mudar o tamanho do texto e as posições.
_MARKER_RE = re.compile(re.escape("shell:AppsFolder\\"), re.IGNORECASE)


def aumid_from_command(executable: str) -> str:
    """O AUMID de um comando ``...shell:AppsFolder\\<AUMID>``; "" para qualquer outro (o teste de "jogo da Microsoft Store").

    Só o AUMID, sem as aspas e argumentos que o comando pode ter (um ``.url`` importa como
    ``start "" "shell:AppsFolder\\PFN!App"``): com a aspa, a elevação via ``ShellExecuteEx`` falhava.
    Não exige a forma ``PFN!AppId`` de propósito: o importador cai num id de agrupamento sem ``!`` quando não resolve.
    """
    found = _MARKER_RE.search(executable)
    if found is None:
        return ""

    match = _AUMID_CHARS.match(executable, found.end())
    return match.group() if match else ""


def _shell_execute_runas(file_, params, directory, show) -> int:
    """O código de saída do processo elevado (espera por ele); `_RECUSADO` se o Windows não o abriu, 0 se não há processo a esperar."""

    class SHELLEXECUTEINFOW(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("fMask", ctypes.c_ulong),
            ("hwnd", wintypes.HWND),
            ("lpVerb", wintypes.LPCWSTR),
            ("lpFile", wintypes.LPCWSTR),
            ("lpParameters", wintypes.LPCWSTR),
            ("lpDirectory", wintypes.LPCWSTR),
            ("nShow", ctypes.c_int),
            ("hInstApp", wintypes.HINSTANCE),
            ("lpIDList", ctypes.c_void_p),
            ("lpClass", wintypes.LPCWSTR),
            ("hkeyClass", wintypes.HKEY),
            ("dwHotKey", wintypes.DWORD),
            ("hIconOrMonitor", wintypes.HANDLE),
            ("hProcess", wintypes.HANDLE),
        ]

    see_mask_invokeidlist = 0x0000000C  # resolve os verbos do link via IContextMenu
    see_mask_nocloseprocess = 0x00000040  # devolve o processo, para saber se o comando falhou
    see_mask_noasync = 0x00000100  # termina antes de retornar
    coinit_apartmentthreaded = 0x2

    ole32 = ctypes.windll.ole32  # type: ignore
    # INVOKEIDLIST (IContextMenu) precisa de COM nesta thread
    hresult = ole32.CoInitializeEx(None, coinit_apartmentthreaded)
    try:
        info = SHELLEXECUTEINFOW()
        info.cbSize = ctypes.sizeof(info)
        info.fMask = see_mask_invokeidlist | see_mask_noasync | see_mask_nocloseprocess
        info.lpVerb = "runas"
        info.lpFile = file_
        info.lpParameters = params
        info.lpDirectory = directory
        info.nShow = show

        logging.info("Launching elevated `%s`", file_)
        if not ctypes.windll.shell32.ShellExecuteExW(ctypes.byref(info)):  # type: ignore
            # Falha ou UAC cancelado
            return _RECUSADO
    finally:
        if hresult in (0, 1):  # S_OK / S_FALSE: o COM é nosso
            ole32.CoUninitialize()

    if not info.hProcess:
        return 0
    try:
        codigo = wintypes.DWORD()
        win32.kernel32.WaitForSingleObject(info.hProcess, 0xFFFFFFFF)
        return codigo.value if win32.kernel32.GetExitCodeProcess(info.hProcess, ctypes.byref(codigo)) else 0
    finally:
        win32.kernel32.CloseHandle(info.hProcess)
