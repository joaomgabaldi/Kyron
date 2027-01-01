# test_jogos_removidos.py
#
# SPDX-License-Identifier: GPL-3.0-or-later

""""Jogos removidos": o que entra na lista, o "Restaurar jogo", o "Excluir" e a tela."""

from types import SimpleNamespace

import pytest
from PySide6.QtCore import QMetaObject, Qt
from PySide6.QtTest import QTest

from kyron import shared
from kyron.jogo import Jogo
from kyron.modelos.jogos_removidos import JogosRemovidos, removidos
from kyron.modelos.restauracao import ContinuacaoDaRestauracao
from kyron.playstation import versoes
from kyron.utils import session_log
from tests.apoio_acervo import Preso, acervo  # noqa: F401  (fixture)
from tests.apoio_janela_atualizacao import achar, avaliar, esperar
from tests.apoio_qml_biblioteca import _App


def _jogo(store, game_id, **campos):
    fonte = game_id.split("_")[0]
    jogo = Jogo({"source": fonte, "game_id": game_id, "name": game_id, "executable": "x", **campos})
    store.add_game(jogo, {"skip_save": True}, run_pipeline=False)
    return jogo


@pytest.fixture
def modelo(acervo):  # noqa: F811
    novo = JogosRemovidos(acervo.app, ContinuacaoDaRestauracao(acervo.app))
    novo.textos = []
    acervo.app.avisos.adicionar = lambda texto, *_a, **_k: novo.textos.append(texto)
    novo.abrir()
    return novo


def _ids(modelo):
    return [jogo["id"] for jogo in modelo.jogos]


# -- O que entra ------------------------------------------------------------------------------------------------------


def test_so_entra_o_que_saiu_da_biblioteca_e_de_jogos_zerados(store):
    fora = {"removed": True}
    _jogo(store, "shortcuts_vivo")
    _jogo(store, "shortcuts_antigo", **fora)  # de antes das marcas
    _jogo(store, "shortcuts_ausente", **fora, ausente=True, removido_em=5)
    _jogo(store, "shortcuts_bloqueado", **fora, blacklisted=True)
    _jogo(store, "imported_1", **fora, status="beaten", executable="")  # em Jogos Zerados
    _jogo(store, "imported_2", **fora, status="beaten", executable="", zerado_removido=True)
    _jogo(store, "playstation_A", **fora, executable="", plataforma="ps5", steam_checked=3)
    assert {jogo.game_id for jogo in removidos()} == {
        "shortcuts_antigo", "shortcuts_ausente", "imported_2", "playstation_A",
    }  # fmt: skip


def test_zerado_do_playstation_retirado_de_um_cartao_entra_e_volta(modelo, acervo):  # noqa: F811
    _jogo(acervo.store, "imported_1", name="Hades", status="beaten")
    ps = _jogo(acervo.store, "playstation_CUSA1", name="Hades", status="beaten", executable="", plataforma="ps4")
    versoes.recalcular()
    ps.remove_game()
    versoes.recalcular()
    assert versoes.encoberto(ps)  # fora da biblioteca e de Jogos Zerados
    modelo.abrir()
    assert _ids(modelo) == ["playstation_CUSA1"]
    modelo.restaurar("playstation_CUSA1")
    assert not ps.removed and _ids(modelo) == []


def test_registro_vazio_de_um_excluido_do_playstation_nao_entra(store):
    vazio = {"removed": True, "executable": "", "plataforma": "ps5"}
    _jogo(store, "playstation_ANTIGO", **vazio)  # o que o "Excluir" de antes deixava
    _jogo(store, "playstation_SEMDADOS", **vazio, removido_em=5)  # removido agora, sem dado nenhum
    excluido = _jogo(store, "playstation_NOVO", **vazio, removido_em=5, notes="fim")
    assert store.excluir(excluido) is True
    assert store.get("playstation_NOVO") is excluido, "a sincronização não pode recriá-lo"
    assert [jogo.game_id for jogo in removidos()] == ["playstation_SEMDADOS"]


def test_linha_mostra_tempo_plataforma_e_data(modelo, acervo):  # noqa: F811
    _jogo(acervo.store, "shortcuts_a", name="Ábaco", removed=True, playtime=7200, removido_em=1_790_000_000)
    _jogo(acervo.store, "shortcuts_z", name="Zelda", removed=True)
    _jogo(acervo.store, "playstation_P", name="Ponte", removed=True, executable="", plataforma="ps4", removido_em=1_790_000_000)
    modelo.abrir()
    assert [jogo["nome"] for jogo in modelo.jogos] == ["Ábaco", "Ponte", "Zelda"]
    assert modelo.jogos[0]["detalhe"] == "2 horas · Removido em 21/09/2026"
    assert modelo.jogos[1]["detalhe"].startswith("PS4 · ")
    assert "Removido em" not in modelo.jogos[2]["detalhe"]


# -- Restaurar -----------------------------------------------------------------------------------------------------------


def test_restaurar_com_o_atalho_na_pasta_volta_na_hora(modelo, acervo):  # noqa: F811
    acervo.atalho("Jogo A", 10)
    acervo.importar()
    jogo = acervo.jogo("Jogo A")
    jogo.remove_game()
    modelo.abrir()
    modelo.restaurar(jogo.game_id)
    assert not jogo.removed and modelo.jogos == [] and modelo.textos[-1] == "Jogo A restaurado"
    acervo.importar()
    assert not jogo.removed
    assert acervo.no_disco(jogo.game_id)["removed"] is False


def test_zerado_removido_volta_para_jogos_zerados(modelo, acervo):  # noqa: F811
    zerado = _jogo(acervo.store, "imported_1", name="Ico", removed=True, status="beaten", executable="", notes="fim")
    zerado.remove_game()
    acervo.reabrir()
    zerado = acervo.jogo("Ico")
    assert not zerado.zerado
    modelo.abrir()
    modelo.restaurar("imported_1")
    assert zerado.zerado and zerado.notes == "fim"
    assert modelo.textos[-1] == "Ico devolvido a Jogos Zerados"


def test_do_playstation_e_o_adicionado_a_mao_voltam_sem_atalho(modelo, acervo):  # noqa: F811
    for id_ in ("playstation_P", "imported_1"):
        jogo = _jogo(acervo.store, id_, removed=True, removido_em=5)
        modelo.restaurar(id_)
        assert not jogo.removed


def test_restaurar_sem_atalho_pede_um_e_a_importacao_o_adota(modelo, acervo):  # noqa: F811
    atalho = acervo.atalho("Jogo A", 10)
    acervo.importar()
    jogo = acervo.jogo("Jogo A")
    jogo.playtime = 600
    jogo.remove_game()
    session_log.record(jogo.game_id, 600, end=1_700_000_000)
    antigo = jogo.game_id
    atalho.unlink()
    outro = acervo.atalho("Outro", 20, 500)  # mais velho que o removido: a importação o traz como jogo novo
    acervo.importar()
    novo = acervo.jogo("Outro")
    modelo.abrir()
    continuacao = modelo._restauracao  # noqa: SLF001
    modelo.restaurar(antigo)
    assert continuacao.escolhaAberta and jogo.removed
    continuacao.usarAtalho(str(outro))
    acervo.esperar(lambda: not acervo.app.importando)
    acervo.gravar_tudo()
    assert not jogo.removed and jogo.shortcut_path == str(outro)
    assert acervo.store.get(jogo.game_id) is jogo and jogo.game_id == novo.game_id != antigo
    assert [s["seconds"] for s in session_log.load(jogo.game_id)] == [600]
    assert len(acervo.store) == 1 and modelo.jogos == []
    assert modelo.textos[-1] == "Jogo A restaurado"
    acervo.importar()
    assert not jogo.removed


def test_restaurar_com_atalho_de_um_jogo_jogado_abre_o_conflito(modelo, acervo):  # noqa: F811
    acervo.atalho("Jogo A", 10)
    acervo.importar()
    novo = acervo.jogo("Jogo A")
    novo.playtime, novo.notes = 120, "aqui"
    antigo = _jogo(acervo.store, "shortcuts_antigo", name="Jogo A velho", removed=True, removido_em=5, playtime=600)
    modelo.abrir()
    continuacao = modelo._restauracao  # noqa: SLF001
    modelo.restaurar("shortcuts_antigo")
    continuacao.usarAtalho(str(acervo.pasta / "Jogo A.url"))
    assert continuacao.conflitoAberto
    assert continuacao.conflito["rotulo"] == "Jogo removido"
    assert continuacao.conflito["rotuloDeManter"] == "Manter jogo removido"
    continuacao.decidir("mesclar")
    acervo.esperar(lambda: not acervo.app.importando)
    assert (antigo.removed, antigo.playtime, antigo.notes) == (False, 720, "aqui")
    assert list(acervo.store) == [antigo]


def test_desistir_do_atalho_deixa_o_jogo_na_lista(modelo, acervo):  # noqa: F811
    acervo.atalho("Outro", 20)
    jogo = _jogo(acervo.store, "shortcuts_a", removed=True, removido_em=5)
    modelo.abrir()
    modelo.restaurar("shortcuts_a")
    modelo._restauracao.fecharEscolha()  # noqa: SLF001
    assert jogo.em_removidos and _ids(modelo) == ["shortcuts_a"]


# -- Excluir -------------------------------------------------------------------------------------------------------------


def test_excluir_pergunta_e_so_apaga_com_o_sim(modelo, acervo):  # noqa: F811
    jogo = _jogo(acervo.store, "shortcuts_a", name="Jogo A", removed=True, removido_em=5)
    acervo.store.gravar(jogo)
    modelo.abrir()
    for resposta in (False, True):
        modelo.excluir("shortcuts_a")
        assert acervo.perguntas[-1] == (
            "Excluir Jogo A?", "Tem certeza que deseja excluir este jogo? Esta ação é irreversível.", "Excluir", "Cancelar", True,
        )  # fmt: skip
        acervo.app.confirmacaoRespondida(resposta)
        assert acervo.registro("shortcuts_a").exists() is not resposta
    assert modelo.jogos == [] and modelo.textos == ["Jogo A excluído"]


def test_excluir_que_falha_avisa_e_mantem(modelo, acervo):  # noqa: F811
    jogo = _jogo(acervo.store, "shortcuts_a", name="Jogo A", removed=True, removido_em=5)
    acervo.store.gravar(jogo)
    modelo.abrir()
    modelo.excluir("shortcuts_a")
    with Preso(acervo.registro("shortcuts_a")):
        acervo.app.confirmacaoRespondida(True)
    assert modelo.textos == ["Não foi possível excluir Jogo A. Tente novamente."]
    assert _ids(modelo) == ["shortcuts_a"]


def test_so_mexe_no_que_esta_na_lista(modelo, acervo):  # noqa: F811
    """A fronteira do QML: um id qualquer, ou o de um jogo que já voltou com a pergunta na tela, não exclui nada."""
    vivo = _jogo(acervo.store, "shortcuts_vivo")
    modelo.excluir("shortcuts_vivo")
    modelo.excluir("nao-existe")
    assert acervo.perguntas == []
    jogo = _jogo(acervo.store, "shortcuts_a", removed=True, removido_em=5)
    modelo.excluir("shortcuts_a")
    jogo.restaurar()
    acervo.app.confirmacaoRespondida(True)
    assert acervo.store.get("shortcuts_a") is jogo and acervo.store.get("shortcuts_vivo") is vivo


# -- A tela --------------------------------------------------------------------------------------------------------------


@pytest.fixture
def tela(store, app_qt):  # noqa: ARG001
    abertas = []

    def criar():
        abertas.append(_App([]))
        shared.store = store
        return abertas[-1]

    yield criar
    for app in abertas:
        app.fechar()


def _foco(app, objeto):
    return lambda: objeto.property("activeFocus") is True


def test_tela_abre_pelas_preferencias_e_mostra_as_linhas(tela, store):
    _jogo(store, "shortcuts_a", name="Tom & <b>Jerry</b>", removed=True, playtime=7200)
    app = tela()
    app.preferencias.abrir("importacao")
    linha = app.achar("linhaDosRemovidosBotao")
    assert esperar(lambda: linha.property("visible") is True)
    linha.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    QTest.keyClick(app.janela, Qt.Key.Key_Return)
    dialogo = app.achar("dialogoDosRemovidos")
    assert esperar(lambda: dialogo.property("visible") is True)
    assert dialogo.property("titulo") == "Jogos removidos"
    assert achar(dialogo, "nomeDoRemovido").property("text") == "Tom & <b>Jerry</b>"
    assert avaliar(achar(dialogo, "nomeDoRemovido"), "textFormat === Text.PlainText")
    assert achar(dialogo, "detalheDoRemovido").property("text") == "2 horas"
    assert achar(dialogo, "removidosVazio").property("visible") is False
    # Teclado e controle: o foco anda pelos botões, sem sair do diálogo.
    assert esperar(_foco(app, achar(dialogo, "fecharDoCabecalho")))
    for nome, passo in (("botaoExcluirRemovido", (0, 1)), ("botaoRestaurarJogo", (-1, 0))):
        app.controle.mover.emit(*passo)
        assert esperar(_foco(app, achar(dialogo, nome))), nome
    QTest.keyClick(app.janela, Qt.Key.Key_Escape)
    assert esperar(lambda: dialogo.property("visible") is False)
    assert app.preferencias.aberto
    assert esperar(_foco(app, linha))


def test_tela_vazia(tela):
    app = tela()
    app.jogos_removidos.abrir()
    vazio = app.achar("removidosVazio")
    assert esperar(lambda: vazio.property("visible") is True)
    assert vazio.property("titulo") == "Nenhum jogo removido."


def test_restaurar_pela_tela_esvazia_a_lista_e_o_foco_fica_no_dialogo(tela, store):
    jogo = _jogo(store, "imported_1", removed=True, removido_em=5)
    app = tela()
    app.jogos_removidos.abrir()
    dialogo = app.achar("dialogoDosRemovidos")
    assert esperar(lambda: dialogo.property("visible") is True)
    botao = achar(dialogo, "botaoRestaurarJogo")
    botao.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    QMetaObject.invokeMethod(botao, "click", Qt.ConnectionType.DirectConnection)
    assert not jogo.removed
    assert esperar(lambda: achar(dialogo, "removidosVazio").property("visible") is True)
    assert esperar(_foco(app, achar(dialogo, "fecharDoCabecalho")))


def test_excluir_pela_tela_comeca_em_cancelar(tela, store):
    _jogo(store, "shortcuts_a", removed=True, removido_em=5)
    app = tela()
    app.jogos_removidos.abrir()
    dialogo = app.achar("dialogoDosRemovidos")
    assert esperar(lambda: dialogo.property("visible") is True)
    botao = achar(dialogo, "botaoExcluirRemovido")
    botao.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    QMetaObject.invokeMethod(botao, "click", Qt.ConnectionType.DirectConnection)
    pergunta = app.achar("confirmacaoDoApp")
    assert esperar(_foco(app, achar(pergunta, "botaoCancelarDoDialogo")))
    QTest.keyClick(app.janela, Qt.Key.Key_Return)
    assert esperar(lambda: pergunta.property("visible") is False)
    assert store.get("shortcuts_a") is not None
    assert esperar(_foco(app, botao))


def test_pergunta_do_sumico_em_massa_comeca_em_manter(tela):
    app = tela()
    respostas = []
    from kyron.importer.importer import Importer  # noqa: PLC0415

    falso = SimpleNamespace(aplicativo=app.aplicativo, _marcar_ausentes=lambda _jogos: respostas.append("removeu"))
    Importer._perguntar_dos_ausentes(falso, [object()] * 7)  # noqa: SLF001
    dialogo = app.achar("confirmacaoDoApp")
    assert esperar(lambda: dialogo.property("visible") is True)
    manter = achar(dialogo, "botaoCancelarDoDialogo")
    assert manter.property("text") == "Manter na biblioteca"
    assert esperar(_foco(app, manter))
    QTest.keyClick(app.janela, Qt.Key.Key_Escape)
    assert esperar(lambda: dialogo.property("visible") is False)
    assert respostas == []
