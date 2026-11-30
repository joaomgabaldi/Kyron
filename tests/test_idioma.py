# test_idioma.py
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""O núcleo do idioma: resolução da preferência e carga do .qm."""

import builtins
import subprocess
from pathlib import Path

import pytest
import PySide6

from kyron import idioma

_LRELEASE = Path(PySide6.__file__).parent / "lrelease.exe"

_TS = """<?xml version="1.0" encoding="utf-8"?>
<!DOCTYPE TS>
<TS version="2.1" language="en">
<context>
    <name>kyron</name>
    <message><source>Jogando</source><translation>Playing</translation></message>
    <message numerus="yes"><source>{} jogo</source>
        <translation><numerusform>{} game</numerusform><numerusform>{} games</numerusform></translation>
    </message>
</context>
</TS>
"""


@pytest.fixture(autouse=True)
def restaura_estado():
    anteriores = (builtins._, builtins.ngettext, idioma._atual, idioma._tradutor)
    yield
    builtins._, builtins.ngettext, idioma._atual, idioma._tradutor = anteriores


@pytest.mark.parametrize("pref, windows, esperado", [
    ("", ["pt-BR", "en-US"], "pt-BR"),
    ("", ["pt-PT"], "pt-BR"),
    ("", ["PT-br"], "pt-BR"),
    ("", ["en-US", "pt-BR"], "en"),
    ("", ["es-ES"], "en"),
    ("", ["de-DE"], "en"),
    ("", [], "en"),
    ("", ["C"], "en"),
    ("en", ["pt-BR"], "en"),
    ("pt-BR", ["en-US"], "pt-BR"),
    ("xx", ["pt-BR"], "pt-BR"),
])
def test_resolver(pref, windows, esperado):
    assert idioma.resolver(pref, windows) == esperado


def test_ativar_en_traduz_e_pluraliza(tmp_path, monkeypatch):
    ts = tmp_path / "kyron_en.ts"
    ts.write_text(_TS, encoding="utf-8")
    subprocess.run([str(_LRELEASE), str(ts), "-qm", str(tmp_path / "kyron_en.qm")], check=True, capture_output=True)
    monkeypatch.setenv("KYRON_IDIOMA", "en")
    assert idioma.ativar(tmp_path) == "en"
    assert idioma.atual() == "en"
    assert idioma.tradutor() is not None
    assert idioma.qlocale().name() == "en_US"
    assert _("Jogando") == "Playing"
    assert _("Texto sem tradução") == "Texto sem tradução"
    assert ngettext("{} jogo", "{} jogos", 1) == "{} game"
    assert ngettext("{} jogo", "{} jogos", 3) == "{} games"
    assert ngettext("{} x", "{} xs", 3) == "{} xs"


def test_qm_ausente_fica_em_portugues(tmp_path, monkeypatch, caplog):
    monkeypatch.setenv("KYRON_IDIOMA", "en")
    assert idioma.ativar(tmp_path) == "pt-BR"
    assert _("Jogando") == "Jogando"
    assert "kyron_en.qm" in caplog.text


def test_qm_corrompido_fica_em_portugues(tmp_path, monkeypatch):
    (tmp_path / "kyron_en.qm").write_bytes(b"lixo")
    monkeypatch.setenv("KYRON_IDIOMA", "en")
    assert idioma.ativar(tmp_path) == "pt-BR"
