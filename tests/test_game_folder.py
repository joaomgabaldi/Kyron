# test_game_folder.py
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""Reading a game's own folder out of its launch command; the interesting half is everything it refuses (launcher URI, Start menu shortcut, missing file).

The tests build real files under ``tmp_path``, since existence on disk is part of the answer.
"""

import itertools
import os
import winreg

import pytest

from kyron.utils.game_folder import eh_cliente_de_loja, game_folder, open_folder, pasta_do_jogo

pytestmark = pytest.mark.skipif(
    os.name != "nt", reason="game_folder reads the Windows package registry"
)


def _win32(path) -> str:
    """A path with the separators Windows uses, whatever os.sep says today."""
    return str(path).replace("/", "\\")


@pytest.fixture
def game_exe(tmp_path):
    """A game laid out the way an installer leaves one: an exe inside a folder."""
    folder = tmp_path / "Halo"
    (folder / "bin").mkdir(parents=True)
    exe = folder / "bin" / "halo.exe"
    exe.write_bytes(b"")
    return exe


def test_quoted_path_from_the_file_chooser(game_exe):
    """What `set_executable` writes when a file is picked in the dialog."""
    assert game_folder(f'"{_win32(game_exe)}"') == _win32(game_exe.parent)


def test_command_the_importer_writes(game_exe):
    """`start "" /D "<workdir>" "<target>" <args>`, from a .lnk."""
    command = (
        f'start "" /D "{_win32(game_exe.parent.parent)}" '
        f'"{_win32(game_exe)}" -windowed'
    )
    assert game_folder(command) == _win32(game_exe.parent)


def test_unquoted_path(game_exe):
    """Typed by hand, without quotes — accepted while it holds no spaces."""
    assert game_folder(_win32(game_exe)) == _win32(game_exe.parent)


def test_working_directory_when_the_target_is_relative(game_exe):
    """No absolute executable to point at, so the /D folder is the answer."""
    command = f'start "" /D "{_win32(game_exe.parent)}" "halo.exe"'
    assert game_folder(command) == _win32(game_exe.parent)


def test_last_executable_wins(tmp_path):
    """A launcher in front of the game names its own folder first; what starts the game comes last."""
    for name in ("Launcher", "Game"):
        (tmp_path / name).mkdir()
        (tmp_path / name / "run.exe").write_bytes(b"")

    command = (
        f'start "" "{_win32(tmp_path / "Launcher" / "run.exe")}" '
        f'"{_win32(tmp_path / "Game" / "run.exe")}"'
    )
    assert game_folder(command) == _win32(tmp_path / "Game")


def test_batch_file_counts_as_the_executable(tmp_path):
    """Not every game is started by an .exe."""
    script = tmp_path / "play.bat"
    script.write_text("")
    assert game_folder(f'start "" "{_win32(script)}"') == _win32(tmp_path)


def test_bare_exe_with_a_quoted_folder_argument(game_exe, tmp_path):
    """Mixed command: the bare exe wins, not the quoted argument after it."""
    saves = tmp_path / "Saves"
    saves.mkdir()
    command = f'{_win32(game_exe)} -savedir "{_win32(saves)}"'
    assert game_folder(command) == _win32(game_exe.parent)


def test_bare_exe_with_a_quoted_file_argument(game_exe, tmp_path):
    """A quoted config file after the bare exe must not hide the button."""
    config = tmp_path / "halo.cfg"
    config.write_text("")
    command = f'{_win32(game_exe)} -config "{_win32(config)}"'
    assert game_folder(command) == _win32(game_exe.parent)


@pytest.mark.parametrize(
    "command",
    [
        'start "" "steam://rungameid/440"',
        'start "" "com.epicgames.launcher://apps/fortnite?action=launch"',
        'start "" "goggalaxy://openGameView/1207658930"',
        "",
        "   ",
    ],
)
def test_launcher_commands_have_no_folder(command):
    """The launcher is the only thing that knows where it put the game."""
    assert game_folder(command) is None


def test_shortcut_target_has_no_folder(tmp_path):
    """A .lnk is a pointer; the folder holding it is the Start menu, not the game."""
    shortcut = tmp_path / "Halo.lnk"
    shortcut.write_bytes(b"")
    assert game_folder(f'start "" "{_win32(shortcut)}"') is None


def test_missing_executable_has_no_folder(tmp_path):
    """Uninstalled or moved reads the same as unknowable: there is nothing to open."""
    command = f'start "" "{_win32(tmp_path / "gone.exe")}"'
    assert game_folder(command) is None


def test_missing_executable_with_a_surviving_workdir_has_no_folder(tmp_path):
    """The /D folder outliving the game is not the game's folder: uninstalled must read as None."""
    command = (
        f'start "" /D "{_win32(tmp_path)}" '
        f'"{_win32(tmp_path / "Halo" / "halo.exe")}"'
    )
    assert game_folder(command) is None


def test_missing_executable_with_a_surviving_argument_folder_has_no_folder(tmp_path):
    """Same rule when the survivor is an argument rather than the /D."""
    saves = tmp_path / "Saves"
    saves.mkdir()
    command = f'"{_win32(tmp_path / "gone.exe")}" -savedir "{_win32(saves)}"'
    assert game_folder(command) is None


def test_a_truncated_bare_path_never_resolves_to_a_neighbour(tmp_path):
    """A bare path with spaces truncates at the first space; the fragment must not land on a sibling folder sharing the prefix (Halo CE → Halo). The answer is None."""
    for name in ("Halo", "Halo CE"):
        (tmp_path / name).mkdir()
    exe = tmp_path / "Halo CE" / "halo.exe"
    exe.write_bytes(b"")
    assert game_folder(_win32(exe)) is None


_PACKAGES_KEY = (
    r"Software\Classes\Local Settings\Software\Microsoft\Windows"
    r"\CurrentVersion\AppModel\Repository\Packages"
)


def _installed_family() -> str:
    """A package family name this machine actually has, or "" if none, read straight from the registry."""
    try:
        packages = winreg.OpenKey(winreg.HKEY_CURRENT_USER, _PACKAGES_KEY)
    except OSError:  # pragma: no cover - environment guard
        return ""

    with packages:
        for index in itertools.count():
            try:
                full_name = winreg.EnumKey(packages, index)
            except OSError:
                return ""
            parts = full_name.split("_")
            # Name_Version_Architecture_ResourceId_PublisherId, main package only
            if len(parts) != 5 or parts[3].casefold().startswith("split."):
                continue
            try:
                with winreg.OpenKey(packages, full_name) as package:
                    root = winreg.QueryValueEx(package, "PackageRootFolder")[0]
            except OSError:
                continue
            if root and os.path.isdir(root):
                return f"{parts[0]}_{parts[4]}"


def test_packaged_game_resolves_to_its_install_folder():
    """A `shell:AppsFolder` command is answered from the package repository."""
    family = _installed_family()
    if not family:  # pragma: no cover - environment guard
        pytest.skip("no packaged app installed for this user")

    folder = game_folder(f"explorer.exe shell:AppsFolder\\{family}!App")
    assert folder and os.path.isdir(folder)
    assert "/" not in folder  # handed to Explorer, which wants backslashes


def test_unknown_package_has_no_folder():
    """Nothing installed under that family; the button must not appear."""
    command = "explorer.exe shell:AppsFolder\\NotInstalled.Game_0000000000000!App"
    assert game_folder(command) is None


def test_open_folder_reports_success(tmp_path, monkeypatch):
    monkeypatch.setattr(os, "startfile", lambda _directory: None, raising=False)
    assert open_folder(str(tmp_path)) is True


def test_open_folder_reports_failure_instead_of_raising(monkeypatch):
    """The folder was there when the button was shown; gone by the click is a message to the user, not an exception."""

    def _missing(_directory):
        raise OSError("gone")

    monkeypatch.setattr(os, "startfile", _missing, raising=False)
    assert open_folder("C:\\Nonexistent\\Folder") is False


def test_open_folder_with_no_directory_is_a_no_op(monkeypatch):
    called = []
    monkeypatch.setattr(os, "startfile", lambda d: called.append(d), raising=False)
    assert open_folder("") is False
    assert called == []


# --- A raiz do jogo, e os programas das lojas ---

_GALAXY = r'start "" /D "C:\Program Files (x86)\GOG Galaxy" "C:\Program Files (x86)\GOG Galaxy\GalaxyClient.exe" /command=runGame /gameId=1 '


@pytest.mark.parametrize(
    "comando",
    [
        r'start "" "C:\Program Files (x86)\Steam\steam.exe" -applaunch 730',
        r"C:\Program Files (x86)\Steam\STEAM.EXE -applaunch 730",
        r'"C:\Program Files (x86)\Battle.net\Battle.net.exe" --exec="launch Pro"',
        r'start "" "C:\Program Files (x86)\Battle.net\Battle.net Launcher.exe"',
        r'"C:\Riot Games\Riot Client\RiotClientServices.exe" --launch-product=valorant',
        _GALAXY,
    ],
)
def test_pasta_do_cliente_da_loja_nao_e_a_do_jogo(comando):
    assert eh_cliente_de_loja(comando)
    assert pasta_do_jogo(comando) == ""
    assert game_folder(comando) is None


@pytest.mark.parametrize("caminho", ['/path="{}"', '"/path={}"', "/path={}"])
def test_atalho_do_galaxy_diz_a_pasta_do_jogo(tmp_path, caminho):
    jogo = tmp_path / "GOG-Games" / "X"
    jogo.mkdir(parents=True)
    comando = _GALAXY + caminho.format(_win32(jogo))
    assert pasta_do_jogo(comando) == game_folder(comando) == _win32(jogo)


@pytest.mark.parametrize(
    "pasta",
    [
        "D:\\",
        r"C:\Program Files",
        r"D:\GOG Games",
        r"D:\GOG Games\X\..",
        r"D:\X\..\..",
        r"C:\Program Files (x86)\GOG Galaxy\Games",
        r"\\203.0.113.9\jogos\X",
    ],
)
def test_pasta_ampla_demais_no_atalho_do_galaxy_nao_vale(pasta):
    comando = f'{_GALAXY}/path="{pasta}"'
    assert pasta_do_jogo(comando) == ""
    assert game_folder(comando) is None


def test_pasta_que_guarda_uma_loja_nao_e_de_um_jogo(tmp_path):
    loja = tmp_path / "Games" / "Loja"
    loja.mkdir(parents=True)
    (loja / "ajudante.exe").write_bytes(b"")
    comando = f'"{_win32(loja / "ajudante.exe")}"'
    assert pasta_do_jogo(comando) == _win32(loja)

    (loja / "GalaxyClient.exe").write_bytes(b"")
    assert pasta_do_jogo(comando) == ""


def test_exe_do_jogo_com_nome_parecido_com_o_da_loja_e_seguido():
    assert pasta_do_jogo(r'"D:\Games\Mysteam\mysteam.exe"') == r"D:\Games\Mysteam"
    assert pasta_do_jogo(r'start "" "D:\Games\Meu Jogo\Meu Origin.exe" -x') == r"D:\Games\Meu Jogo"


@pytest.mark.parametrize("argumento", [r'"{}\DOOM.BAT"', r"{}\DOOM.EXE -exit"])
def test_num_emulador_vigia_se_o_emulador_e_nao_o_jogo_que_ele_recebe(tmp_path, argumento):
    """O jogo nunca aparece na lista de processos: pela pasta dele o tempo não contaria."""
    pastas = [tmp_path / "Games" / nome for nome in ("DOSBox", "DOOM")]
    for pasta in pastas:
        pasta.mkdir(parents=True)
    for arquivo in (pastas[0] / "dosbox.exe", pastas[1] / "DOOM.BAT", pastas[1] / "DOOM.EXE"):
        arquivo.write_bytes(b"")
    comando = f'start "" "{_win32(pastas[0])}\\dosbox.exe" ' + argumento.format(_win32(pastas[1]))
    assert pasta_do_jogo(comando) == _win32(pastas[0])


def test_quem_conta_mede_e_procura_usa_a_mesma_pasta(tmp_path, make_game):
    from kyron.emuladores.busca import raiz_do_jogo  # noqa: PLC0415
    from kyron.process_session import sinais_do_jogo  # noqa: PLC0415
    from kyron.utils.install_size import install_size_folder  # noqa: PLC0415

    exe = tmp_path / "Games" / "Halo" / "launcher" / "halo.exe"
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b"")
    comando = f'start "" "{_win32(exe)}"'
    raiz = _win32(tmp_path / "Games" / "Halo")
    assert pasta_do_jogo(comando) == install_size_folder(comando) == sinais_do_jogo(make_game(executable=comando)).pasta == raiz
    assert str(raiz_do_jogo(comando, [])) == raiz
