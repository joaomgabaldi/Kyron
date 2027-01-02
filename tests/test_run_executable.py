# test_run_executable.py
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""Pulling the AUMID back out of a launch command; its return value doubles as the "is this a Store game?" test, so "" has to mean no."""

import threading

import pytest

from kyron.utils import run_executable as modulo
from kyron.utils.run_executable import aumid_from_command


@pytest.mark.parametrize(
    "command,expected",
    [
        # What the importer writes for a resolved AUMID.
        ("explorer.exe shell:AppsFolder\\Pkg_hash!App", "Pkg_hash!App"),
        # A .url shortcut imports quoted; a trailing quote made ShellExecuteEx fail the elevated launch after the window had already minimised.
        ('start "" "shell:AppsFolder\\Pkg_hash!App"', "Pkg_hash!App"),
        ("start \"\" 'shell:AppsFolder\\Pkg_hash!App'", "Pkg_hash!App"),
        # Trailing whitespace and arguments are not part of the identity.
        ("explorer.exe shell:AppsFolder\\Pkg_hash!App   ", "Pkg_hash!App"),
        ("explorer.exe shell:AppsFolder\\Pkg_hash!App -windowed", "Pkg_hash!App"),
        # A grouping id has no "!" and must still come back, or the game would land in the manual session window.
        ("explorer.exe shell:AppsFolder\\XboxGames.Halo_Halo", "XboxGames.Halo_Halo"),
        # Not a Store game.
        ('start "" "C:\\Games\\halo.exe"', ""),
        ('start "" "steam://rungameid/440"', ""),
        ("", ""),
        ("shell:AppsFolder", ""),
    ],
)
def test_aumid_from_command(command, expected):
    assert aumid_from_command(command) == expected


def test_the_marker_is_matched_case_insensitively():
    """The shell accepts the `shell:appsfolder` marker in any case."""
    assert (
        aumid_from_command('start "" "shell:appsfolder\\PFN.Game_abc!App"')
        == "PFN.Game_abc!App"
    )


def test_the_result_is_usable_as_a_package_family():
    """``ProcessSession`` splits it on "!" to get the family name to watch."""
    aumid = aumid_from_command("explorer.exe shell:AppsFolder\\Pkg_hash!App")
    assert aumid.split("!", 1)[0] == "Pkg_hash"


def test_a_grouping_id_yields_no_usable_family():
    """No "!", so the whole string comes back and matches no real PFN; the importer keeps a grouping id out of the `shell:AppsFolder` command because tracking it would wait out the startup grace."""
    aumid = aumid_from_command("explorer.exe shell:AppsFolder\\XboxGames.Halo_Halo")
    assert "!" not in aumid


# --- O que vai ao log, e o jogo que não abriu ---


class _Cmd:
    def __init__(self, codigo):
        self.wait = lambda: codigo


@pytest.fixture
def abrir(monkeypatch):
    """Abre com um `cmd` falso que sai com ``codigo``; devolve quantas vezes o `ao_falhar` foi chamado."""

    def rodar(comando, codigo):
        falhas = []
        monkeypatch.setattr(modulo.subprocess, "Popen", lambda *_a, **_k: _Cmd(codigo))
        modulo.run_executable(comando, False, lambda: falhas.append(1))
        for thread in threading.enumerate():
            if thread.name == "abertura-do-jogo":
                thread.join(5)
        return len(falhas)

    return rodar


@pytest.mark.parametrize(
    ("comando", "esperado"),
    [
        (r'start "" /D "C:\Steam" "C:\Steam\steam.exe" -login usuario segredo', "steam.exe"),
        (r"C:\Jogos\srv.exe +password segredo\x.exe", "srv.exe"),
        (r'"C:\Meus Jogos\Jogo Um.exe" segredo', "Jogo Um.exe"),
        ('start "" "steam://run/440//segredo"', "steam://"),
        ("segredo", "?"),
    ],
)
def test_os_argumentos_do_jogo_nao_vao_ao_log(abrir, caplog, comando, esperado):
    with caplog.at_level("DEBUG"):
        abrir(comando, 2)
    assert esperado in caplog.text
    assert "segredo" not in caplog.text


def test_jogo_que_nao_abriu_avisa(abrir, tmp_path):
    jogo = tmp_path / "jogo.exe"
    jogo.write_bytes(b"")
    assert abrir(f'start "" "{jogo}"', 9059) == 1  # o `start` não achou o arquivo
    assert abrir(f'start "" "{jogo}"', 1223) == 1  # o pedido de administrador recusado
    assert abrir(f'start "" /D "{tmp_path}" "{jogo}"', 1) == 1  # idem, no .exe marcado no Windows com "Executar como administrador"
    assert abrir(f'"{tmp_path / "sumiu.exe"}" -x', 1) == 1


def test_codigo_de_saida_que_nao_prova_nada_nao_encerra_a_sessao(abrir, tmp_path):
    jogo = tmp_path / "jogo.exe"
    jogo.write_bytes(b"")
    assert abrir(f'start "" "{jogo}"', 0) == 0
    assert abrir(f'start "" "{jogo}"', 77) == 0  # código desconhecido
    assert abrir('start "" "steam://run/440"', 1) == 0  # só medido com programas
    assert abrir(f'start "" /wait "{jogo}"', 2) == 0  # o código é o do jogo
    assert abrir(f'"{jogo}"', 2) == 0  # idem: um launcher que sai com erro depois de abrir o jogo
    assert abrir(r"explorer.exe shell:AppsFolder\Pkg_hash!App", 1) == 0  # o Explorer sai sempre com 1


@pytest.mark.parametrize("comando", [r'"C:\Jogos\halo.exe"', r"explorer.exe shell:AppsFolder\Pkg_hash!App"])
@pytest.mark.parametrize(("codigo", "falhas"), [(1223, 1), (0, 0)])
def test_pedido_de_administrador_recusado_avisa(monkeypatch, comando, codigo, falhas):
    monkeypatch.setattr(modulo, "_shell_execute_runas", lambda *_a: codigo)
    chamadas = []
    modulo._elevate_worker(comando, lambda: chamadas.append(1))  # noqa: SLF001
    assert len(chamadas) == falhas
