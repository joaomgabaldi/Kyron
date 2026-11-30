# test_app_em_ingles.py
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""Ponta a ponta: com o app em inglês, nenhuma tela mostra as palavras de interface mais comuns em português."""

import subprocess
import sys
from pathlib import Path

import pytest
from PySide6.QtQuick import QQuickItem

from kyron import app as modulo_app
from kyron import idioma, shared
from kyron.utils import window_geometry
from tests.apoio_janela_atualizacao import achar, esperar
from tests.apoio_qml_biblioteca import _App, _esperar, _jogos

RAIZ = Path(__file__).resolve().parent.parent
PROIBIDAS = ("Jogos", "Preferências", "Adicionar", "Importar", "Conquistas", "Novidades",
             "Cancelar", "Salvar", "Excluir", "Próximo")


@pytest.fixture
def em_ingles(app_qt, monkeypatch, tmp_path):
    saida = tmp_path / "i18n"
    subprocess.run([sys.executable, str(RAIZ / "tools" / "atualizar_traducoes.py"), "--compilar", "--saida", str(saida)],
                   check=True, cwd=RAIZ)
    monkeypatch.setenv("KYRON_IDIOMA", "en")
    assert idioma.ativar(saida) == "en"
    app_qt.installTranslator(idioma.tradutor())
    yield
    app_qt.removeTranslator(idioma.tradutor())
    monkeypatch.setenv("KYRON_IDIOMA", "pt-BR")  # sem isto, o idioma do Windows decidiria
    idioma.ativar()
    assert idioma.atual() == "pt-BR"
    assert _("Jogando") == "Jogando"


def _textos(raiz):
    achados, pilha, vistos = [], [raiz], set()
    while pilha:
        atual = pilha.pop()
        if id(atual) in vistos:
            continue
        vistos.add(id(atual))
        for propriedade in ("text", "title", "titulo", "subtitulo", "placeholderText"):
            texto = atual.property(propriedade)
            if isinstance(texto, str) and texto:
                achados.append(texto)
        pilha.extend(atual.children())
        if isinstance(atual, QQuickItem):
            pilha.extend(atual.childItems())
    return achados


def _conferir(raiz, tela):
    escapou = sorted({t for t in _textos(raiz) for p in PROIBIDAS if p.casefold() in t.casefold()})
    assert not escapou, f"português na tela {tela}: {escapou}"


def test_biblioteca_preferencias_e_sobre_em_ingles(em_ingles, app_qt, monkeypatch):
    from tests.apoio_preferencias_qt import PRINCIPAL, SEGUNDO  # noqa: PLC0415

    monkeypatch.setattr(window_geometry, "monitors", lambda: [PRINCIPAL, SEGUNDO])
    app = _App(_jogos((1, "Alfa", {}), (2, "Beta", {})))
    try:
        _conferir(app.janela, "biblioteca")
        assert app.preferencias.abrir("")
        assert _esperar(lambda: app.achar("dialogoDePreferencias").property("visible") is True)
        _conferir(app.achar("dialogoDePreferencias"), "Preferências")
        app.sobre.abrir()
        assert _esperar(lambda: app.achar("dialogoSobre").property("visible") is True)
        _conferir(app.achar("dialogoSobre"), "Sobre")
    finally:
        app.fechar()


def test_assistente_em_ingles(em_ingles, app_qt, monkeypatch):
    monkeypatch.setattr(shared, "store", None, raising=False)
    monkeypatch.setattr(shared, "aplicativo", None, raising=False)
    monkeypatch.setattr(window_geometry, "monitores_da_sessao", lambda: [])
    monkeypatch.setattr(modulo_app, "_com_barra_propria", lambda _motor: None)
    monkeypatch.setattr(modulo_app.QGuiApplication, "exit", staticmethod(lambda _c: None))
    abertura = modulo_app._Abertura()  # noqa: SLF001
    assert modulo_app._mostrar_assistente(app_qt, ["kyron"], abertura) is True  # noqa: SLF001
    motor = abertura.assistente
    raiz = motor.rootObjects()[0]
    modelo = motor.rootContext().contextProperty("assistente")
    try:
        esperar()
        for _ in range(len(modelo.paginas)):
            _conferir(raiz, f"assistente/{modelo.paginas[modelo.indice]}")
            modelo.avancar()
            esperar()
    finally:
        raiz.close()
        motor.deleteLater()
        esperar(limite=0.05)



def test_textos_de_modelos_em_ingles(em_ingles, app_qt, schema, store, monkeypatch):  # noqa: ARG001
    """Rótulo de cancelar/dispensar, opções de status do editor e subtítulo da importação sem pasta."""
    from kyron.aplicativo import Aplicativo  # noqa: PLC0415
    from kyron.modelos.edicao import ModeloDaEdicao  # noqa: PLC0415
    from kyron.modelos.preferencias import Preferencias  # noqa: PLC0415

    monkeypatch.setattr(shared, "aplicativo", None, raising=False)
    app = Aplicativo()
    vistos = []
    app.confirmacaoPedida.connect(lambda *a: vistos.append(a[3]))
    app.pedir_confirmacao("T", "C", "Delete", lambda _ok: None, destrutivo=True)
    app.pedir_confirmacao("T", "C", "Delete", lambda _ok: None, destrutivo=False)
    assert vistos == ["Cancel", "Dismiss"]

    assert ModeloDaEdicao(app).opcoesDeStatus[0] == "No status"

    schema.set_string("shortcuts-location", "")
    prefs = Preferencias(None, lambda: True)
    prefs._reler()  # noqa: SLF001  # a 1ª passada pode só travar "minimize-after-launch" e sair
    prefs._reler()  # noqa: SLF001
    assert prefs.estado["pastaDosAtalhos"] == "No folder selected"
