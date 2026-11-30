# test_idioma_preferencias.py
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""O idioma do app nas Preferências, o idioma dos jogos que acompanha o app e a linha do assistente."""

import builtins
from functools import cmp_to_key

import pytest
from PySide6.QtCore import Q_ARG, QCollator, QMetaObject, Qt

from kyron import idioma, shared
from kyron.assistente import Assistente
from kyron.emuladores import idiomas
from kyron.modelos.preferencias import Preferencias
from tests.apoio_qml_biblioteca import _esperar
from tests.apoio_qml_preferencias import _abrir, app  # noqa: F401  (a fixture vem junto)


@pytest.fixture(params=["pt-BR", "en"])
def lingua(request, monkeypatch):
    monkeypatch.setattr(idioma, "_atual", request.param)
    return request.param


def test_lista_de_idiomas_dos_jogos_comeca_pelo_do_app(lingua, monkeypatch):
    if lingua == "en":  # sem o .qm: o tradutor de mentira só sabe este nome
        monkeypatch.setattr(builtins, "_", lambda m: {"Inglês": "English"}.get(m, m), raising=False)
    lista = idiomas.para_qml()
    if lingua == "en":
        assert lista[0] == {"codigo": "english", "nome": "English"}
    else:
        assert lista[0] == {"codigo": "brazilian", "nome": "Português (Brasil)"}
    assert len(lista) == len(idiomas.IDIOMAS)
    assert len({i["codigo"] for i in lista}) == len(lista)
    nomes = [i["nome"] for i in lista[1:]]
    assert nomes == sorted(nomes, key=cmp_to_key(QCollator(idioma.qlocale()).compare))


def test_assistente_sem_chave_marca_o_idioma_do_app_e_grava_ao_avancar(lingua, schema):
    a = Assistente(lambda: None, lambda: None)
    esperado = "brazilian" if lingua == "pt-BR" else "english"
    assert a.idiomaMarcado == esperado == a.opcoesDeIdioma[0]["codigo"]
    a._ir_para(a._paginas.index("idioma"))
    assert schema.get_string("idioma-do-jogador") == ""
    a.avancar()
    assert schema.get_string("idioma-do-jogador") == esperado


def test_assistente_nao_alterar_continua_vazio(schema):
    a = Assistente(lambda: None, lambda: None)
    a._ir_para(a._paginas.index("idioma"))
    a.definirIdiomaDoJogador("")
    assert a.idiomaMarcado == ""
    a.avancar()
    assert schema.get_string("idioma-do-jogador") == ""


def test_assistente_com_idioma_ja_gravado_nao_muda(lingua, schema):  # noqa: ARG001
    schema.set_string("idioma-do-jogador", "german")
    a = Assistente(lambda: None, lambda: None)
    assert a.idiomaMarcado == "german"
    a._ir_para(a._paginas.index("idioma"))
    a.avancar()
    assert schema.get_string("idioma-do-jogador") == "german"


@pytest.fixture
def prefs(app_qt, monkeypatch):  # noqa: ARG001
    monkeypatch.setattr(shared, "aplicativo", None, raising=False)
    modelo = Preferencias(None, lambda: True)
    pedidos = []
    modelo.reinicioPedido.connect(lambda: pedidos.append(1))
    modelo.pedidos = pedidos
    return modelo


def test_escolher_en_grava_e_pede_reinicio(prefs, schema, monkeypatch):
    monkeypatch.setattr(idioma, "_atual", "pt-BR")
    prefs.definirTexto("idioma-do-app", "en")
    assert schema.get_string("idioma-do-app") == "en"
    assert prefs.pedidos == [1]


def test_escolher_o_idioma_ativo_nao_pede(prefs, schema, monkeypatch):
    monkeypatch.setattr(idioma, "_atual", "en")
    prefs.definirTexto("idioma-do-app", "en")
    assert schema.get_string("idioma-do-app") == "en"
    assert prefs.pedidos == []


def test_idioma_do_app_desconhecido_e_recusado(prefs, schema):
    prefs.definirTexto("idioma-do-app", "klingon")
    assert schema.get_string("idioma-do-app") == ""
    assert prefs.pedidos == []


def test_nomes_do_seletor_vem_do_modelo(prefs):
    assert [i["nome"] for i in prefs.opcoesDeIdiomaDoApp] == ["Português (Brasil)", "English"]


def test_reiniciar_pede_ao_aplicativo(prefs, monkeypatch):
    pedidos = []
    monkeypatch.setattr(shared, "aplicativo", type("A", (), {"pedir_reinicio": lambda _s: pedidos.append(1)})())
    prefs.reiniciar()
    assert pedidos == [1]


def test_linha_na_tela_grava_e_abre_o_dialogo(app, schema, monkeypatch):  # noqa: F811
    monkeypatch.setattr(idioma, "_atual", "pt-BR")
    _abrir(app)
    linha = app.achar("linhaDoIdiomaDoApp")
    assert linha.property("currentIndex") == 0
    assert linha.property("model")[1:] == ["Português (Brasil)", "English"]
    QMetaObject.invokeMethod(linha, "escolhido", Qt.ConnectionType.DirectConnection, Q_ARG(int, 2))
    assert schema.get_string("idioma-do-app") == "en"
    dialogo = app.achar("dialogoDoReinicio")
    assert _esperar(lambda: dialogo.property("aberto") is True)
    assert dialogo.property("titulo") == "Reiniciar o Kyron"
