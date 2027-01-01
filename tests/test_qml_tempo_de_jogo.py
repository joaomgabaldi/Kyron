# test_qml_tempo_de_jogo.py
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""A página "Tempo de jogo" na tela: o botão da barra, as visões, o detalhamento e "Mesclar versões" (QML offscreen)."""

from datetime import date, datetime

import pytest
from PySide6.QtCore import Q_ARG, QMetaObject, QPoint, QSize, Qt, QUrl
from PySide6.QtGui import QFontDatabase, QImage
from PySide6.QtTest import QTest

from kyron import idioma
from kyron.jogo import Jogo
from kyron.modelos import tempo_de_jogo as modulo
from kyron.modelos.provedor_de_icones import ProvedorDeIcones
from kyron.playstation import dados, versoes
from kyron.playstation.api import Titulo
from kyron.utils import session_log
from tests.apoio_qml_biblioteca import _achar, _App, _assentar, _esperar, _jogos
from tests.apoio_qml_detalhes import _clicar
from tests.apoio_qml_historico import _caixa, _expr, _todos

_CONTA = "1234567890"


def _ts(*args):
    return int(datetime(*args).timestamp())


@pytest.fixture(autouse=True)
def _leitura_na_hora(monkeypatch):
    monkeypatch.setattr(Jogo, "launch", lambda self, *a, **k: True)
    monkeypatch.setattr(modulo, "_iniciar", lambda alvo: alvo())
    monkeypatch.setattr(modulo, "na_thread_principal", lambda funcao, *args: funcao(*args))
    monkeypatch.setattr(modulo, "_hoje", lambda: date(2026, 12, 9))
    monkeypatch.setattr(modulo.sincronizacao, "talvez", lambda forcar=False: False)


def _app(*extras):
    """Hades e Celeste no PC (com tempo anterior ao histórico) e Elden Ring no PS5, jogado em dezembro."""
    session_log.record("imported_1", 7200, end=_ts(2026, 12, 8, 21))
    session_log.record("imported_1", 3600, end=_ts(2026, 12, 2, 20))
    session_log.record("imported_2", 5400, end=_ts(2026, 12, 5, 22))
    for vezes, segundos, quando in ((4, 36000, _ts(2026, 11, 1, 12)), (6, 36000 + 14400, _ts(2026, 12, 7, 23))):
        elden = Titulo("PPSA01234_00", "Elden Ring", "ps5", "", vezes, _ts(2026, 1, 2, 10), _ts(2026, 12, 7, 22), segundos)
        dados.registrar(_CONTA, [elden], quando)
    return _App(_jogos((1, "Hades", {"playtime": 36000}), (2, "Celeste", {"playtime": 5400}), *extras))


def _abrir_pagina(app):
    QMetaObject.invokeMethod(app.achar("botaoTempoDeJogo"), "click", Qt.ConnectionType.DirectConnection)
    assert _esperar(lambda: app.janela.property("paginaAtual") == "tempoDeJogo")
    _assentar()
    return app.achar("paginaDoTempoDeJogo")


def _linhas(app):
    """As linhas criadas do ranking (o ListView só cria as que estão à vista), na ordem."""
    lista = app.achar("listaDoTempoDeJogo")
    return [linha for i in range(lista.property("count")) if (linha := _expr(lista, f"itemAtIndex({i})")) is not None]


def _contagem(app):
    return app.achar("listaDoTempoDeJogo").property("count")


def _nomes(app):
    return [linha.property("nome") for linha in _linhas(app)]


def _linha(app, nome):
    return next(linha for linha in _linhas(app) if linha.property("nome") == nome)


def _alvo(app, nome):
    """O botão que cobre a linha (o alias não passa pelo `property` do Python)."""
    return _expr(_linha(app, nome), "alvo")


def _clique(item):
    QMetaObject.invokeMethod(item, "click", Qt.ConnectionType.DirectConnection)
    _assentar()


def test_icone_carrega(app_qt):
    imagem = ProvedorDeIcones().requestImage("tempo-de-jogo/ffffff", QSize(), QSize(32, 32))
    pintados = sum(1 for x in range(32) for y in range(32) if imagem.pixelColor(x, y).alpha() > 0)
    assert pintados > 150


def test_botao_entre_menu_e_trofeu(app_qt):
    app = _app()
    botao = app.achar("botaoTempoDeJogo")
    assert botao.property("visible") is True
    assert botao.property("icone") == "tempo-de-jogo"
    assert botao.property("dica") == "Tempo de jogo"
    x = {nome: _caixa(app.achar(nome))[0] for nome in ("botaoMenu", "botaoTempoDeJogo", "botaoZerados")}
    assert min(x["botaoMenu"], x["botaoZerados"]) < x["botaoTempoDeJogo"] < max(x["botaoMenu"], x["botaoZerados"])
    app.fechar()


def test_botao_abre_a_pagina_e_voltar_fecha(app_qt):
    app = _app()
    _abrir_pagina(app)
    assert app.janela.property("tituloDaBarra") == "Tempo de jogo"
    assert app.achar("botaoTempoDeJogo").property("visible") is False
    assert _nomes(app) == ["Elden Ring", "Hades", "Celeste"]

    _clique(app.achar("botaoVoltar"))
    assert _esperar(lambda: app.janela.property("paginaAtual") == "todos")
    assert app.tempoDeJogo._aberto is False  # noqa: SLF001
    app.fechar()


def test_carregando_esconde_os_numeros(app_qt, monkeypatch):
    leituras = []
    monkeypatch.setattr(modulo, "_iniciar", leituras.append)
    app = _app()
    _abrir_pagina(app)
    assert app.achar("carregandoTempoDeJogo").property("visible") is True
    assert app.achar("cartoesDoTempoDeJogo").property("visible") is False
    leituras.pop()()
    _assentar()
    assert app.achar("carregandoTempoDeJogo").property("visible") is False
    assert app.achar("cartoesDoTempoDeJogo").property("visible") is True
    app.fechar()


def test_trocar_visao_muda_linhas(app_qt):
    app = _app()
    _abrir_pagina(app)
    _clique(app.achar("secao-plataformas"))
    assert app.tempoDeJogo.visao == "plataformas"
    assert _nomes(app) == ["PC", "PS5"]
    assert _linha(app, "PS5").property("ehPlaystation") is True

    # Um grupo leva aos jogos dele; o caminho mostra onde se está, e o Esc volta um nível.
    _clicar(app, _alvo(app, "PC"))
    _assentar()
    assert app.tempoDeJogo.caminho == ["Plataformas", "PC"]
    assert _nomes(app) == ["Hades", "Celeste"]
    QTest.keyClick(app.janela, Qt.Key.Key_Escape)
    _assentar()
    assert app.tempoDeJogo.caminho == ["Plataformas"]
    assert app.janela.property("paginaAtual") == "tempoDeJogo"

    _clique(app.achar("secao-habitos"))
    assert app.achar("gradeDosHabitos").property("visible") is True
    assert _contagem(app) == 0
    app.fechar()


def test_asterisco_e_nota_em_todo_o_periodo(app_qt):
    app = _app()
    _abrir_pagina(app)
    nota = app.achar("notaSemData")
    assert nota.property("visible") is False
    assert app.achar("periodo-mes").property("checked") is True

    _clique(app.achar("periodo-tudo"))
    assert app.tempoDeJogo.periodo == "tudo"
    assert nota.property("visible") is True
    assert nota.property("text").startswith("* Inclui")
    primeiro = _expr(app.achar("repetidorDosCartoes"), "itemAt(0)")
    assert primeiro.property("asterisco") is True
    assert app.achar("periodoAnterior").property("visible") is False
    app.fechar()


def test_setas_do_periodo(app_qt):
    app = _app()
    _abrir_pagina(app)
    assert app.achar("rotuloDoPeriodo").property("text") == "dezembro de 2026"
    assert app.achar("proximoPeriodo").property("enabled") is False
    _clique(app.achar("periodoAnterior"))
    assert app.achar("rotuloDoPeriodo").property("text") == "novembro de 2026"
    assert app.achar("proximoPeriodo").property("enabled") is True
    app.fechar()


def test_clique_em_jogo_pc_abre_historico(app_qt):
    app = _app()
    _abrir_pagina(app)
    _clicar(app, _alvo(app, "Hades"))
    assert _esperar(lambda: app.historico.aberto)
    assert app.historico.nome == "Hades"
    assert app.tempoDeJogo.caminho == ["Resumo"]
    app.fechar()


def test_clique_em_titulo_ps_abre_detalhe(app_qt):
    app = _app()
    _abrir_pagina(app)
    _clicar(app, _alvo(app, "Elden Ring"))
    _assentar()
    detalhe = app.achar("detalheDoTituloPlaystation")
    assert detalhe.property("visible") is True
    assert app.tempoDeJogo.caminho == ["Resumo", "Elden Ring"]
    assert _contagem(app) == 0
    assert app.achar("vezesAberto").property("subtitulo") == "6"
    assert app.achar("botaoSepararVersoes").property("visible") is False
    assert app.historico.aberto is False

    # O caminho volta ao nível de cima.
    _clique(app.achar("caminho-0"))
    assert app.tempoDeJogo.caminho == ["Resumo"]
    app.fechar()


def test_mesclar_versoes_pelo_dialogo(app_qt):
    app = _app()
    _abrir_pagina(app)
    _clicar(app, _alvo(app, "Elden Ring"))
    _assentar()
    _clique(app.achar("botaoMesclarVersoes"))
    dialogo = app.achar("dialogoMesclarVersoes")
    assert _esperar(lambda: dialogo.property("visible") is True)
    assert app.janela.property("modalAberto") is True

    campo = app.achar("mesclarCampo")
    campo.forceActiveFocus()
    for letra in "cel":
        QTest.keyClick(app.janela, letra)
    _assentar()
    assert [c["nome"] for c in dialogo.property("candidatos")] == ["Celeste"]
    _clique(app.achar("mesclarLinha0Botao"))

    assert _esperar(lambda: dialogo.property("visible") is False)
    assert [p["rotulo"] for p in app.tempoDeJogo.detalhe["plataformas"]] == ["PC", "PS5"]
    assert app.achar("botaoSepararVersoes").property("visible") is True
    _clique(app.achar("botaoSepararVersoes"))
    assert app.tempoDeJogo.detalhe["podeSeparar"] is False
    app.fechar()


def test_conta_nao_conectada_leva_as_contas(app_qt):
    app = _app()
    _abrir_pagina(app)
    aviso = app.achar("avisoDaContaPlaystation")
    assert aviso.property("visible") is True
    _clique(app.achar("botaoConectarPlaystation"))
    assert _esperar(lambda: app.preferencias.aberto)
    assert app.preferencias._pagina == "contas"  # noqa: SLF001
    app.preferencias.fechar()
    app.fechar()


def test_estado_vazio(app_qt):
    app = _App(_jogos((1, "Hades", {})))
    _abrir_pagina(app)
    assert app.achar("tempoDeJogoVazio").property("visible") is True
    assert _contagem(app) == 0
    app.fechar()


def test_sem_animacao_quando_desligada(app_qt):
    app = _app()
    pagina = _abrir_pagina(app)
    assert _expr(pagina, "Tema.animacoes") is False
    _clique(app.achar("secao-jogos"))
    # Sem esperar: com as animações desligadas tudo já está no lugar.
    assert pagina.property("progresso") == 1
    assert pagina.property("animando") is False
    linha = _linha(app, "Hades")
    barra, trilho = _expr(linha, "barra"), _expr(linha, "trilho")
    assert barra.property("width") == pytest.approx(trilho.property("width") * linha.property("fracao"))
    app.fechar()


def test_foco_do_teclado_sobrevive_aos_avisos_da_sincronizacao(app_qt):
    app = _app()
    _abrir_pagina(app)
    _alvo(app, "Hades").forceActiveFocus(Qt.FocusReason.TabFocusReason)
    _assentar()
    # O fim da sincronização avisa duas vezes (tempos gravados, metadados completos).
    app.tempoDeJogo._sincronizou()  # noqa: SLF001
    app.tempoDeJogo._sincronizou()  # noqa: SLF001
    _assentar()
    assert _alvo(app, "Hades").property("activeFocus") is True

    QTest.keyClick(app.janela, Qt.Key.Key_Down)
    _assentar()
    assert _alvo(app, "Celeste").property("activeFocus") is True
    QTest.keyClick(app.janela, Qt.Key.Key_Escape)
    assert _esperar(lambda: app.janela.property("paginaAtual") == "todos")
    app.fechar()


def test_foco_volta_a_mesma_linha_quando_as_linhas_mudam(app_qt):
    app = _app()
    _abrir_pagina(app)
    _alvo(app, "Celeste").forceActiveFocus(Qt.FocusReason.TabFocusReason)
    _assentar()
    app.tempoDeJogo.escolherPeriodo("tudo")  # outras linhas, com o mesmo jogo
    _assentar()
    assert _alvo(app, "Celeste").property("activeFocus") is True
    app.fechar()


def test_ranking_so_cria_as_linhas_a_vista(app_qt):
    jogos = _jogos(*((n, f"Jogo {n:03}", {"playtime": 3600 * n}) for n in range(1, 501)))
    app = _App(jogos)
    _abrir_pagina(app)
    app.tempoDeJogo.escolherPeriodo("tudo")
    _assentar()
    assert _contagem(app) == 500
    assert len(_linhas(app)) < 60
    app.fechar()


def test_jogo_mesclado_tem_barra_empilhada(app_qt):
    # O Elden Ring do PC se junta ao do PS5 pelo nome.
    session_log.record("imported_3", 3600, end=_ts(2026, 12, 6, 20))
    app = _app((3, "Elden Ring", {"playtime": 3600}))
    _abrir_pagina(app)
    linha = _linha(app, "Elden Ring")
    assert linha.property("plataforma") == "PC · PS5"
    pc, ps = _expr(linha, "barraDoPc"), _expr(linha, "barraDaPs")
    assert pc.property("width") > 0
    assert ps.property("width") > 0
    assert pc.property("width") + ps.property("width") == pytest.approx(_expr(linha, "barra").property("width"))
    app.fechar()


def test_alt_esquerda_dentro_da_pagina_nao_marca_a_biblioteca(app_qt):
    app = _app()
    _abrir_pagina(app)
    _clique(app.achar("secao-plataformas"))
    _clicar(app, _alvo(app, "PC"))
    _assentar()
    grade = app.achar("grade")
    grade.setProperty("porTeclado", False)
    QTest.keyClick(app.janela, Qt.Key.Key_Left, Qt.KeyboardModifier.AltModifier)
    _assentar()
    assert app.tempoDeJogo.caminho == ["Plataformas"]
    assert grade.property("porTeclado") is False
    QTest.keyClick(app.janela, Qt.Key.Key_Left, Qt.KeyboardModifier.AltModifier)
    assert _esperar(lambda: app.janela.property("paginaAtual") == "todos")
    assert grade.property("porTeclado") is True
    app.fechar()


def test_caminho_longo_encolhe_com_reticencias(app_qt):
    session_log.record("imported_1", 3600, end=_ts(2026, 12, 8, 21))
    longo = "Ação e aventura em mundo aberto com elementos de sobrevivência " * 4
    app = _App(_jogos((1, "Hades", {"playtime": 3600, "genre": longo})))
    _abrir_pagina(app)
    app.janela.resize(900, 700)
    _clique(app.achar("secao-generos"))
    _clicar(app, _alvo(app, longo))
    _assentar()
    titulo = app.achar("tituloDoCaminho")
    assert titulo.property("truncated") is True
    x, _y, largura, _a = _caixa(app.achar("caminhoDoTempoDeJogo"))
    lista = app.achar("listaDoTempoDeJogo")
    assert x + largura <= _caixa(lista)[0] + _caixa(lista)[2] - _expr(lista, "margem") + 0.5
    # Os passos ficam centrados na mesma linha.
    centro = lambda item: _caixa(item)[1] + _caixa(item)[3] / 2  # noqa: E731
    assert abs(centro(app.achar("caminho-0")) - centro(titulo)) <= 1
    app.fechar()


def _capa_local(tmp_path):
    caminho = tmp_path / "capa.png"
    imagem = QImage(64, 64, QImage.Format.Format_RGB32)
    imagem.fill(0x3366CC)
    imagem.save(str(caminho))
    return QUrl.fromLocalFile(str(caminho)).toString()


def test_linha_do_jogo_mostra_a_capa_e_a_do_grupo_nao(app_qt, monkeypatch, tmp_path):
    capa = _capa_local(tmp_path)
    monkeypatch.setattr(modulo.capas, "url", lambda imagem: capa)
    app = _app()
    _abrir_pagina(app)
    assert _esperar(lambda: _expr(_linha(app, "Elden Ring"), "capa.imagemPronta"))
    # Sem capa, o ladrilho com o controle; a coluna dos nomes não muda.
    assert _expr(_linha(app, "Hades"), "capa.visible") is True
    assert _expr(_linha(app, "Hades"), "capa.imagemPronta") is False

    _clique(app.achar("secao-plataformas"))
    assert _expr(_linha(app, "PS5"), "capa.visible") is False
    app.fechar()


def test_detalhe_mostra_a_capa_da_versao(app_qt, monkeypatch, tmp_path):
    capa = _capa_local(tmp_path)
    monkeypatch.setattr(modulo.capas, "url", lambda imagem: capa)
    app = _app()
    _abrir_pagina(app)
    _clicar(app, _alvo(app, "Elden Ring"))
    _assentar()
    assert _esperar(lambda: app.achar("capaDaVersao").property("imagemPronta"))
    # Da altura da tabela: nada sobra embaixo dela.
    assert app.achar("capaDaVersao").property("height") == app.achar("dadosDaVersao").property("height")
    app.fechar()


def test_detalhe_sem_capa_usa_a_largura_toda(app_qt):
    app = _app()
    _abrir_pagina(app)
    _clicar(app, _alvo(app, "Elden Ring"))
    _assentar()
    assert app.achar("capaDaVersao").property("visible") is False
    assert app.achar("dadosDaVersao").property("width") == app.achar("detalheDoTituloPlaystation").property("width")
    app.fechar()


def test_cor_da_coluna_sobe_pela_barra_de_titulo(app_qt):
    app = _app()
    faixa = app.achar("lateralDaBarra")
    assert faixa.property("visible") is False
    _abrir_pagina(app)
    assert faixa.property("visible") is True
    assert faixa.property("width") == app.achar("visoesDoTempoDeJogo").property("width")
    QMetaObject.invokeMethod(app.janela, "voltar", Qt.ConnectionType.DirectConnection)
    assert faixa.property("visible") is False
    app.fechar()


def _foco(app):
    foco = app.janela.property("activeFocusItem")
    return foco.objectName() if foco is not None else ""


def test_controle_troca_de_visao_e_so_sai_pelas_pontas(app_qt):
    app = _app()
    _abrir_pagina(app)
    ids = [visao["id"] for visao in app.tempoDeJogo.visoes]
    for id_ in ids[1:]:
        app.controle.mover.emit(0, 1)
        _assentar()
        assert (_foco(app), app.tempoDeJogo.visao) == (f"secao-{id_}", id_)
    app.controle.mover.emit(0, 1)  # da última, ao conteúdo
    _assentar()
    assert app.tempoDeJogo.visao == ids[-1]
    assert not _foco(app).startswith("secao-")
    app.controle.mover.emit(-1, 0)
    for id_ in reversed(ids[:-1]):
        app.controle.mover.emit(0, -1)
        _assentar()
        assert (_foco(app), app.tempoDeJogo.visao) == (f"secao-{id_}", id_)
    app.controle.mover.emit(0, -1)  # da primeira, à barra
    _assentar()
    assert _foco(app) == "botaoVoltar"
    assert app.tempoDeJogo.visao == ids[0]
    app.fechar()


def _abrir_o_mesclar(app, busca):
    _clicar(app, _alvo(app, "Elden Ring"))
    _assentar()
    _clique(app.achar("botaoMesclarVersoes"))
    app.achar("dialogoMesclarVersoes").buscaEditada.emit(busca)
    _assentar()


def _app_com_a_store(monkeypatch, *extras):
    """Com as versões ligadas: a mescla mexe no status, na nota e na anotação dos jogos."""
    ps5 = Jogo({
        "game_id": "playstation_PPSA01234_00", "source": "playstation", "name": "Elden Ring", "executable": "",
        "plataforma": "ps5", "notes": "do ps5",
    })  # fmt: skip
    app = _app(*extras)
    app.loja.por_id[ps5.game_id] = ps5
    monkeypatch.setattr(versoes, "_estado", versoes._Estado())  # noqa: SLF001
    versoes.recalcular()
    return app, ps5


def test_mesclar_com_valores_diferentes_pergunta_antes(app_qt, monkeypatch):
    app, ps5 = _app_com_a_store(monkeypatch)
    app.jogos[1].notes = "do pc"
    _abrir_pagina(app)
    _abrir_o_mesclar(app, "cel")
    explicacao = app.achar("mesclarExplicacao").property("text")
    assert "Se uma delas for do PlayStation, as duas passam a ter o mesmo status, a mesma nota e a mesma anotação. Se forem diferentes, valem os do PC ou, sem versão do PC, os do PS5. Entre dois jogos do PC, só o tempo é somado." == explicacao
    _clique(app.achar("mesclarLinha0Botao"))
    confirmacao = app.achar("confirmacaoDaMescla")
    assert _esperar(lambda: confirmacao.property("aberto") is True)
    assert "Celeste (PC)" in confirmacao.property("corpo")
    assert app.janela.property("modalAberto") is True
    assert ps5.notes == "do ps5"

    QTest.keyClick(app.janela, Qt.Key.Key_Escape)  # Cancelar: nada muda
    assert _esperar(lambda: app.janela.property("modalAberto") is False)
    assert (ps5.notes, app.tempoDeJogo.detalhe["podeSeparar"]) == ("do ps5", False)
    assert _foco(app) == "botaoMesclarVersoes"

    _clique(app.achar("botaoMesclarVersoes"))
    app.achar("dialogoMesclarVersoes").buscaEditada.emit("cel")
    _assentar()
    _clique(app.achar("mesclarLinha0Botao"))
    assert _esperar(lambda: confirmacao.property("aberto") is True)
    QMetaObject.invokeMethod(confirmacao, "resolver", Qt.ConnectionType.DirectConnection, Q_ARG("QVariant", True))
    _assentar()
    assert (ps5.notes, app.jogos[1].notes, app.tempoDeJogo.detalhe["podeSeparar"]) == ("do pc", "do pc", True)
    assert _foco(app) == "botaoHistoricoDoTitulo0"

    _clique(app.achar("botaoSepararVersoes"))
    assert (ps5.notes, app.jogos[1].notes) == ("do ps5", "do pc")
    app.fechar()


def test_mesclar_sem_diferenca_nao_pergunta(app_qt, monkeypatch):
    app, _ps5 = _app_com_a_store(monkeypatch)
    _abrir_pagina(app)
    _abrir_o_mesclar(app, "cel")
    _clique(app.achar("mesclarLinha0Botao"))
    assert app.achar("confirmacaoDaMescla").property("aberto") is False
    assert app.jogos[1].notes == "do ps5"
    app.fechar()


def test_historico_do_jogo_mesclado_soma_o_playstation(app_qt):
    dados.mesclar(["pc:imported_1"], f"ps:{_CONTA}:PPSA01234_00")
    app = _app()
    _abrir_pagina(app)
    _clicar(app, _alvo(app, "Hades"))
    _assentar()
    _clique(app.achar("botaoHistoricoDoTitulo0"))
    assert _esperar(lambda: app.historico.aberto)
    assert [s["subtitulo"].split(" · ")[0] for s in app.historico.sessoes] == ["PC", "PS5", "PC"]
    _assentar()
    lixeiras = [i for i in _todos(app.janela, "botaoExcluirSessao") if i.property("visible")]
    assert len(lixeiras) == 2
    app.historico.fechar()
    _assentar()
    app.fechar()


def test_lista_de_mescla_cortada_pede_para_refinar_a_busca(app_qt):
    app = _app(*[(n, f"Jogo {n}", {"playtime": 60}) for n in range(10, 65)])
    _abrir_pagina(app)
    _abrir_o_mesclar(app, "")
    assert app.achar("mesclarHaMais").property("visible") is True
    app.achar("dialogoMesclarVersoes").buscaEditada.emit("jogo 12")
    _assentar()
    assert app.achar("mesclarHaMais").property("visible") is False
    app.fechar()


def test_dados_do_playstation_danificados_aparecem_na_pagina(app_qt):
    app = _app()
    (dados.shared.app_dir / "playstation.json").write_text("{", encoding="utf-8")
    _abrir_pagina(app)
    aviso = app.achar("avisoDosDadosPlaystation")
    assert aviso.property("visible") is True and "danificados" in aviso.property("text")
    app.fechar()


def test_dois_jogos_do_pc_mesclados_tem_um_historico_cada(app_qt):
    dados.mesclar(["pc:imported_1"], "pc:imported_2")
    app = _app()
    _abrir_pagina(app)
    _clicar(app, _alvo(app, "Hades"))
    _assentar()
    assert not app.historico.aberto
    assert app.achar("botaoSepararVersoes").property("visible") is True
    botoes = [app.achar(f"botaoHistoricoDoTitulo{n}") for n in range(2)]
    assert {b.property("text") for b in botoes} == {"Histórico de sessões de Hades", "Histórico de sessões de Celeste"}
    for botao in botoes:
        _clique(botao)
        assert _esperar(lambda: app.historico.aberto)
        assert app.historico.nome in botao.property("text")
        app.historico.fechar()
        _assentar()
    app.fechar()


def test_excluir_uma_sessao_refaz_os_numeros_da_pagina(app_qt):
    app = _app()
    _abrir_pagina(app)
    _alvo(app, "Hades").forceActiveFocus(Qt.FocusReason.TabFocusReason)
    QTest.keyClick(app.janela, Qt.Key.Key_Return)
    assert _esperar(lambda: app.historico.aberto)
    app.historico.excluir(_ts(2026, 12, 8, 21), 7200)
    _assentar()
    assert {linha["nome"]: linha["texto"] for linha in app.tempoDeJogo.linhas}["Hades"] == "1 hora"
    app.historico.fechar()
    # As linhas foram refeitas por baixo do diálogo: o foco volta à do mesmo jogo.
    assert _esperar(lambda: _alvo(app, "Hades").property("activeFocus") is True)
    app.fechar()


def test_convite_da_conta(app_qt):
    app = _App(_jogos((1, "Hades", {"playtime": 3600})))
    _abrir_pagina(app)
    assert app.achar("textoDoAvisoDaConta").property("text") == "Conecte a conta PlayStation para incluir o tempo jogado no PS4 e no PS5."
    app.fechar()
    app = _app()
    _abrir_pagina(app)
    assert app.achar("textoDoAvisoDaConta").property("text") == "Conecte a conta PlayStation para atualizar o tempo jogado no PS4 e no PS5."
    app.fechar()


# --- janela estreita ---------------------------------------------------------------------------------------


@pytest.fixture
def com_a_fonte_do_app(app_qt):  # noqa: ARG001
    """Sem ela, o offscreen mede os textos com outra."""
    ids = [QFontDatabase.addApplicationFont(f"C:/Windows/Fonts/{nome}.ttf") for nome in ("segoeui", "segoeuib", "seguisb")]
    yield
    for id_ in ids:
        QFontDatabase.removeApplicationFont(id_)


def _centro(item):
    x, y, largura, altura = _caixa(item)
    return QPoint(round(x + largura / 2), round(y + altura / 2))


def _na_tela(app, item):
    x, _y, largura, _altura = _caixa(item)
    return x >= 0 and x + largura <= app.janela.width() + 0.5


@pytest.mark.parametrize("largura", [360, 500, 599])
def test_janela_estreita_mostra_so_os_icones_e_nada_sai_da_tela(com_a_fonte_do_app, largura):
    app = _app()
    _abrir_pagina(app)
    app.janela.resize(largura, 700)
    _assentar()
    coluna = app.achar("visoesDoTempoDeJogo")
    assert coluna.property("width") < 80
    assert app.achar("lateralDaBarra").property("width") == coluna.property("width")
    item = app.achar("secao-generos")
    assert _expr(item, "Accessible.name") == "Gêneros"
    assert _achar(item, "rotuloDaSecao").property("visible") is False
    QTest.mouseMove(app.janela, QPoint(largura - 5, 300))  # no mesmo lugar do teste anterior, o Qt não avisaria
    QTest.mouseMove(app.janela, _centro(item))
    assert _esperar(lambda: _achar(item, "dicaDaSecao").property("visible") is True)

    for periodo in ("semana", "mes", "ano", "tudo"):
        assert _na_tela(app, app.achar(f"periodo-{periodo}")), periodo
    app.tempoDeJogo.escolherPeriodo("semana")
    app.tempoDeJogo.deslocar(-1)  # "Semana de 30 de novembro a 6 de dezembro"
    _assentar()
    assert _na_tela(app, app.achar("proximoPeriodo"))
    assert app.achar("rotuloDoPeriodo").property("truncated") is False

    aviso, texto, botao = (_caixa(app.achar(n)) for n in ("avisoDaContaPlaystation", "textoDoAvisoDaConta", "botaoConectarPlaystation"))
    assert texto[1] >= aviso[1] and botao[1] + botao[3] <= aviso[1] + aviso[3]
    assert texto[1] + texto[3] <= botao[1] or texto[0] + texto[2] <= botao[0]
    if largura == 360:
        assert texto[1] + texto[3] <= botao[1]
    app.fechar()


@pytest.mark.parametrize("lingua", ["pt-BR", "en"])
@pytest.mark.parametrize("largura", [360, 500, 600, 700, 1170])
def test_as_horas_dos_habitos_nao_se_sobrepoem(com_a_fonte_do_app, monkeypatch, largura, lingua):
    monkeypatch.setattr(idioma, "_atual", lingua)
    app = _app()
    _abrir_pagina(app)
    app.janela.resize(largura, 700)
    app.tempoDeJogo.escolherVisao("habitos")
    _assentar()
    horas = [app.achar(f"horaDosHabitos{h}") for h in range(24)]
    caixas = [_caixa(hora) for hora in horas if hora.property("visible")]
    assert len(caixas) >= 2
    if largura >= 700:
        assert len(caixas) == 8
    assert all(a[0] + a[2] <= b[0] for a, b in zip(caixas, caixas[1:]))
    assert all(app.achar(f"diaDosHabitos{d}").property("height") >= 13 for d in range(7))
    assert all(_na_tela(app, hora) for hora in horas if hora.property("visible"))
    app.fechar()


def test_janela_de_700_continua_com_os_nomes(com_a_fonte_do_app):
    app = _app()
    _abrir_pagina(app)
    app.janela.resize(700, 700)
    _assentar()
    assert app.achar("visoesDoTempoDeJogo").property("width") == app.achar("lateralDaBarra").property("width") == 200
    assert _achar(app.achar("secao-generos"), "rotuloDaSecao").property("visible") is True
    seletor = [_caixa(app.achar(f"periodo-{p}"))[1] for p in ("semana", "mes", "ano", "tudo")]
    assert len(set(seletor)) == 1
    app.fechar()
