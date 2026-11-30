# test_changelog_bilingue.py
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""O changelog em português e em inglês: a metainfo, as Novidades do Sobre, as notas da release e os scripts que
escrevem itens novos."""

import importlib.util
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from kyron import idioma
from kyron.modelos.sobre import novidades_da_versao

RAIZ = Path(__file__).resolve().parent.parent
METAINFO = RAIZ / "data" / "io.github.joaomgabaldi.Cartridges.metainfo.xml.in"
WINDOWS = RAIZ / "build-aux" / "windows"
LANG = "{http://www.w3.org/XML/1998/namespace}lang"
sys.path.insert(0, str(WINDOWS))  # o atualizar_versoes importa o fontes_de_versao da mesma pasta


def _modulo(nome):
    spec = importlib.util.spec_from_file_location(nome, WINDOWS / f"{nome}.py")
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


notas_release = _modulo("notas_release")
data_da_release = _modulo("data_da_release")
atualizar_versoes = _modulo("atualizar_versoes")


def _descricoes(release):
    pt = [d for d in release.findall("description") if d.get(LANG) is None]
    en = [d for d in release.findall("description") if d.get(LANG) == "en"]
    return pt, en


def test_toda_release_tem_as_duas_descricoes_com_a_mesma_estrutura():
    releases = ET.parse(METAINFO).findall("releases/release")
    assert len(releases) >= 56
    for release in releases:
        pt, en = _descricoes(release)
        assert len(pt) == 1 and len(en) == 1, release.get("version")
        for tag in ("p", "li"):
            assert len(pt[0].findall(f".//{tag}")) == len(en[0].findall(f".//{tag}")), release.get("version")


def test_novidades_no_idioma_pedido():
    pt = novidades_da_versao(METAINFO, "2.1.1", "pt-BR")
    en = novidades_da_versao(METAINFO, "2.1.1", "en")
    assert pt[0]["texto"].startswith("Os dispositivos de iluminação agora se reconectam")
    assert len(en) == len(pt) and en[0]["texto"] != pt[0]["texto"]
    assert "Python updated to 3.15.2." in [i["texto"] for i in en]


@pytest.mark.parametrize("lingua", ["pt-BR", "en"])
def test_novidades_seguem_o_idioma_do_app(monkeypatch, lingua):
    monkeypatch.setattr(idioma, "_atual", lingua)
    assert novidades_da_versao(METAINFO, "2.1.1") == novidades_da_versao(METAINFO, "2.1.1", lingua)


def test_sem_descricao_em_ingles_cai_no_portugues(tmp_path):
    arquivo = tmp_path / "m.xml"
    arquivo.write_text('<c><releases><release version="1.0.0"><description><ul><li>Só português</li></ul>'
                       "</description></release></releases></c>", encoding="utf-8")
    assert novidades_da_versao(arquivo, "1.0.0", "en") == [{"tipo": "li", "texto": "Só português"}]


def test_notas_comecam_em_ingles_e_seguem_em_portugues():
    texto = notas_release.notas(str(METAINFO), "2.1.1", "2.1.0")
    ingles, portugues = texto.split("\n---\n")
    assert ingles.startswith("## What's New\n\n- ")
    assert "- Python updated to 3.15.2.\n" in ingles
    assert notas_release.INSTALACAO_EN in ingles
    assert portugues.lstrip().startswith("## Novidades\n\n- Os dispositivos de iluminação")
    assert notas_release.INSTALACAO in portugues and notas_release.INSTALACAO not in ingles


@pytest.mark.parametrize("lingua", ["pt-BR", "en"])
def test_dialogo_da_atualizacao_mostra_so_a_lingua_do_app(monkeypatch, lingua):
    from kyron.utils.app_updater import notes_to_markup

    monkeypatch.setattr(idioma, "_atual", lingua)
    markup = notes_to_markup(notas_release.notas(str(METAINFO), "2.1.1", "2.1.0").replace("\n", "\r\n"))
    assert ("What's New" in markup) is (lingua == "en") and ("Novidades" in markup) is (lingua == "pt-BR")
    assert "Kyron Windows.exe" not in markup and "---" not in markup


def test_abrir_patch_cria_a_release_com_as_duas_descricoes(tmp_path):
    metainfo = tmp_path / "metainfo.xml.in"
    metainfo.write_text('<component>\n  <releases>\n    <release version="2.0.1" date="2026-11-01">\n'
                        '      <description translate="no"><ul><li>A</li></ul></description>\n'
                        '      <description xml:lang="en"><ul><li>A</li></ul></description>\n'
                        "    </release>\n  </releases>\n</component>\n", encoding="utf-8")
    shared_py = tmp_path / "shared.py"
    shared_py.write_text('VERSION = "2.0.1"\n', encoding="utf-8")
    subprocess.run([sys.executable, str(WINDOWS / "data_da_release.py"), "--abrir-patch", str(metainfo),
                    str(shared_py), "2026-11-29"], check=True, capture_output=True)
    topo = ET.parse(metainfo).find("releases/release")
    assert topo.get("version") == "2.0.2"
    pt, en = _descricoes(topo)
    assert len(pt) == 1 and len(en) == 1
    assert not data_da_release.topo_tem_itens(metainfo.read_text(encoding="utf-8"))

    # O atualizador escreve cada peça nas duas línguas.
    texto = atualizar_versoes.escrever_changelog(metainfo.read_text(encoding="utf-8"),
                                                 [atualizar_versoes.Troca("python", "1", "2"),
                                                  atualizar_versoes.Troca("tinytuya", "1", "2")])
    texto = atualizar_versoes.escrever_changelog(texto, [atualizar_versoes.Troca("python", "2", "3")])
    topo = ET.fromstring(texto).find("releases/release")
    pt, en = _descricoes(topo)
    assert [li.text for li in pt[0].iter("li")] == ["Python atualizado para 3.", "tinytuya atualizada para 2."]
    assert [li.text for li in en[0].iter("li")] == ["Python updated to 3.", "tinytuya updated to 2."]
    assert re.search(r"<release version=\"2.0.1\".*<li>A</li>", texto, re.S)  # a release anterior fica intacta
