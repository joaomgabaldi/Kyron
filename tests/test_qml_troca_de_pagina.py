# test_qml_troca_de_pagina.py
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""A troca de página, com as animações ligadas: a barra de títulos entra e sai com a página, igual em toda página e em todo
caminho (QML offscreen)."""

from contextlib import contextmanager

import pytest
from PySide6.QtCore import QPointF, QRect, Qt
from PySide6.QtTest import QTest

from kyron.jogo import Jogo
from kyron.modelos import tempo_de_jogo
from tests.apoio_qml_biblioteca import _achar, _App, _assentar, _esperar, _jogos, ligar_animacoes
from tests.apoio_qml_detalhes import _abrir_pelo_cartao, _foco_dentro_de
from tests.apoio_qml_historico import _expr

_PAGINAS = {
    "tempoDeJogo": "empurrar(paginaDoTempoDeJogo)", "zerados": "empurrar(zerados)",
    "novidades": "empurrar(paginaDasNovidades)", "jogo": "abrirDetalhes('imported_1')",
}  # fmt: skip


@pytest.fixture(autouse=True)
def _sem_leitura_nem_jogo(monkeypatch):
    monkeypatch.setattr(Jogo, "launch", lambda self, *a, **k: True)
    monkeypatch.setattr(tempo_de_jogo, "_iniciar", lambda alvo: alvo())
    monkeypatch.setattr(tempo_de_jogo, "na_thread_principal", lambda funcao, *args: funcao(*args))
    monkeypatch.setattr(tempo_de_jogo.sincronizacao, "talvez", lambda forcar=False: False)


@contextmanager
def _aberto():
    """Jogos bastantes para a grade rolar, e um zerado."""
    app = _App(_jogos((1, "Alfa", {"status": "playing"}), (2, "Beta", {"status": "playing"}),
                      (3, "Gama", {"removed": True, "status": "beaten"}), *[(n, f"Jogo {n}", {}) for n in range(4, 30)]))  # fmt: skip
    try:
        yield app
    finally:
        app.fechar()


@pytest.fixture
def app(app_qt, monkeypatch, tmp_path):
    ligar_animacoes(monkeypatch, tmp_path)
    with _aberto() as aberto:
        _assentar(20)  # a barra clareia quando a janela se torna a ativa
        yield aberto


def _ir(app, codigo):
    """Troca de página e espera o fim do deslize."""
    _expr(app.janela, codigo)
    assert _esperar(lambda: app.janela.property("emTroca") is False)
    _assentar(4)  # o quadro com a página parada, de que sai a cópia da barra


def _parar_em(app, avanco):
    """O deslize parado no meio."""
    _expr(app.janela, f"deslize.stop(); avancoDaTroca = {avanco}")
    _assentar(2)


def _x(item):
    return item.mapToScene(QPointF(0, 0)).x()


def _foto(app, x=0, largura=None):
    app.janela.grabWindow()  # o primeiro desenha o que mudou; o segundo já traz as cópias dele
    barra = app.achar("barraDeTitulo")
    return app.janela.grabWindow().copy(QRect(round(x), 2, round(largura or barra.width()), round(barra.height()) - 4))


def _iguais(a, b):
    """Iguais, sem contar os botões da esquerda (o realce e o anel esmaecem, e o renderizador por software borra o ícone na cópia) e
    os cantos do contorno da janela. O texto pode cair um pixel ao lado: a cópia o arredonda por conta própria."""
    assert a.size() == b.size()
    pontos = [(x, y) for x in range(90, a.width() - 20, 3) for y in range(1, a.height() - 1, 3)]
    vizinhos = [(dx, dy) for dx in (0, -1, 1) for dy in (0, -1, 1)]
    diferentes = [(x, y) for x, y in pontos if all(a.pixel(x, y) != b.pixel(x + dx, y + dy) for dx, dy in vizinhos)]
    return not diferentes


@pytest.mark.parametrize("pagina", _PAGINAS)
def test_na_ida_a_barra_entra_com_a_pagina(app, pagina):
    barra, copia = app.achar("barraDeTitulo"), app.achar("barraDeAntes")
    biblioteca = _foto(app)
    _expr(app.janela, _PAGINAS[pagina])
    assert app.janela.property("paginaAtual") == pagina
    _parar_em(app, 0.5)
    borda = app.janela.property("bordaDaPagina")
    assert borda == app.janela.width() / 2
    assert _x(_expr(app.janela, "paginaDaVez")) == _x(barra) == borda
    assert (_x(copia), copia.width()) == (0, borda)
    # Até a borda, a barra da biblioteca como estava (fora os 32 px da sombra); dali em diante, a da página.
    assert _iguais(_foto(app, 0, borda - 40), _escurecida(app, biblioteca.copy(0, 0, borda - 40, biblioteca.height())))
    nova = _foto(app, borda, borda)
    _expr(app.janela, "_terminarTroca()")
    _assentar(20)
    assert _iguais(nova, _foto(app, 0, borda))
    assert _x(barra) == 0 and copia.width() == 0


def _escurecida(app, imagem):
    """O que o escurecimento da troca faz com a parte ainda descoberta."""
    from PySide6.QtGui import QColor, QPainter  # noqa: PLC0415

    imagem = imagem.copy()
    pintor = QPainter(imagem)
    pintor.fillRect(imagem.rect(), QColor.fromRgbF(0, 0, 6 / 255, 0.2 * app.janela.property("avancoDaTroca")))
    pintor.end()
    return imagem


@pytest.mark.parametrize("pagina", _PAGINAS)
def test_na_volta_a_barra_sai_com_a_pagina(app, pagina):
    barra, copia = app.achar("barraDeTitulo"), app.achar("barraDeAntes")
    _ir(app, _PAGINAS[pagina])
    _assentar(20)  # o realce do botão e a mola do "Tempo de jogo"
    antes = _foto(app)
    _expr(app.janela, "voltar()")
    _parar_em(app, 0.5)
    borda = app.janela.property("bordaDaPagina")
    # A barra de baixo já é a da biblioteca, pronta e parada.
    assert app.janela.property("paginaAtual") == "todos"
    assert barra.property("titulo") == "Todos os jogos"
    assert app.achar("botaoAdicionar").isVisible() and not app.achar("botaoVoltar").isVisible()
    assert app.achar("lateralDaBarra").isVisible() is False
    assert _x(barra) == 0
    # E a da página vai com ela: cor, coluna, fundo, botões e título.
    assert _x(_expr(app.janela, "_cima")) == _x(copia) == borda
    assert copia.width() == app.janela.width() - borda
    assert _iguais(_foto(app, borda, borda), antes.copy(0, 0, borda, antes.height()))
    _expr(app.janela, "_terminarTroca()")
    assert app.achar("pilha").property("depth") == 0
    assert copia.width() == 0


def test_entre_duas_paginas_a_de_baixo_recua_com_a_barra_dela(app):
    _ir(app, _PAGINAS["jogo"])
    barra, jogo = app.achar("barraDeTitulo"), _expr(app.janela, "paginaDaVez")
    for avanco, codigo in ((0.5, _PAGINAS["tempoDeJogo"]), (0.3, "voltar()")):
        _expr(app.janela, codigo)
        _parar_em(app, avanco)
        recuo = app.janela.property("recuoDaPagina")
        assert recuo < 0 and jogo.isVisible()
        da_barra = app.achar("copiaDaBarra") if codigo != "voltar()" else barra
        assert _x(jogo) == _x(da_barra) == recuo
        assert app.janela.property("bordaDaPagina") == round(app.janela.width() * (1 - avanco))
        _ir(app, "_terminarTroca()")
    assert app.janela.property("paginaAtual") == "jogo"
    assert _x(jogo) == 0 and barra.property("transparente") is True
    # A segunda volta parte do lugar, como a primeira.
    _expr(app.janela, "voltar()")
    assert app.janela.property("bordaDaPagina") < 30 and app.janela.property("emTroca") is True


def test_voltar_no_meio_da_ida_continua_de_onde_a_pagina_esta(app):
    _ir(app, _PAGINAS["zerados"])
    _expr(app.janela, _PAGINAS["jogo"])
    _parar_em(app, 0.4)
    borda = app.janela.property("bordaDaPagina")
    entrando = _foto(app, borda, 400)
    _expr(app.janela, "voltar()")
    assert abs(app.janela.property("bordaDaPagina") - borda) < 30
    _parar_em(app, 0.4)
    assert app.janela.property("tituloDaBarra") == "Jogos Zerados"
    assert _iguais(_foto(app, borda, 400), entrando)  # a barra que entrava é a que sai
    assert _esperar(lambda: app.achar("pilha").property("depth") == 2)
    _expr(app.janela, "_terminarTroca()")
    assert app.achar("pilha").property("depth") == 1


def test_duas_voltas_seguidas_pelo_teclado(app):
    _ir(app, _PAGINAS["zerados"])
    _ir(app, _PAGINAS["jogo"])
    QTest.keyClick(app.janela, Qt.Key.Key_Escape)
    _parar_em(app, 0.4)
    assert app.janela.property("paginaAtual") == "zerados"
    zerados = _expr(app.janela, "paginaDaVez")
    antes = _x(zerados)
    QTest.keyClick(app.janela, Qt.Key.Key_Escape)
    assert app.janela.property("paginaAtual") == "todos"
    # Sai de onde estava, sem saltar para o lugar. Pelo começo do deslize: a tecla já deixa passar alguns quadros.
    assert _expr(app.janela, "deslize.from") == pytest.approx(1 - antes / app.janela.width())
    assert _esperar(lambda: app.achar("pilha").property("depth") == 0)
    assert app.detalhes.mostraOJogo("imported_1") is False
    assert _esperar(lambda: app.achar("grade").property("activeFocus"))


@pytest.mark.parametrize("caminho", ["jogo", "tempoDeJogo"])
def test_tecla_durante_a_saida_nao_aciona_a_pagina_que_sai(app, monkeypatch, caminho):
    iniciados = []
    monkeypatch.setattr(Jogo, "launch", lambda self, *a, **k: iniciados.append(1) or True)
    _ir(app, _PAGINAS["jogo"])
    if caminho == "tempoDeJogo":
        _ir(app, _PAGINAS["tempoDeJogo"])
        _expr(app.janela, "voltar()")
        _parar_em(app, 0.5)
    _expr(app.janela, "voltar()")
    _parar_em(app, 0.5)
    QTest.keyClick(app.janela, Qt.Key.Key_Return)
    _assentar()
    assert iniciados == []


def test_clique_durante_a_troca_nao_aciona_a_pagina(app, monkeypatch):
    iniciados = []
    monkeypatch.setattr(Jogo, "launch", lambda self, *a, **k: iniciados.append(1) or True)
    _ir(app, _PAGINAS["jogo"])
    _expr(app.janela, "voltar()")
    _parar_em(app, 0.9)
    botao = app.achar("botaoJogarDaPagina")
    QTest.mouseClick(app.janela, Qt.MouseButton.LeftButton, pos=botao.mapToScene(botao.boundingRect().center()).toPoint())
    _assentar()
    assert iniciados == []


def test_abrir_um_jogo_durante_a_volta_mostra_o_jogo(app):
    _ir(app, _PAGINAS["jogo"])
    _expr(app.janela, "voltar()")
    _parar_em(app, 0.5)
    _ir(app, "abrirDetalhes('imported_2')")
    assert (app.janela.property("paginaAtual"), app.achar("pilha").property("depth")) == ("jogo", 1)
    assert (app.detalhes.jogoId, app.janela.property("tituloDaBarra")) == ("imported_2", "Beta")


def test_reabrir_o_tempo_de_jogo_durante_a_saida_nao_fica_carregando(app, monkeypatch):
    _ir(app, _PAGINAS["tempoDeJogo"])
    leituras = []
    monkeypatch.setattr(tempo_de_jogo, "_iniciar", leituras.append)
    _expr(app.janela, "voltar()")
    _parar_em(app, 0.5)
    _ir(app, _PAGINAS["tempoDeJogo"])
    for ler in leituras:
        ler()
    _assentar()
    assert app.janela.property("paginaAtual") == "tempoDeJogo"
    assert app.tempoDeJogo.carregando is False
    assert _achar(_expr(app.janela, "paginaDaVez"), "carregandoTempoDeJogo").isVisible() is False


def test_anotar_com_o_tempo_de_jogo_por_cima_volta_como_as_outras(app):
    _ir(app, _PAGINAS["jogo"])
    _ir(app, _PAGINAS["tempoDeJogo"])
    app.sessao.anotarPedido.emit("imported_1")
    assert app.janela.property("emTroca") is True and app.janela.property("entrando") is False
    _parar_em(app, 0.5)
    assert app.janela.property("tituloDaBarra") == "Alfa"
    assert _x(app.achar("barraDeTitulo")) == app.janela.property("recuoDaPagina") < 0  # recua, e não vai para fora da janela
    _ir(app, "_terminarTroca()")
    assert _esperar(lambda: app.achar("balaoDaAnotacao").property("opened") is True)


def test_anotar_outro_jogo_entra_sobre_o_tempo_de_jogo_e_volta_a_biblioteca(app):
    _ir(app, _PAGINAS["tempoDeJogo"])
    tempo = _expr(app.janela, "paginaDaVez")
    app.sessao.anotarPedido.emit("imported_1")
    _parar_em(app, 0.5)
    assert tempo.isVisible() and app.janela.property("entrando") is True  # a página de antes fica até ser coberta
    _ir(app, "_terminarTroca()")
    assert _esperar(lambda: app.achar("balaoDaAnotacao").property("opened") is True)
    _ir(app, "voltar()")
    assert (app.janela.property("paginaAtual"), app.achar("pilha").property("depth")) == ("todos", 0)


def test_com_um_modal_as_copias_ficam_sob_o_escurecimento(app):
    _ir(app, _PAGINAS["jogo"])
    app.historico.abrir("imported_1")
    _assentar()
    _expr(app.janela, "voltar()")
    _parar_em(app, 0.5)
    assert app.janela.property("barraTrancada") is True
    assert {app.achar(n).z() for n in ("barraDeTitulo", "barraDeAntes", "sombraNaBarra")} == {0}
    assert app.achar("areaDaJanela").z() == 0  # declarada depois: fica por cima
    assert _foco_dentro_de(app, "dialogoDoHistorico")


def test_clique_duplo_em_voltar_nao_abre_o_menu_de_adicionar(app):
    """O "+" toma o lugar da seta: o segundo clique cai nele."""
    _ir(app, _PAGINAS["zerados"])
    botao = app.achar("botaoVoltar")
    ponto = botao.mapToScene(botao.boundingRect().center()).toPoint()
    QTest.mouseClick(app.janela, Qt.MouseButton.LeftButton, pos=ponto)
    assert app.janela.property("paginaAtual") == "todos"
    _assentar(2)
    QTest.mouseClick(app.janela, Qt.MouseButton.LeftButton, pos=ponto)
    _assentar(2)
    menu = app.achar("menuDeAdicionar")
    assert menu.property("opened") is False
    QTest.qWait(600)
    QTest.mouseClick(app.janela, Qt.MouseButton.LeftButton, pos=ponto)
    assert _esperar(lambda: menu.property("opened") is True)


@pytest.mark.parametrize("pelo_controle", [True, False])
def test_logo_depois_de_voltar_o_teclado_e_o_controle_abrem_o_menu_de_adicionar(app, pelo_controle):
    """A espera do clique duplo é só do mouse: no teclado e no controle o "+" não está sob o dedo de quem voltou."""
    _ir(app, _PAGINAS["zerados"])
    for nome in ("botaoVoltar", "botaoAdicionar"):
        app.achar(nome).forceActiveFocus(Qt.FocusReason.TabFocusReason)
        if pelo_controle:
            app.controle.ativar.emit()
        else:
            QTest.keyClick(app.janela, Qt.Key.Key_Return)
    assert _esperar(lambda: app.achar("menuDeAdicionar").property("opened") is True, 1)


@pytest.mark.parametrize("pagina", _PAGINAS)
def test_dialogo_aberto_durante_a_volta_fica_com_o_foco(app, pagina):
    """A página a que se volta se ativa no fim do deslize, e não tira o foco do diálogo aberto nesse meio-tempo."""
    _ir(app, _PAGINAS[pagina])
    _expr(app.janela, "empurrar(zerados)")
    _assentar(4)
    _expr(app.janela, "voltar()")
    _parar_em(app, 0.5)
    app.historico.abrir("imported_1")
    assert _esperar(lambda: _foco_dentro_de(app, "dialogoDoHistorico"))
    _ir(app, "_terminarTroca()")
    assert app.janela.property("paginaAtual") == pagina
    assert _foco_dentro_de(app, "dialogoDoHistorico")


def test_a_sombra_da_barra_vai_com_a_barra_dela(app):
    """Com a grade rolada, a sombra é da biblioteca: não passa por cima da página, nem na ida nem na volta."""
    _expr(app.janela, "todos.focarJogo('imported_25')")
    _assentar(20)
    assert app.janela.property("sombraDaBarra") is True
    sombra = app.achar("sombraDaBarra")
    _expr(app.janela, _PAGINAS["tempoDeJogo"])
    _parar_em(app, 0.5)
    assert sombra.isVisible() is False and app.janela.property("_sombraDeAntes") is True
    _ir(app, "_terminarTroca()")
    _expr(app.janela, "voltar()")
    _parar_em(app, 0.5)
    assert sombra.property("opacity") == 1 and sombra.width() == app.janela.property("bordaDaPagina")


@pytest.mark.parametrize("pagina", _PAGINAS)
def test_sem_animacoes_a_troca_e_na_hora(app_qt, pagina):
    with _aberto() as app:
        _expr(app.janela, _PAGINAS[pagina])
        assert app.janela.property("emTroca") is False
        assert app.janela.property("paginaAtual") == pagina
        assert _x(app.achar("barraDeTitulo")) == 0 and app.achar("barraDeAntes").width() == 0
        _expr(app.janela, "voltar()")
        assert app.janela.property("emTroca") is False
        assert app.achar("pilha").property("depth") == 0


def test_pagina_que_sai_sem_animacoes_devolve_o_foco(app_qt):
    with _aberto() as app:
        _abrir_pelo_cartao(app)
        _assentar(5)
        QTest.keyClick(app.janela, Qt.Key.Key_Escape)
        assert _esperar(lambda: app.achar("grade").property("activeFocus"))
