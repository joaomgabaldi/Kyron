# test_qml_moldura.py
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""O que as telas dividem: a saída dos diálogos, a rolagem até o foco, a roda do mouse, os botões redondos, os menus no controle e
a ordem das camadas (QML offscreen)."""

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QPoint, QPointF, Qt, QUrl
from PySide6.QtGui import QWheelEvent, QWindow
from PySide6.QtQml import QQmlComponent, QQmlEngine
from PySide6.QtTest import QTest

from kyron.jogo import Jogo
from kyron.modelos import tarefas
from tests import apoio_qml_biblioteca
from tests.apoio_qml_biblioteca import _achar, _App, _assentar, _esperar, _tres, ligar_animacoes
from tests.apoio_qml_detalhes import _abrir_pelo_cartao, _cartoes
from tests.apoio_qml_historico import _expr


@pytest.fixture(autouse=True)
def _sem_jogo(monkeypatch):
    monkeypatch.setattr(Jogo, "launch", lambda self, *a, **k: True)


@pytest.fixture
def app(app_qt):  # noqa: ARG001
    aberto = _App(_tres())
    yield aberto
    aberto.fechar()


@pytest.fixture
def animado(app_qt, monkeypatch, tmp_path):  # noqa: ARG001
    ligar_animacoes(monkeypatch, tmp_path)
    aberto = _App(_tres())
    yield aberto
    aberto.fechar()


# --- a saída dos diálogos -----------------------------------------------------------------------------------------------


def _atualizacao(app):
    a = app.atualizador
    a._release, a._pergunta = object(), {"versao": "9.9.9", "notas": "Uma nota<br>" * 8}
    a._perguntando = True
    a.alterado.emit()
    return app.achar("dialogoDaAtualizacao"), lambda: a.responder(False)


def _conflito(app):
    r = app.restauracao
    r._conflito = {"nome": "Alfa", "capa": "", "dica": "x", "backup": {"tempo": "1 h", "sessoes": "2"}, "rotulo": "Backup",
                   "estePc": {"tempo": "3 h", "sessoes": "4"}}  # fmt: skip
    r.alterado.emit()
    return app.achar("dialogoDosDadosDoJogo"), r.cancelarConflito


@pytest.mark.parametrize("abrir", [_atualizacao, _conflito])
def test_o_dialogo_sai_como_estava(animado, abrir):
    """O modelo se esvazia no instante em que fecha; o cartão sai com o tamanho e o desenho do último quadro. O desenho em si só se
    confere na placa de vídeo: o renderizador por software dos testes borra o texto da cópia."""
    dialogo, fechar = abrir(animado)
    _assentar(40)
    cartao, copia = _achar(dialogo, "cartaoDoDialogo"), _achar(dialogo, "copiaDoDialogo")
    tamanho = cartao.width(), cartao.height()
    assert copia.property("live") is True and copia.parentItem().width() == 0
    fechar()
    _expr(cartao, "relogio.stop()")
    _assentar(3)
    assert dialogo.property("aberto") is False and dialogo.property("visible") is True
    assert (cartao.width(), cartao.height()) == tamanho
    assert (copia.parentItem().width(), copia.parentItem().height()) == tamanho
    assert copia.property("live") is False and copia.property("hideSource") is True
    _expr(cartao, "moldura._assentar()")
    assert dialogo.property("visible") is False


# --- a rolagem até o foco -----------------------------------------------------------------------------------------------


def _a_vista(item, rolagem):
    y = item.mapToItem(rolagem, QPointF(0, 0)).y()
    return y >= 0 and y + item.height() <= rolagem.height()


def test_foco_inicial_da_pagina_do_jogo_fica_a_vista(app):
    app.janela.resize(600, 500)
    _assentar(5)
    _abrir_pelo_cartao(app)
    _assentar(10)
    assert _a_vista(app.janela.property("activeFocusItem"), app.achar("rolagemDaPagina"))


def test_tab_na_pagina_do_jogo_mostra_o_botao_focado(app):
    _abrir_pelo_cartao(app)
    app.janela.resize(600, 500)
    _assentar(10)
    botao, rolagem = app.achar("botaoEditar"), app.achar("rolagemDaPagina")
    rolagem.setProperty("contentY", 0)
    assert not _a_vista(botao, rolagem)
    botao.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    assert _a_vista(botao, rolagem)


_LISTAS = b"""import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Window
Window {
    width: 300; height: 300; visible: true
    property alias fora: fora
    property alias dentro: dentro
    property alias itens: itens
    property alias controle: controle
    Flickable {
        id: fora
        anchors.fill: parent
        contentWidth: width; contentHeight: 1000
        topMargin: 10; bottomMargin: 20
        RolagemAoFoco { alvo: fora }
        RolagemDaRoda { objectName: "roda"; alvo: fora }
        Flickable {
            id: dentro
            RolagemDaRoda { alvo: dentro }
            y: 500; width: 300; height: 200
            contentWidth: width; contentHeight: 800
            boundsBehavior: Flickable.StopAtBounds
            Control { id: controle; y: 400; width: 300; height: 40 }
            Column {
                Repeater { id: itens; model: 20; Item { width: 300; height: 40; activeFocusOnTab: true } }
            }
        }
    }
}
"""


@pytest.fixture
def listas(app_qt):  # noqa: ARG001
    motor = QQmlEngine()
    componente = QQmlComponent(motor)
    componente.setData(_LISTAS, QUrl.fromLocalFile(str(apoio_qml_biblioteca.QML / "_listas.qml")))
    janela = componente.create()
    assert janela is not None, componente.errorString()
    _assentar()
    yield janela
    janela.close()
    janela.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_rola_de_dentro_para_fora_sem_passar_das_pontas(listas):
    def focar(i):
        _expr(listas, f"itens.itemAt({i}).forceActiveFocus()")
        return _expr(listas, "fora.contentY"), _expr(listas, "dentro.contentY")

    fora, dentro = focar(10)
    assert dentro == 10 * 40 + 40 - 200 + 8  # com 8 de folga
    assert 500 + 440 - dentro <= fora + 300  # a lista de fora mostra a linha onde a de dentro a deixou
    assert focar(19)[1] == 800 - 200  # a última, no fim
    assert focar(0)[1] == 0
    listas.setProperty("height", 1100)  # cabe tudo: o começo é a margem
    _assentar()
    assert focar(3)[0] <= 0


def _girar(janela, x, y, entalhes):
    ponto = QPointF(x, y)
    QCoreApplication.sendEvent(janela, QWheelEvent(ponto, janela.mapToGlobal(ponto), QPoint(), QPoint(0, 120 * entalhes),
        Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False))  # fmt: skip


def test_sem_animacoes_a_roda_anda_de_uma_vez(listas):
    _girar(listas, 150, 100, -1)
    assert _expr(listas, "fora.contentY") == pytest.approx(-10 + 300 ** (2 / 3))
    _girar(listas, 150, 100, 5)
    assert _expr(listas, "fora.contentY") == -10  # a margem de cima


def test_com_animacoes_a_roda_anda_pela_mola(app_qt, monkeypatch, tmp_path, request):  # noqa: ARG001
    ligar_animacoes(monkeypatch, tmp_path)
    listas = request.getfixturevalue("listas")
    _girar(listas, 150, 100, -1)
    assert _achar(_achar(listas, "roda"), "molaDaRoda").property("correndo") is True
    assert _esperar(lambda: _expr(listas, "fora.contentY") == -10 + 120)


def test_a_lista_que_cabe_inteira_deixa_a_roda_para_a_de_fora(listas):
    _expr(listas, "fora.contentY = 450; dentro.contentHeight = 150")
    _assentar()
    _girar(listas, 150, 150, 1)
    assert _expr(listas, "fora.contentY") == pytest.approx(450 - 300 ** (2 / 3))


def test_o_clique_nao_rola_a_lista_sob_o_ponteiro(listas):
    """O botão cortado pela borda sairia de baixo do ponteiro entre apertar e soltar."""
    fim = _expr(listas, "controle.y") - 200 + 10
    _expr(listas, f"fora.contentY = {450}")
    _expr(listas, f"dentro.contentY = {fim}")
    _expr(listas, "controle.forceActiveFocus(Qt.MouseFocusReason)")
    assert _expr(listas, "dentro.contentY") == fim
    _expr(listas, "itens.itemAt(8).forceActiveFocus(); controle.forceActiveFocus(Qt.TabFocusReason)")
    assert _expr(listas, "dentro.contentY") > fim


def test_voltar_a_janela_nao_rola_ate_o_foco(app):
    """Quem rolou para longe do foco e foi a outro programa volta ao ponto em que estava."""
    _abrir_pelo_cartao(app)
    app.janela.resize(600, 500)
    _assentar(10)
    app.achar("botaoEditar").forceActiveFocus(Qt.FocusReason.TabFocusReason)
    rolagem = app.achar("rolagemDaPagina")
    rolagem.setProperty("contentY", 0)
    outra = QWindow()
    outra.show()
    outra.requestActivate()
    assert _esperar(lambda: not app.janela.isActive())
    app.janela.requestActivate()
    assert _esperar(lambda: app.janela.isActive() and app.janela.property("activeFocusItem") is not None)
    _assentar()
    assert rolagem.property("contentY") == 0
    outra.close()


# --- o controle, os menus e as camadas ------------------------------------------------------------------------------------


def test_o_controle_anda_no_menu_de_adicionar(app):
    app.achar("botaoAdicionar").forceActiveFocus()
    app.controle.ativar.emit()
    _assentar(5)
    menu, grade = app.achar("menuDeAdicionar"), app.achar("grade")
    assert menu.property("opened") is True and app.janela.property("popupAberto") is True
    antes = grade.property("currentIndex")
    app.controle.mover.emit(0, 1)
    _assentar(5)
    assert menu.property("opened") is True and menu.property("currentIndex") >= 0
    app.controle.mover.emit(1, 0)
    assert grade.property("currentIndex") == antes
    app.controle.voltar.emit()
    assert _esperar(lambda: menu.property("opened") is False)
    assert app.janela.property("popupAberto") is False


def test_os_menus_da_barra_fecham_quando_o_big_picture_entra(app_qt):  # noqa: ARG001
    for nome in ("menuDeAdicionar", "menuPrincipal"):
        app = _App(_tres(), animacoes=False)
        menu = app.achar(nome)
        menu.open()
        _assentar(3)
        app.big_picture.entrar()
        assert _esperar(lambda app=app: app.big_picture.property("visivel"))
        assert _esperar(lambda menu=menu: menu.property("opened") is False)
        app.fechar()


def test_a_dica_de_um_botao_nao_conta_como_menu(app):
    dica = _achar(app.achar("botaoMenu"), "dica")
    dica.setProperty("delay", 0)
    dica.setProperty("ativa", True)
    assert _esperar(lambda: dica.property("opened") is True)
    assert app.janela.property("popupAberto") is False


def test_ordem_das_camadas(app):
    """Páginas < Big Picture < sessão < diálogos < avisos: pelo `z` e, no empate, pela ordem do arquivo."""
    irmaos = app.achar("areaDaJanela").childItems()
    ordem = sorted(range(len(irmaos)), key=lambda i: (irmaos[i].z(), i))
    nomes = [irmaos[i].objectName() for i in ordem]
    camadas = ["pagina", "pilha", "bigPicture", "camadaDaSessao", "dialogoDeConquistas", "dialogoDeVersoes", "camadaDeAvisos"]
    lugares = [nomes.index(n) for n in camadas]
    assert lugares == sorted(lugares)


# --- os botões redondos e os avisos ---------------------------------------------------------------------------------------


@pytest.mark.parametrize("tecla", [Qt.Key.Key_Return, Qt.Key.Key_Space])
def test_o_teclado_aciona_o_botao_das_tarefas(app, tecla):
    tarefa = tarefas.comecar("Importação", 2)
    circulo = app.achar("circuloDasTarefas")
    assert _esperar(lambda: circulo.property("enabled") is True)
    circulo.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    QTest.keyClick(app.janela, tecla)
    assert _esperar(lambda: app.painel_das_tarefas.property("aberta") is True)
    tarefa.terminar()
    app.painel_das_tarefas.setProperty("aberta", False)
    _assentar()


def test_os_botoes_da_janela_tem_nome_e_o_titulo_e_anunciado(app):
    nomes = {n: _expr(app.achar(n), "Accessible.name") for n in ("minimizarDaBarra", "maximizarDaBarra", "fecharDaBarra")}
    assert nomes == {"minimizarDaBarra": "Minimizar", "maximizarDaBarra": "Maximizar", "fecharDaBarra": "Fechar"}
    for nome in nomes:
        botao = app.achar(nome)
        assert _expr(botao, "Accessible.role === Accessible.Button") is True
        assert botao.property("focusPolicy") == Qt.FocusPolicy.NoFocus  # fora do Tab, como os do Windows
    titulo = app.achar("tituloDaBarraTexto")
    assert _expr(titulo, "Accessible.role === Accessible.Heading") is True
    assert _expr(titulo, "Accessible.name") == "Todos os jogos"


def test_o_aviso_tem_papel_e_texto_para_o_leitor_de_tela(app):
    app.ponte.fila.adicionar("Jogo removido")
    _assentar()
    aviso = app.achar("aviso")
    assert _expr(aviso, "Accessible.role === Accessible.AlertMessage") is True
    assert _expr(aviso, "Accessible.name") == "Jogo removido"


def test_o_clique_no_botao_do_cartao_nao_abre_o_jogo(app, monkeypatch):
    iniciados = []
    monkeypatch.setattr(type(app.todos), "iniciar", lambda self, jogo_id: iniciados.append(jogo_id), raising=False)
    cartao = _cartoes(app)[0]
    cartao.setProperty("passando", True)
    assert _esperar(lambda: _achar(cartao, "botaoMais") is not None)
    botao = _achar(cartao, "botaoMais")
    QTest.mouseClick(app.janela, Qt.MouseButton.LeftButton, pos=botao.mapToScene(botao.boundingRect().center()).toPoint())
    assert _esperar(lambda: app.achar("menuDoJogo").property("visible") is True)
    assert app.janela.property("paginaAtual") == "todos"


# --- o "Tempo de jogo" ----------------------------------------------------------------------------------------------------


def test_a_mola_interrompida_continua_de_onde_estava(animado):
    _expr(animado.janela, "empurrar(paginaDoTempoDeJogo)")
    _assentar(50)
    pagina = animado.achar("paginaDoTempoDeJogo")
    _expr(pagina, "animar(0)")
    assert pagina.property("progresso") < 0.1
    assert _esperar(lambda: pagina.property("progresso") > 0.5)
    antes = pagina.property("progresso")
    _expr(pagina, "animar(0)")
    assert pagina.property("progresso") == pytest.approx(antes, abs=0.15)


# --- a base das janelas ---------------------------------------------------------------------------------------------------

_AGENTE = """import QtQuick
QtObject {
    property var registrados: []
    function setup(janela) { janela.minimumWidth = 0; janela.maximumWidth = 9999; janela.width = 50; janela.height = 50 }
    function setWindowAttribute(nome, valor) {}
    function setTitleBar(item) {}
    function botaoDeSistema(qual, item) { registrados = registrados.concat(qual) }
}
"""


def test_a_janela_propria_refaz_o_tamanho_depois_do_setup_e_segue_o_conteudo(app_qt, monkeypatch, tmp_path):  # noqa: ARG001
    ligar_animacoes(monkeypatch, tmp_path)
    (tmp_path / "qml" / "AgenteDaJanela.qml").write_text(_AGENTE, encoding="utf-8")
    motor = QQmlEngine()
    componente = QQmlComponent(motor)
    componente.setData(b"""import QtQuick
JanelaPropria {
    property real texto: 100
    larguraPedida: 300; alturaPedida: 80 + texto
    barra { comMaximizar: false }
}
""", QUrl.fromLocalFile(str(tmp_path / "qml" / "_janela.qml")))  # fmt: skip
    janela = componente.create()
    assert janela is not None, componente.errorString()
    assert janela.property("agentePronto") is True
    assert _expr(janela, "agente.registrados.join()") == "minimizar,fechar"
    limites = ("width", "minimumWidth", "maximumWidth", "height", "minimumHeight", "maximumHeight")
    assert [janela.property(n) for n in limites] == [300, 300, 300, 180, 180, 180]
    janela.setProperty("texto", 200)
    assert [janela.property(n) for n in limites] == [300, 300, 300, 280, 280, 280]
    janela.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
