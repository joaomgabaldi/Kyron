# win32.py
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""O `user32` e o `kernel32` do app, com os tipos declarados uma vez só.

Cópias próprias (`ctypes.WinDLL`): os ``argtypes`` de ``ctypes.windll`` valem para todo o processo, e outra biblioteca que
declarasse a mesma função de outro jeito quebraria estas. Os tipos são os do Windows, e não o padrão do ctypes (int de 32 bits):
um handle tem 64, e truncado leria como "sem janela" ou "sem monitor".
"""

import ctypes
import logging
from ctypes import wintypes
from pathlib import Path

MAX_PATH = 260


def pasta_do_sistema() -> Path:
    """A `System32`: um programa do Windows chamado só pelo nome pode ser trocado por um falso na pasta do app ou na atual."""
    pasta = ctypes.create_unicode_buffer(MAX_PATH)
    ctypes.windll.kernel32.GetSystemDirectoryW(pasta, len(pasta))
    return Path(pasta.value)


class MONITORINFOEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", wintypes.RECT),
        ("rcWork", wintypes.RECT),
        ("dwFlags", wintypes.DWORD),
        ("szDevice", wintypes.WCHAR * 32),
    ]


class WINDOWPLACEMENT(ctypes.Structure):
    _fields_ = [
        ("length", wintypes.UINT),
        ("flags", wintypes.UINT),
        ("showCmd", wintypes.UINT),
        ("ptMinPosition", wintypes.POINT),
        ("ptMaxPosition", wintypes.POINT),
        ("rcNormalPosition", wintypes.RECT),
    ]


class DISPLAY_DEVICEW(ctypes.Structure):  # noqa: N801
    _fields_ = [
        ("cb", wintypes.DWORD),
        ("DeviceName", wintypes.WCHAR * 32),
        ("DeviceString", wintypes.WCHAR * 128),
        ("StateFlags", wintypes.DWORD),
        ("DeviceID", wintypes.WCHAR * 128),
        ("DeviceKey", wintypes.WCHAR * 128),
    ]


WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)


class WNDCLASSEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.UINT),
        ("style", wintypes.UINT),
        ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wintypes.HINSTANCE),
        ("hIcon", wintypes.HICON),
        ("hCursor", wintypes.HANDLE),
        ("hbrBackground", wintypes.HBRUSH),
        ("lpszMenuName", wintypes.LPCWSTR),
        ("lpszClassName", wintypes.LPCWSTR),
        ("hIconSm", wintypes.HICON),
    ]


class PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("cntUsage", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD),
        ("th32DefaultHeapID", ctypes.POINTER(ctypes.c_ulong)),
        ("th32ModuleID", wintypes.DWORD),
        ("cntThreads", wintypes.DWORD),
        ("th32ParentProcessID", wintypes.DWORD),
        ("pcPriClassBase", ctypes.c_long),
        ("dwFlags", wintypes.DWORD),
        ("szExeFile", ctypes.c_wchar * MAX_PATH),
    ]


MONITORENUMPROC = ctypes.WINFUNCTYPE(
    wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC, ctypes.POINTER(wintypes.RECT), wintypes.LPARAM
)
WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

_B, _D, _H, _I, _U = wintypes.BOOL, wintypes.DWORD, wintypes.HWND, ctypes.c_int, wintypes.UINT
_P = ctypes.POINTER

# nome -> (retorno, argumentos)
_USER32 = {
    "AllowSetForegroundWindow": (_B, [_D]),
    "CreateWindowExW": (
        _H,
        [
            _D, wintypes.LPCWSTR, wintypes.LPCWSTR, _D, _I, _I, _I, _I,
            _H, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID,
        ],
    ),
    "DefWindowProcW": (ctypes.c_ssize_t, [_H, _U, wintypes.WPARAM, wintypes.LPARAM]),
    "DestroyWindow": (_B, [_H]),
    "EnumDisplayDevicesW": (_B, [wintypes.LPCWSTR, _D, _P(DISPLAY_DEVICEW), _D]),
    "EnumDisplayMonitors": (_B, [wintypes.HDC, _P(wintypes.RECT), MONITORENUMPROC, wintypes.LPARAM]),
    "EnumWindows": (_B, [WNDENUMPROC, wintypes.LPARAM]),
    "GetClassNameW": (_I, [_H, wintypes.LPWSTR, _I]),
    "GetForegroundWindow": (_H, []),
    "GetMonitorInfoW": (_B, [wintypes.HMONITOR, _P(MONITORINFOEXW)]),
    "GetWindow": (_H, [_H, _U]),
    "GetWindowLongPtrW": (ctypes.c_ssize_t, [_H, _I]),
    "GetWindowPlacement": (_B, [_H, _P(WINDOWPLACEMENT)]),
    "GetWindowRect": (_B, [_H, _P(wintypes.RECT)]),
    "GetWindowTextW": (_I, [_H, wintypes.LPWSTR, _I]),
    "GetWindowThreadProcessId": (_D, [_H, _P(_D)]),
    "IsIconic": (_B, [_H]),
    "IsWindow": (_B, [_H]),
    "IsWindowVisible": (_B, [_H]),
    "IsZoomed": (_B, [_H]),
    "MonitorFromRect": (wintypes.HMONITOR, [_P(wintypes.RECT), _D]),
    "MonitorFromWindow": (wintypes.HMONITOR, [_H, _D]),
    "RegisterClassExW": (wintypes.ATOM, [_P(WNDCLASSEXW)]),
    "SetForegroundWindow": (_B, [_H]),
    "SetLayeredWindowAttributes": (_B, [_H, wintypes.COLORREF, ctypes.c_ubyte, _D]),
    "SetWindowLongPtrW": (ctypes.c_ssize_t, [_H, _I, ctypes.c_ssize_t]),
    "SetWindowPlacement": (_B, [_H, _P(WINDOWPLACEMENT)]),
    "SetWindowPos": (_B, [_H, _H, _I, _I, _I, _I, _U]),
    "ShowWindow": (_B, [_H, _I]),
    "SystemParametersInfoW": (_B, [_U, _U, wintypes.LPVOID, _U]),
}
_KERNEL32 = {
    "CloseHandle": (_B, [wintypes.HANDLE]),
    "CreateEventW": (wintypes.HANDLE, [wintypes.LPVOID, _B, _B, wintypes.LPCWSTR]),
    "CreateMutexW": (wintypes.HANDLE, [wintypes.LPVOID, _B, wintypes.LPCWSTR]),
    "CreateToolhelp32Snapshot": (wintypes.HANDLE, [_D, _D]),
    "GetExitCodeProcess": (_B, [wintypes.HANDLE, _P(_D)]),
    "GetModuleHandleW": (wintypes.HMODULE, [wintypes.LPCWSTR]),
    "OpenEventW": (wintypes.HANDLE, [_D, _B, wintypes.LPCWSTR]),
    "OpenProcess": (wintypes.HANDLE, [_D, _B, _D]),
    "Process32FirstW": (_B, [wintypes.HANDLE, _P(PROCESSENTRY32W)]),
    "Process32NextW": (_B, [wintypes.HANDLE, _P(PROCESSENTRY32W)]),
    "SetEvent": (_B, [wintypes.HANDLE]),
    "WaitForSingleObject": (_D, [wintypes.HANDLE, _D]),
    # `GetPackageFamilyName` usa `UINT32 *` e `QueryFullProcessImageNameW`, `DWORD *`: o ctypes recusa um no lugar do outro.
    "GetPackageFamilyName": (wintypes.LONG, [wintypes.HANDLE, _P(ctypes.c_uint32), wintypes.LPWSTR]),
    "QueryFullProcessImageNameW": (_B, [wintypes.HANDLE, _D, wintypes.LPWSTR, _P(_D)]),
}


def _carregar(nome: str, funcoes: dict) -> ctypes.WinDLL:
    dll = ctypes.WinDLL(nome, use_last_error=True)
    for funcao, (retorno, argumentos) in funcoes.items():
        try:
            declarada = getattr(dll, funcao)
        except AttributeError:
            # Falta uma função: custa só o recurso que a usa, não a abertura do app.
            logging.warning("%s não tem %s neste Windows", nome, funcao)
            continue
        declarada.restype, declarada.argtypes = retorno, argumentos
    return dll


user32 = _carregar("user32", _USER32)
kernel32 = _carregar("kernel32", _KERNEL32)
