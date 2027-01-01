# test_qml_telas.py
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""As partes comuns das telas: a lista das linhas de escolha, a lista dos seletores, a página do jogo e o foco do teclado nas linhas
das Preferências (QML offscreen)."""

import pytest
from PIL import Image
from PySide6.QtCore import Q_ARG, QCoreApplication, QMetaObject, QPoint, QPointF, Qt, QUrl
from PySide6.QtGui import QFontDatabase, QWheelEvent
from PySide6.QtTest import QTest

from kyron import shared
from kyron.jogo import Jogo
from tests.apoio_edicao import jogo
from tests.apoio_janela_atualizacao import Janela
from tests.apoio_qml_biblioteca import _achar, _esperar, ligar_animacoes
from tests.apoio_qml_detalhes import _abrir_pelo_cartao
from tests.apoio_qml_preferencias import _abrir, _avaliar, app  # noqa: F401


@pytest.fixture(autouse=True)
def _preparo(app_qt, monkeypatch):  # noqa: ARG001
    """Sem as fontes, o offscreen mediria os textos em quadradinhos."""
    for arquivo in ("segoeui.ttf", "seguisb.ttf", "segoeuib.ttf"):
        QFontDatabase.addApplicationFont("C:/Windows/Fonts/" + arquivo)
    monkeypatch.setattr(Jogo, "launch", lambda self, *a, **k: True)


def _tecla(app, tecla, modificador=Qt.KeyboardModifier.NoModifier):  # noqa: F811
    QTest.keyClick(app.janela, tecla, modificador)


# --- a lista das linhas de escolha --------------------------------------------------------------------------------------


def _lista(app, caixa):  # noqa: F811
    """O topo e a base da lista aberta, na janela, e a `ListView`."""
    assert _esperar(lambda: _avaliar(caixa, "popup.opened"))
    _esperar(limite=0.2)
    return _avaliar(caixa, "popup.contentItem"), _avaliar(caixa, "popup.contentItem.mapToItem(null, 0, 0).y - popup.padding"), _avaliar(caixa, "popup.height")


def _opcao_a_vista(lista, indice):
    item = _avaliar(lista, f"itemAtIndex({indice})")
    if item is None:
        return False
    y = item.mapToItem(lista, QPointF(0, 0)).y()
    return y >= -0.5 and y + item.height() <= lista.height() + 0.5


@pytest.mark.parametrize("altura", [795, 420])
def test_a_lista_de_idiomas_cabe_na_janela_e_abre_no_item_atual(app, altura):  # noqa: F811
    app.janela.resize(900, altura)
    ultimo = len(app.preferencias.opcoesDeIdioma)
    app.preferencias.definirTexto("idioma-do-jogador", app.preferencias.opcoesDeIdioma[ultimo - 1]["codigo"])
    _abrir(app, "geral")
    caixa = app.achar("linhaDoIdiomaDosJogosCaixa")
    caixa.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    _esperar(limite=0.2)
    _tecla(app, Qt.Key.Key_Return)
    lista, topo, tamanho = _lista(app, caixa)
    assert topo >= 0 and topo + tamanho <= app.janela.height()
    assert lista.property("contentHeight") > lista.height()
    assert _opcao_a_vista(lista, ultimo)
    # O teclado vai até a outra ponta, e a lista o acompanha.
    _tecla(app, Qt.Key.Key_Home)
    assert _esperar(lambda: _opcao_a_vista(lista, 0))
    _tecla(app, Qt.Key.Key_Return)
    assert _esperar(lambda: not _avaliar(caixa, "popup.visible"))
    assert shared.schema.get_string("idioma-do-jogador") == ""


def test_a_lista_de_idiomas_rola_com_a_roda_e_com_o_controle(app):  # noqa: F811
    _abrir(app, "geral")
    caixa = app.achar("linhaDoIdiomaDosJogosCaixa")
    caixa.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    app.controle.ativar.emit()
    lista, _topo, _tamanho = _lista(app, caixa)
    antes = lista.property("contentY")
    roda = next(i for i in lista.childItems() + _avaliar(lista, "contentItem").childItems() if i.property("passo") is not None)
    assert roda.property("cabeRolar") is True
    QMetaObject.invokeMethod(roda, "rolar", Qt.ConnectionType.DirectConnection, Q_ARG("QVariant", 2))
    assert lista.property("contentY") > antes
    for _ in range(40):
        app.controle.mover.emit(0, 1)
    assert _avaliar(caixa, "highlightedIndex") == caixa.property("count") - 1
    assert _esperar(lambda: _opcao_a_vista(lista, caixa.property("count") - 1))


def test_lista_curta_continua_do_tamanho_das_opcoes(app):  # noqa: F811
    _abrir(app, "conquistas")
    caixa = app.achar("linhaDaPosicaoDoAvisoCaixa")
    _avaliar(caixa, "popup.open()")
    lista, _topo, tamanho = _lista(app, caixa)
    assert tamanho == 4 * 32 + 12 and lista.property("contentHeight") == lista.height()
    nomes = [_avaliar(_avaliar(lista, f"itemAtIndex({i})"), "Accessible.name") for i in range(4)]
    assert nomes[0] == "Canto superior esquerdo"
    largura = _avaliar(caixa, "popup.width")
    maior = max(_avaliar(_avaliar(lista, f"itemAtIndex({i})"), "implicitWidth") for i in range(4))
    assert largura >= min(maior, 180)


# --- o teclado nas linhas das Preferências ------------------------------------------------------------------------------


def test_a_seta_da_linha_expansora_mostra_o_foco_e_expande(app):  # noqa: F811
    shared.schema.set_boolean("shortcuts", True)
    _abrir(app, "importacao")
    chave, seta = app.achar("interruptor-shortcutsChave"), app.achar("interruptor-shortcutsSeta")
    chave.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    _tecla(app, Qt.Key.Key_Tab)
    assert seta.hasActiveFocus() and seta.property("visualFocus") is True
    assert _achar(seta, "anelDeFoco").property("ativo") is True
    linha = app.achar("interruptor-shortcuts")
    for esperado in (True, False):
        _tecla(app, Qt.Key.Key_Return)
        assert linha.property("expandida") is esperado


@pytest.mark.parametrize("tecla", [Qt.Key.Key_Return, Qt.Key.Key_Space])
def test_o_link_da_chave_abre_pelo_teclado(app, monkeypatch, tecla):  # noqa: F811
    abertos = []
    monkeypatch.setattr(type(app.preferencias), "abrirEndereco", lambda _self, endereco: abertos.append(endereco), raising=True)
    _abrir(app, "metadados")
    grupo, texto = app.achar("grupoSteamGridDB"), app.achar("grupoSteamGridDBDescricao")
    grupo.linkAcionado.connect(abertos.append)
    app.achar("campoDaChaveDoSgdb").forceActiveFocus(Qt.FocusReason.TabFocusReason)
    _tecla(app, Qt.Key.Key_Backtab, Qt.KeyboardModifier.ShiftModifier)
    assert texto.hasActiveFocus() and _achar(texto, "anelDeFoco").property("ativo") is True
    assert "<a" not in _avaliar(texto, "Accessible.name") and "Obtenha aqui" in _avaliar(texto, "Accessible.name")
    _tecla(app, tecla)
    assert "https://www.steamgriddb.com/profile/preferences/api" in abertos


def test_descricao_sem_link_fica_fora_do_tab(app):  # noqa: F811
    _abrir(app, "monitores")
    assert app.achar("grupoPapelDeParedeDescricao").property("activeFocusOnTab") is False


# --- a página do jogo ---------------------------------------------------------------------------------------------------


def _pagina_com_dlcs(app):  # noqa: F811
    pagina = _abrir_pelo_cartao(app)
    app.detalhes._mesclar({"dlcs": ["Um", "Dois"]})  # noqa: SLF001
    assert _esperar(lambda: app.achar("botaoDlcs").isVisible())
    return pagina


def test_o_botao_dos_dlcs_entra_no_caminho_das_setas_e_do_controle(app):  # noqa: F811
    _pagina_com_dlcs(app)
    dlcs = app.achar("botaoDlcs")
    app.achar("botaoStatus").forceActiveFocus(Qt.FocusReason.TabFocusReason)
    for _ in range(2):
        if not dlcs.hasActiveFocus():
            _tecla(app, Qt.Key.Key_Right)
    assert dlcs.hasActiveFocus()
    app.controle.mover.emit(-1, 0)
    assert not dlcs.hasActiveFocus()
    app.controle.mover.emit(1, 0)
    assert dlcs.hasActiveFocus()


def test_com_o_menu_dos_dlcs_aberto_o_controle_fica_nele(app):  # noqa: F811
    _pagina_com_dlcs(app)
    dlcs, menu = app.achar("botaoDlcs"), app.achar("menuDeDlcs")
    dlcs.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    app.controle.ativar.emit()
    assert _esperar(lambda: menu.property("opened") is True)
    assert _esperar(lambda: app.janela.property("popupAberto") is True)
    app.controle.mover.emit(0, 1)
    assert menu.property("opened") is True and not app.achar("botaoJogarDaPagina").hasActiveFocus()
    app.controle.voltar.emit()
    assert _esperar(lambda: menu.property("opened") is False)
    assert app.janela.property("paginaAtual") not in ("todos", "zerados")
    assert _esperar(lambda: app.janela.property("popupAberto") is False)


def test_a_capa_animada_pausa_coberta_e_volta_de_onde_parou(app, tmp_path):  # noqa: F811
    gif = tmp_path / "capa.gif"
    quadros = [Image.new("RGB", (50, 75), (i * 25, 0, 0)) for i in range(1, 9)]
    Image.new("RGB", (50, 75)).save(gif, save_all=True, append_images=quadros, duration=60, loop=0)
    _abrir_pelo_cartao(app)
    app.detalhes._mesclar({"capaAnimada": QUrl.fromLocalFile(str(gif)).toString()})  # noqa: SLF001
    animada = app.achar("capaAnimadaDaPagina")
    assert _esperar(lambda: (animada.property("currentFrame") or 0) >= 2)
    app.big_picture._visivel = True  # noqa: SLF001
    app.big_picture.alterado.emit()
    assert _esperar(lambda: animada.property("paused") is True)
    parado, origem = animada.property("currentFrame"), animada.property("source")
    _esperar(limite=0.3)
    assert animada.property("currentFrame") == parado and animada.property("source") == origem
    app.big_picture._visivel = False  # noqa: SLF001
    app.big_picture.alterado.emit()
    assert animada.property("paused") is False and animada.property("currentFrame") == parado
    assert _esperar(lambda: animada.property("currentFrame") != parado)


# --- "Dados do jogo" ----------------------------------------------------------------------------------------------------


def _conflito(app, **campos):  # noqa: F811
    app.restauracao._conflito = {"nome": "Alfa", "capa": "", "dica": "", "rotulo": "Backup", "rotuloDeManter": "Manter backup",  # noqa: SLF001
                                 "backup": {}, "estePc": {}, **campos}  # fmt: skip
    app.restauracao.alterado.emit()
    _esperar(limite=0.3)
    return _achar(app.achar("dialogoDosDadosDoJogo"), "cartaoDoDialogo")


def test_nome_longo_cabe_no_cartao_do_conflito(app):  # noqa: F811
    cartao = _conflito(app, nome="The Elder Scrolls V: Skyrim Special Edition " * 4, dica="Mesclar dados: 11,7 horas em 2 sessões " * 5)
    for objeto in ("nomeDoConflito", "dicaDoConflito"):
        item = app.achar(objeto)
        x = item.mapToItem(cartao, QPointF(0, 0)).x()
        assert x >= 0 and x + item.width() <= cartao.width() and item.property("contentWidth") <= item.width() + 1, objeto
    assert app.achar("nomeDoConflito").property("truncated") is True


def test_o_conflito_de_um_jogo_removido_nao_fala_em_backup(app):  # noqa: F811
    _conflito(app, rotulo="Jogo removido", rotuloDeManter="Manter jogo removido")
    assert app.achar("rotuloDoCartaoBackup").property("text") == "Jogo removido"
    assert app.achar("botaoManterBackup").property("text") == "Manter jogo removido"


# --- a lista dos seletores ----------------------------------------------------------------------------------------------


@pytest.fixture
def muitos(app_qt, store, monkeypatch):  # noqa: ARG001
    """Os Zerados com 200 desinstalados."""
    for n in range(200):
        jogo(store, 1000 + n, removed=True, name=f"Jogo {n:03d}")
    j = Janela()
    j.zerados_manuais.abrir()
    assert _esperar(lambda: j.achar("zeradosLista").property("count") == 200)
    _esperar(limite=0.4)
    yield j
    j.fechar()


def _linhas_criadas(janela):
    conteudo = _avaliar(janela.achar("zeradosLista"), "contentItem")
    return [i for i in conteudo.childItems() if i.objectName().startswith("zeradosLinha") and i.isVisible()]


def _focada(janela):
    item = janela.janela.activeFocusItem()
    return int(item.objectName().removeprefix("zeradosLinha").removesuffix("Botao")) if item.objectName().startswith("zeradosLinha") else item.objectName()


def _inteira_na_lista(janela, item):
    lista = janela.achar("zeradosLista")
    y = item.mapToItem(lista, QPointF(0, 0)).y()
    return y >= 0 and y + item.height() <= lista.height()


def test_a_lista_do_seletor_so_cria_as_linhas_a_vista_e_fica_num_cartao(muitos):
    criadas = _linhas_criadas(muitos)
    assert 5 < len(criadas) < 40
    primeira = muitos.achar("zeradosLinha0")
    assert primeira.property("primeira") is True and primeira.property("ultima") is False
    assert primeira.mapToItem(muitos.achar("zeradosLista"), QPointF(0, 0)).y() == 12


@pytest.mark.parametrize(("adiante", "atras"), [
    ((Qt.Key.Key_Down, Qt.KeyboardModifier.NoModifier), (Qt.Key.Key_Up, Qt.KeyboardModifier.NoModifier)),
    ((Qt.Key.Key_Tab, Qt.KeyboardModifier.NoModifier), (Qt.Key.Key_Backtab, Qt.KeyboardModifier.ShiftModifier)),
], ids=["setas", "tab"])  # fmt: skip
def test_o_teclado_percorre_a_lista_longa_em_ordem_com_o_foco_a_vista(muitos, adiante, atras):
    campo = muitos.achar("zeradosCampo")
    campo.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    for n in range(40):
        QTest.keyClick(muitos.janela, *adiante)
        item = muitos.janela.activeFocusItem()
        assert _focada(muitos) == n and item.property("visualFocus") is True and _inteira_na_lista(muitos, item)
    for n in range(38, -1, -1):
        QTest.keyClick(muitos.janela, *atras)
        item = muitos.janela.activeFocusItem()
        assert _focada(muitos) == n and item.property("visualFocus") is True and _inteira_na_lista(muitos, item)
    assert muitos.achar("zeradosLinha0").mapToItem(muitos.achar("zeradosLista"), QPointF(0, 0)).y() == 12  # de volta ao começo
    QTest.keyClick(muitos.janela, *atras)
    assert campo.hasActiveFocus()


def test_o_tab_sai_da_lista_depois_da_ultima_linha(muitos):
    dialogo = muitos.achar("seletorDeZerados")
    _avaliar(dialogo, "moverFoco(199)")
    ultima, lista = muitos.achar("zeradosLinha199"), muitos.achar("zeradosLista")
    assert _focada(muitos) == 199 and ultima.property("ultima") is True
    assert ultima.mapToItem(lista, QPointF(0, ultima.height())).y() == pytest.approx(lista.height() - 12, abs=1)
    QTest.keyClick(muitos.janela, Qt.Key.Key_Tab)
    assert muitos.janela.activeFocusItem().objectName() == "fecharDoCabecalho"


def test_escolher_na_lista_longa_nao_volta_ao_comeco(muitos):
    """Quem veio marcar os jogos antigos costuma ter vários: a lista e o foco ficam onde estavam."""
    lista = muitos.achar("zeradosLista")
    _avaliar(muitos.achar("seletorDeZerados"), "moverFoco(50)")
    antes = lista.property("contentY")
    QTest.keyClick(muitos.janela, Qt.Key.Key_Return)
    assert _esperar(lambda: lista.property("count") == 199)
    _esperar(limite=0.2)
    assert lista.property("contentY") == pytest.approx(antes, abs=60)
    assert _esperar(lambda: _focada(muitos) == 50)


def _girar(janela, item, entalhes, ponto=None):
    """A roda do mouse sobre o meio do item (ou no ``ponto`` da janela); negativo desce."""
    ponto = ponto or item.mapToScene(QPointF(item.width() / 2, item.height() / 2))
    for _ in range(abs(entalhes)):
        giro = QWheelEvent(ponto, ponto, QPoint(), QPoint(0, 120 if entalhes > 0 else -120), Qt.MouseButton.NoButton,
                           Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False)  # fmt: skip
        QCoreApplication.sendEvent(janela, giro)
        _esperar(limite=0.05)


@pytest.mark.parametrize("por", ["controle", "tab", "clique"])
def test_rolar_com_a_roda_nao_passa_o_foco_a_outro_jogo(muitos, por):
    """As linhas são reaproveitadas ao rolar: a que tem o foco não pode virar a de outro jogo, que o Enter escolheria."""
    lista = muitos.achar("zeradosLista")
    if por == "clique":
        muitos.achar("zeradosLinha3Botao").forceActiveFocus(Qt.FocusReason.MouseFocusReason)
    else:
        muitos.achar("zeradosCampo").forceActiveFocus(Qt.FocusReason.TabFocusReason)
        for _ in range(4):
            if por == "controle":
                muitos.controle.mover.emit(0, 1)
            else:
                QTest.keyClick(muitos.janela, Qt.Key.Key_Tab)
    assert _focada(muitos) == 3
    _girar(muitos.janela, lista, -25)
    assert lista.property("contentY") > 1000
    assert _focada(muitos) == 3
    QTest.keyClick(muitos.janela, Qt.Key.Key_Down)
    assert _focada(muitos) == 4 and _inteira_na_lista(muitos, muitos.janela.activeFocusItem())


@pytest.mark.parametrize(("linha", "pagina"), [("linhaDaPosicaoDoAviso", "conquistas"), ("linhaDoIdiomaDosJogos", "geral")])
def test_a_roda_sobre_a_lista_aberta_nao_a_fecha_nem_rola_a_pagina(app, linha, pagina):  # noqa: F811
    app.janela.resize(900, 560)
    _abrir(app, pagina)
    caixa = app.achar(linha + "Caixa")
    caixa.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    _esperar(limite=0.4)
    atras = caixa.parentItem()
    while atras.property("contentY") is None:
        atras = atras.parentItem()
    assert atras.property("contentHeight") > atras.height()
    _tecla(app, Qt.Key.Key_Return)
    lista, _topo, _tamanho = _lista(app, caixa)
    antes = atras.property("contentY")
    for entalhes in (-20, 30):  # passa do fim e volta além do começo
        _girar(app.janela, lista, entalhes)
        assert _avaliar(caixa, "popup.opened") is True and atras.property("contentY") == antes


def test_a_roda_com_o_mouse_na_borda_da_lista_nao_perde_entalhes(monkeypatch, tmp_path, request):
    """A opção sob o ponteiro ganha o realce; se a lista a seguisse, cada entalhe pararia a mola no meio."""
    ligar_animacoes(monkeypatch, tmp_path)
    app = request.getfixturevalue("app")
    _abrir(app, "geral")
    caixa = app.achar("linhaDoIdiomaDosJogosCaixa")
    caixa.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    _tecla(app, Qt.Key.Key_Return)
    lista, _topo, _tamanho = _lista(app, caixa)
    _esperar(limite=0.4)
    lista.setProperty("contentY", 0)
    borda = lista.mapToScene(QPointF(lista.width() / 2, lista.height() - 6))
    fim = lista.property("contentHeight") - lista.height()
    for _ in range(3):
        QTest.mouseMove(app.janela, borda.toPoint())
        _girar(app.janela, lista, -1, borda)
        _esperar(limite=0.1)
    assert _esperar(lambda: lista.property("contentY") >= min(fim, 3 * 120) - 1, 2), lista.property("contentY")


@pytest.mark.parametrize(("botao", "menu"), [("botaoDlcs", "menuDeDlcs"), ("botaoStatus", "menuDeStatus")])
def test_o_controle_entra_no_menu_pelo_primeiro_item(app, botao, menu):  # noqa: F811
    _pagina_com_dlcs(app)
    menu = app.achar(menu)
    app.achar(botao).forceActiveFocus(Qt.FocusReason.TabFocusReason)
    app.controle.ativar.emit()
    assert _esperar(lambda: menu.property("opened") is True)
    for esperado in (0, 1):
        app.controle.mover.emit(0, 1)
        assert menu.property("currentIndex") == esperado
    app.controle.mover.emit(0, -1)
    assert menu.property("currentIndex") == 0
