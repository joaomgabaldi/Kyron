# test_instalador_idiomas.py
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""O instalador fala português ou inglês: o `.iss` traz os dois idiomas e nenhum texto próprio fica solto no código."""

import re
from pathlib import Path

_ISS = Path(__file__).resolve().parent.parent / "build-aux" / "windows" / "Cartridges.iss.in"


def _texto() -> str:
    return _ISS.read_text(encoding="utf-8-sig")


def test_ingles_vem_antes_do_portugues_nos_idiomas():
    idiomas = re.findall(r'^Name: "(\w+)"; MessagesFile:', _texto(), re.M)
    assert idiomas == ["english", "brazilianportuguese"]
    assert re.search(r"^ShowLanguageDialog=no$", _texto(), re.M)


def test_toda_mensagem_em_portugues_tem_a_versao_em_ingles():
    texto = _texto()
    pt = set(re.findall(r"^brazilianportuguese\.(\w+)=", texto, re.M))
    en = set(re.findall(r"^english\.(\w+)=", texto, re.M))
    assert pt and pt <= en


def test_msgbox_so_usa_custommessage():
    for chamada in re.findall(r"MsgBox\((.*?)\bmbConfirmation", _texto(), re.S):
        assert chamada.strip().startswith("CustomMessage(")
        assert not re.search(r"[^\x00-\x7f]", chamada)


def test_lancador_escolhe_o_texto_pelo_idioma_do_windows():
    fonte = (_ISS.parent / "lancador" / "cartridges.c").read_text(encoding="utf-8")
    assert "PRIMARYLANGID(GetUserDefaultUILanguage()) == LANG_PORTUGUESE" in fonte
    assert 'L"Kyron could not be opened. Please reinstall the application."' in fonte


def test_toda_mensagem_usada_esta_definida_em_ingles():
    texto = _texto()
    usadas = set(re.findall(r"\{cm:(\w+)", texto)) | set(re.findall(r"CustomMessage\('(\w+)'\)", texto))
    definidas = set(re.findall(r"^english\.(\w+)=", texto, re.M))
    assert usadas and usadas <= definidas
