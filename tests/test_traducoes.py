"""Os arquivos de tradução: em dia com o código, completos, com os mesmos marcadores e compiláveis."""

import importlib.util
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

import pytest
from PySide6.QtCore import QTranslator

RAIZ = Path(__file__).resolve().parent.parent
FERRAMENTA = RAIZ / "tools" / "atualizar_traducoes.py"
TS_EN = [RAIZ / "kyron" / "i18n" / "kyron_py_en.ts", RAIZ / "kyron" / "i18n" / "kyron_qml_en.ts"]
MARCADOR = re.compile(r"\{\w*\}|%[1-9n]")


def _ferramenta():
    spec = importlib.util.spec_from_file_location("atualizar_traducoes", FERRAMENTA)
    modulo = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(RAIZ))
    spec.loader.exec_module(modulo)
    return modulo


def _mensagens(ts: Path):
    return list(ET.parse(ts).getroot().iter("message"))


def test_ts_em_dia_com_o_codigo():
    r = subprocess.run([sys.executable, str(FERRAMENTA), "--conferir"], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr


@pytest.mark.parametrize("ts", TS_EN, ids=lambda p: p.name)
def test_traducao_completa(ts):
    for msg in _mensagens(ts):
        trad = msg.find("translation")
        assert trad.get("type") not in ("unfinished", "obsolete"), msg.findtext("source")
        textos = [f.text for f in trad.iter("numerusform")] if msg.get("numerus") == "yes" else [trad.text]
        assert textos and all(textos), msg.findtext("source")


def test_marcadores_iguais():
    plurais = dict(_ferramenta().extrair())
    for ts in TS_EN:
        for msg in _mensagens(ts):
            fonte = msg.findtext("source")
            validos = [Counter(MARCADOR.findall(fonte))]
            if plurais.get(fonte):
                validos.append(Counter(MARCADOR.findall(plurais[fonte])))
            trad = msg.find("translation")
            textos = [f.text for f in trad.iter("numerusform")] or [trad.text]
            for texto in textos:
                assert Counter(MARCADOR.findall(texto)) in validos, (fonte, texto)


def test_qm_compila_e_carrega(tmp_path):
    subprocess.run([sys.executable, str(FERRAMENTA), "--compilar", "--saida", str(tmp_path)], check=True)
    qm = tmp_path / "kyron_en.qm"
    tradutor = QTranslator()
    assert tradutor.load(str(qm))
    assert tradutor.translate("kyron", "Cancelar") == "Cancel"
    assert tradutor.translate("kyron", "{} jogo", "", 1) == "{} game"
    assert tradutor.translate("kyron", "{} jogo", "", 2) == "{} games"
