# test_playstation_versoes.py
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""Um cartão por jogo que existe no PC e no PlayStation, e o status, a nota e a anotação em comum."""

import itertools
import json
import random
import threading

import pytest

from kyron import shared
from kyron.carga import carregar_jogos_do_disco
from kyron.jogo import Jogo
from kyron.modelos.biblioteca import ModeloDaBiblioteca
from kyron.modelos.big_picture import BigPicture
from kyron.modelos.detalhes import DetalhesDoJogo
from kyron.modelos.tempo_de_jogo import TempoDeJogo
from kyron.modelos.zerados_manuais import candidatos, descricao
from kyron.playstation import biblioteca, dados, versoes
from kyron.store.managers import async_manager
from kyron.store.managers.exibicao_manager import ExibicaoManager
from kyron.store.managers.file_manager import FileManager
from kyron.store.store import Store
from kyron.utils import restauracao, zerado_manual
from kyron.utils.ligacao_zerado import ligar_zerado
from tests.apoio_edicao import girar
from tests.apoio_playstation import _CONTA, _ID4, _ID5, _PS4, _PS5, Papel, _App, _titulo, app_do_playstation

_NO_DISCO = versoes._no_disco  # noqa: SLF001  (o `conftest.py` o troca por um sem thread)


def _mudar(jogo, **campos):
    """Como a página e a edição: muda, grava e avisa."""
    for campo, valor in campos.items():
        setattr(jogo, campo, valor)
    jogo.save()
    jogo.update()


def _comum(jogo):
    return jogo.status, jogo.rating, jogo.notes


@pytest.fixture
def app(app_qt, monkeypatch):  # noqa: ARG001
    with app_do_playstation(monkeypatch) as novo:
        yield novo


@pytest.fixture
def gravacoes(monkeypatch):
    """Os ids que o `FileManager` gravou."""
    feitas = []
    original = FileManager.main

    def gravar(manager, jogo, extras):
        if not extras.get("skip_save"):
            feitas.append(jogo.game_id)
        original(manager, jogo, extras)

    monkeypatch.setattr(FileManager, "main", gravar)
    return feitas


# --- o cartão --------------------------------------------------------------------------------------


@pytest.mark.parametrize("pc_primeiro", [True, False])
def test_mesmo_nome_vira_um_cartao(app, pc_primeiro):
    if pc_primeiro:
        app.pc()
    app.sincronizar(_titulo())
    if not pc_primeiro:
        assert app.cartoes() == [(_ID5, ("ps5",))]
        app.pc()
    assert app.cartoes() == [("shortcuts_1", ("pc", "ps5"))]
    assert app.modelo.rowCount() == 1
    assert versoes.representante(_ID5) == versoes.representante("shortcuts_1") == "shortcuts_1"
    assert [(v.plataforma, v.game_id, v.title_id) for v in versoes.do_jogo(_ID5)] == [
        ("pc", "shortcuts_1", ""), ("ps5", _ID5, _PS5),
    ]  # fmt: skip


def test_ps4_e_ps5_um_cartao_do_ps5(app):
    app.sincronizar(_titulo(_PS4, "ELDEN RING PS4", "ps4"), _titulo())
    assert app.cartoes() == [(_ID5, ("ps5", "ps4"))]


def test_nas_tres_plataformas(app):
    app.sincronizar(_titulo(_PS4, "Cyberpunk 2077", "ps4", 100, 10), _titulo(_PS5, "Cyberpunk 2077", "ps5", 20, 30))
    pc = app.pc(nome="Cyberpunk 2077", playtime=3, last_played=20)
    assert app.cartoes() == [(pc.game_id, ("pc", "ps5", "ps4"))]
    linha = app.modelo.linha(0)
    assert (linha.tempo_de_jogo, linha.jogado_em) == (123, 30)


def test_jogo_so_do_pc_nao_tem_versoes(app):
    app.pc()
    app.sincronizar(_titulo(nome="Outro"))
    assert versoes.do_jogo("shortcuts_1") == ()
    assert versoes.representante("shortcuts_1") == "shortcuts_1"
    assert ("shortcuts_1", ("pc",)) in app.cartoes()


def test_dois_jogos_do_pc_de_mesmo_nome_continuam_na_grade(app):
    """Cada um abre um executável: só a versão do PlayStation se esconde."""
    app.pc(1, status="playing")
    app.pc(2, nome="Elden Ring Deluxe Edition", status="dropped")
    app.sincronizar(_titulo())
    assert sorted(app.cartoes()) == [("shortcuts_1", ("pc", "ps5")), ("shortcuts_2", ("pc",))]
    assert app.store.get("shortcuts_2").status == "dropped"


def test_renomear_o_do_pc_junta(app):
    pc = app.pc(nome="Outro")
    app.sincronizar(_titulo())
    assert len(app.cartoes()) == 2
    _mudar(pc, name="Elden Ring")
    girar(0.03)
    assert app.cartoes() == [("shortcuts_1", ("pc", "ps5"))]


def test_pendente_da_restauracao_nao_esconde_o_do_ps(app):
    restauracao.gravar({"shortcuts_1"}, 5)
    app.pc()
    app.sincronizar(_titulo())
    assert app.cartoes() == [(_ID5, ("ps5",))]
    restauracao.gravar(set(), 5)
    app.store.get("shortcuts_1").update()
    girar(0.03)
    assert app.cartoes() == [("shortcuts_1", ("pc", "ps5"))]


def test_mescla_e_separacao_do_tempo_de_jogo_valem(app):
    app.pc(nome="Directive 8020", playtime=60)
    app.sincronizar(_titulo(nome="The Dark Pictures: D8020"))
    assert len(app.cartoes()) == 2
    pagina = TempoDeJogo(app.store)
    pagina.mesclar(f"ps:{_CONTA}:{_PS5}", "pc:shortcuts_1")
    girar(0.03)
    assert app.cartoes() == [("shortcuts_1", ("pc", "ps5"))]
    pagina.separar(f"ps:{_CONTA}:{_PS5}")
    girar(0.03)
    assert sorted(app.cartoes()) == [(_ID5, ("ps5",)), ("shortcuts_1", ("pc",))]


# --- tempo, data e filtro ----------------------------------------------------------------------------


def test_tempo_somado_e_data_mais_nova(app):
    app.pc(playtime=100, last_played=50)
    app.sincronizar(_titulo(segundos=3600, ultima=90))
    linha = app.modelo.linha(0)
    assert (linha.tempo_de_jogo, linha.jogado_em) == (3700, 90)
    app.sincronizar(_titulo(segundos=4000, ultima=95))
    linha = app.modelo.linha(0)
    assert (linha.tempo_de_jogo, linha.jogado_em) == (4100, 95)


def test_o_mesmo_titulo_em_duas_contas_soma(app):
    app.sincronizar(_titulo(segundos=10, ultima=5))
    app.sincronizar(_titulo(segundos=7, ultima=9), conta="222")
    assert versoes.do_jogo(_ID5) == (versoes.Versao("ps5", _ID5, _PS5, 17, 9),)
    # Separado numa conta e mesclado na outra: o jogo é um só na biblioteca, e fica com o do PC.
    app.pc()
    dados.separar([f"ps:222:{_PS5}"])
    versoes.recalcular()
    assert app.cartoes() == [("shortcuts_1", ("pc", "ps5"))]


def test_vista_ps_ordena_pelo_tempo_do_ps(app):
    app.pc(1, "Elden Ring", playtime=9000, last_played=900)
    app.pc(2, "Battlefield 6", playtime=10, last_played=10)
    app.sincronizar(_titulo(segundos=100, ultima=100), _titulo("PPSA09999_00", "Battlefield 6", "ps5", 500, 500))
    for modo in ("playtime", "last_played"):
        app.filtros.modo = modo
        assert [c[0] for c in app.cartoes()] == ["shortcuts_1", "shortcuts_2"]
        app.filtros.marcarPlataforma("pc", False)
        assert app.cartoes() == [("playstation_PPSA09999_00", ("ps5",)), (_ID5, ("ps5",))]
        app.filtros.limpar()
        assert [c[0] for c in app.cartoes()] == ["shortcuts_1", "shortcuts_2"]


def test_o_cartao_e_o_da_plataforma_filtrada(app):
    app.pc(playtime=100, last_played=900)
    app.sincronizar(_titulo(segundos=50, ultima=100), _titulo(_PS4, "Elden Ring", "ps4", 5, 200))
    indice = app.todos.index(0, 0)
    app.filtros.marcarPlataforma("pc", False)
    assert app.cartoes() == [(_ID5, ("ps5", "ps4"))]
    assert app.todos.data(indice, Papel.PodeAbrir) is False
    assert app.todos.indiceDe(_ID5) == 0
    app.filtros.limpar()
    app.filtros.marcarPlataforma("ps", False)
    assert app.cartoes() == [("shortcuts_1", ("pc",))]
    assert app.todos.data(indice, Papel.PodeAbrir) is True


def test_remover_o_cartao_do_ps_filtrado_tira_so_o_do_ps(app):
    pc = app.pc()
    app.sincronizar(_titulo())
    app.filtros.marcarPlataforma("pc", False)
    app.todos.remover(app.cartoes()[0][0])
    girar(0.03)
    assert (pc.removed, app.ps().removed) == (False, True)
    app.filtros.limpar()
    assert app.cartoes() == [("shortcuts_1", ("pc",))]


def test_o_big_picture_mostra_o_do_pc(app):
    app.pc(1, last_played=10)
    app.pc(2, "Outro", last_played=20)
    app.sincronizar(_titulo(ultima=99))
    big_picture = BigPicture(app.modelo)
    big_picture._refazer()  # noqa: SLF001
    assert [jogo["jogoId"] for jogo in big_picture.jogos] == ["shortcuts_2", "shortcuts_1"]


def test_o_filtro_do_playstation_sai_com_o_ultimo_jogo_dele(app):
    """Sem nenhum, a entrada some do menu, e a grade ficaria vazia sem ter como desfazer."""
    app.pc(1, "Hades")
    app.sincronizar(_titulo("PPSA09999_00", "Astro Bot"), _titulo(nome="Hades"))
    app.filtros.marcarPlataforma("pc", False)
    app.ps("playstation_PPSA09999_00").remove_game()
    girar(0.05)
    assert (app.cartoes(), app.filtros.vista) == ([(_ID5, ("ps5",))], "ps")
    app.ps().remove_game()
    girar(0.05)
    assert (app.cartoes(), app.filtros.vista) == ([("shortcuts_1", ("pc",))], "")


def test_excluido_da_store_devolve_o_cartao_ao_do_ps(app):
    pc = app.pc()
    app.sincronizar(_titulo())
    app.store.excluir(pc)
    girar(0.05)
    assert app.cartoes() == [(_ID5, ("ps5",))]


# --- status, nota e anotação -------------------------------------------------------------------------


def test_primeira_juncao(app):
    app.sincronizar(_titulo())
    _mudar(app.ps(), rating=2, status="beaten")
    pc = app.pc(rating=4)
    assert _comum(pc) == _comum(app.ps()) == ("beaten", 4, "")


@pytest.mark.parametrize("muda_no_pc", [True, False])
def test_mudar_status_espelha(app, muda_no_pc):
    pc = app.pc()
    app.sincronizar(_titulo(), _titulo(_PS4, "Elden Ring", "ps4"))
    _mudar(pc if muda_no_pc else app.ps(), status="playing", notes="no castelo", rating=5)
    for jogo in (pc, app.ps(), app.ps(_ID4)):
        assert _comum(jogo) == ("playing", 5, "no castelo")
    _mudar(app.ps(_ID4), rating=0, notes="")
    assert _comum(pc) == _comum(app.ps()) == ("playing", 0, "")


def test_espelhar_nao_entra_em_laco(app, gravacoes):
    pc = app.pc()
    app.sincronizar(_titulo())
    girar(0.1)
    gravacoes.clear()
    _mudar(pc, status="playing")
    girar(0.1)
    assert sorted(gravacoes) == [_ID5, "shortcuts_1"]
    gravacoes.clear()
    _mudar(pc, playtime=5)
    girar(0.1)
    assert gravacoes == ["shortcuts_1"]


def test_aviso_de_uma_versao_nao_desfaz_o_que_a_outra_ainda_nao_gravou(app):
    pc = app.pc()
    app.sincronizar(_titulo())
    pc.status = "playing"
    app.ps().update()
    assert pc.status == "playing"
    pc.save()
    assert app.ps().status == "playing"


def test_remover_o_do_pc_mostra_o_do_ps5_com_os_dados(app):
    pc = app.pc()
    app.sincronizar(_titulo())
    _mudar(pc, status="playing", rating=3, notes="aqui")
    pc.remove_game()
    girar(0.03)
    assert app.cartoes() == [(_ID5, ("ps5",))]
    assert _comum(app.ps()) == ("playing", 3, "aqui")


def test_instalar_no_pc_assume_o_cartao(app):
    app.sincronizar(_titulo())
    _mudar(app.ps(), status="playing", rating=3, notes="aqui")
    pc = app.pc()
    assert app.cartoes() == [("shortcuts_1", ("pc", "ps5"))]
    assert _comum(pc) == ("playing", 3, "aqui")


def test_reinstalado_recebe_os_dados_de_volta(app):
    """O atalho mais novo devolve o registro que já existia, e o do PlayStation continua igual a ele."""
    pc = app.pc()
    app.sincronizar(_titulo())
    _mudar(pc, status="playing", rating=3, notes="aqui")
    pc.remove_game()
    girar(0.03)
    app.pc(added=9999, shortcut_mtime=99)
    assert app.store.get("shortcuts_1") is pc and not pc.removed
    assert _comum(pc) == _comum(app.ps()) == ("playing", 3, "aqui")


def test_o_que_mudou_no_ps_enquanto_o_pc_estava_fora_vale(app):
    pc = app.pc(rating=4, notes="velha", status="playing")
    app.sincronizar(_titulo())
    pc.remove_game()
    girar(0.03)
    _mudar(app.ps(), rating=5, notes="")
    pc.removed = False  # o "Desfazer"
    _mudar(pc)
    girar(0.03)
    assert _comum(pc) == _comum(app.ps()) == ("playing", 5, "")


def test_tirar_a_marca_do_zerado_do_pc_nao_e_desfeito_pela_versao_do_ps(app, tmp_path):
    atalho = tmp_path / "a.lnk"
    atalho.write_bytes(b"")
    pc = app.pc(status="beaten", rating=4, shortcut_path=str(atalho))
    app.sincronizar(_titulo())
    pc.remove_game()
    girar(0.03)
    pc.definir_status("")
    _mudar(pc)
    girar(0.03)
    assert app.cartoes() == [("shortcuts_1", ("pc", "ps5"))]
    assert _comum(pc) == _comum(app.ps()) == ("", 4, "")


def test_separar_deixa_copias_independentes(app):
    pc = app.pc(rating=4, notes="n")
    app.sincronizar(_titulo())
    dados.separar([f"ps:{_CONTA}:{_PS5}"])
    versoes.recalcular()
    assert _comum(app.ps()) == ("", 4, "n")
    _mudar(pc, rating=1)
    assert app.ps().rating == 4
    _mudar(app.ps(), notes="outra")
    assert pc.notes == "n"
    # Juntos de novo: cada lado traz o que mudou nele.
    dados.mesclar([f"ps:{_CONTA}:{_PS5}"], "pc:shortcuts_1")
    versoes.recalcular()
    assert _comum(pc) == _comum(app.ps()) == ("", 1, "outra")


def test_zerado_do_pc_continua_em_zerados(app):
    pc = app.pc(nome="God of War", status="beaten", removed=True, rating=5)
    app.sincronizar(_titulo(_PS4, "God of War", "ps4"))
    assert app.cartoes(app.zerados) == [("shortcuts_1", ("pc",))]
    assert app.cartoes() == [(_ID4, ("ps4",))]
    _mudar(app.ps(_ID4), status="playing")
    assert _comum(pc) == ("beaten", 5, "")
    assert app.ps(_ID4).rating == 0


def test_excluir_a_versao_do_ps_nao_limpa_a_do_pc(app):
    """Tudo no mesmo turno, antes de os grupos serem refeitos."""
    pc = app.pc(status="beaten", rating=4, notes="n")
    app.sincronizar(_titulo())
    app.ps().remove_game()
    app.store.excluir(app.ps())
    girar(0.03)
    assert _comum(pc) == ("beaten", 4, "n")


def test_o_zerado_do_pc_vence_o_que_veio_do_ps(app):
    """A importação já pode ter juntado o jogo novo ao do PlayStation quando a ligação com o zerado acontece."""
    zerado = app.pc(1, "Elden Ring", status="beaten", removed=True, rating=5, notes="do pc", steam_appid="1")
    app.sincronizar(_titulo())
    _mudar(app.ps(), rating=2, notes="do ps")
    novo = app.pc(2, steam_appid="1")
    assert novo.rating == 2
    assert ligar_zerado(novo) is True
    assert app.store.get(zerado.game_id) is None
    assert _comum(novo) == _comum(app.ps()) == ("beaten", 5, "do pc")


def test_mescla_feita_a_mao_acompanha_o_zerado_ligado(app):
    zerado = app.pc(1, "Elden Ring (edição do PC)", status="beaten", steam_appid="1")
    app.sincronizar(_titulo())
    versoes.mesclar([f"ps:{_CONTA}:{_PS5}"], "pc:shortcuts_1")
    girar(0.05)
    assert app.cartoes() == [("shortcuts_1", ("pc", "ps5"))]
    zerado.remove_game()
    girar(0.05)
    novo = app.pc(2, "Elden Ring (edição do PC)", steam_appid="1")
    assert ligar_zerado(novo) is True
    girar(0.1)
    assert app.cartoes() == [("shortcuts_2", ("pc", "ps5"))]


# --- disco -------------------------------------------------------------------------------------------


def _reabrir(monkeypatch):
    girar(0.2)
    async_manager.esperar_gravacoes()
    monkeypatch.setattr(versoes, "_estado", versoes._Estado())  # noqa: SLF001
    novo = _App()
    monkeypatch.setattr(shared, "store", novo.store, raising=False)
    carregar_jogos_do_disco(novo.store)
    biblioteca.importar(dados.titulos())
    versoes.recalcular()
    girar(0.03)
    return novo


def test_reabrir_mantem_o_cartao_e_os_dados_sem_gravar(app, gravacoes, monkeypatch):
    app.pc(rating=4)
    app.sincronizar(_titulo())
    _mudar(app.ps(), rating=0, status="playing")
    shared.schema.set_boolean("steam-metadata", False)
    girar(0.2)
    gravacoes.clear()
    antes = (shared.app_dir / "playstation.json").stat().st_mtime_ns
    novo = _reabrir(monkeypatch)
    assert novo.cartoes() == [("shortcuts_1", ("pc", "ps5"))]
    assert _comum(novo.ps()) == _comum(novo.store.get("shortcuts_1")) == ("playing", 0, "")
    girar(0.1)
    assert gravacoes == []
    assert (shared.app_dir / "playstation.json").stat().st_mtime_ns == antes


def test_a_volta_do_pc_depois_de_reabrir_tambem_respeita_o_que_mudou(app, monkeypatch):
    app.pc(rating=4)
    app.sincronizar(_titulo())
    _mudar(app.ps(), rating=5)
    app.store.get("shortcuts_1").remove_game()
    girar(0.03)
    novo = _reabrir(monkeypatch)
    _mudar(novo.ps(), rating=1)
    novo = _reabrir(monkeypatch)
    pc = novo.store.get("shortcuts_1")
    pc.removed = False
    _mudar(pc)
    girar(0.03)
    assert pc.rating == novo.ps().rating == 1


def test_arquivo_danificado_perde_as_separacoes_mas_separar_devolve_o_de_cada_um(app):
    """A contagem recomeça e o nome volta a juntar: o que era só de um não pode sumir com isso."""
    app.sincronizar(_titulo())
    _mudar(app.ps(), notes="do ps5")
    (shared.app_dir / "playstation.json").write_text("{", encoding="utf-8")
    versoes._estado = versoes._Estado()  # noqa: SLF001
    versoes.recalcular()
    pc = app.pc(notes="do pc")
    assert len(app.cartoes()) == 1 and app.ps().notes == "do pc"
    app.sincronizar(_titulo())
    versoes.separar([_DO_PS5, "pc:shortcuts_1"])
    assert (pc.notes, app.ps().notes) == ("do pc", "do ps5")


def test_arquivo_de_versao_mais_nova_nao_junta_nem_altera_nada(app):
    """Sem as separações guardadas, juntar pelo nome misturaria jogos que a pessoa separou."""
    app.sincronizar(_titulo())
    _mudar(app.ps(), rating=2)
    (shared.app_dir / "playstation.json").write_text('{"versao": 99}', encoding="utf-8")
    versoes._estado = versoes._Estado()  # noqa: SLF001
    versoes.recalcular()
    pc = app.pc(rating=4)
    assert len(app.cartoes()) == 2
    assert (pc.rating, app.ps().rating) == (4, 2)


def test_o_arquivo_que_ficou_ilegivel_nao_desfaz_os_cartoes(app):
    app.pc()
    app.sincronizar(_titulo())
    (shared.app_dir / "playstation.json").write_text("{", encoding="utf-8")
    versoes.recalcular()
    assert app.cartoes() == [("shortcuts_1", ("pc", "ps5"))]


def test_marcas_editadas_a_mao_sao_recusadas(app):
    """Uma data absurda faria um lado vencer para sempre; o resto derrubaria a comparação."""
    boa = ["abc", 5.0]
    lido = Jogo(
        {
            "game_id": "a", "source": "imported", "name": "A",
            "marcas": {"status": boa, "rating": ["abc", 1e300], "notes": [1, 2], "name": boa, "x": None},
        }
    )  # fmt: skip
    assert lido.marcas == {"status": boa}
    for ruim in ([], "x", {"rating": ["abc", float("nan")]}, {"rating": ["abc", True]}, {"rating": ["", 1]}):
        lido.update_values({"marcas": ruim})
        assert lido.marcas is None, ruim


# --- quem é mais novo ----------------------------------------------------------------------------------


@pytest.mark.parametrize("ps_mudou", [True, False])
def test_ligar_ao_zerado_respeita_o_que_mudou_no_ps(app, ps_mudou):
    """O zerado e o do PS já estiveram juntos: vale o mais novo dos dois, e não sempre o zerado, que é excluído."""
    zerado = app.pc(1, status="beaten", rating=5, notes="velha", steam_appid="1")
    app.sincronizar(_titulo())
    zerado.remove_game()
    girar(0.03)
    if ps_mudou:
        _mudar(app.ps(), status="playing", rating=0, notes="nova do ps5")
    novo = app.pc(2, steam_appid="1")
    assert ligar_zerado(novo) is True
    girar(0.03)
    esperado = ("playing", 0, "nova do ps5") if ps_mudou else ("beaten", 5, "velha")
    assert _comum(novo) == _comum(app.ps()) == esperado


def test_ligar_antes_de_juntar_tambem_respeita_o_que_mudou_no_ps(app):
    zerado = app.pc(1, status="beaten", rating=5, notes="velha", steam_appid="1")
    app.sincronizar(_titulo())
    zerado.remove_game()
    girar(0.03)
    _mudar(app.ps(), notes="nova do ps5")
    novo = Jogo({"game_id": "shortcuts_2", "source": "shortcuts", "name": "Elden Ring", "executable": "x", "steam_appid": "1"})
    app.store.add_game(novo, {})
    assert ligar_zerado(novo) is True  # no mesmo ciclo: os grupos ainda não foram refeitos
    girar(0.03)
    assert _comum(novo) == _comum(app.ps()) == ("beaten", 5, "nova do ps5")


def test_o_que_o_zerado_trocou_continua_valendo_na_volta_de_outra_versao(app):
    """O PS4 sai, o zerado do PC é ligado, e a nota muda: o PS4 que volta traz a nota velha."""
    app.pc(1, status="beaten", removed=True, rating=5, steam_appid="1")
    app.sincronizar(_titulo(), _titulo(_PS4, "Elden Ring", "ps4"))
    _mudar(app.ps(), rating=2)
    app.ps(_ID4).remove_game()
    girar(0.03)
    novo = app.pc(2, steam_appid="1")
    ligar_zerado(novo)
    _mudar(novo, rating=4)
    app.ps(_ID4).removed = False
    _mudar(app.ps(_ID4))
    girar(0.03)
    assert [j.rating for j in (novo, app.ps(), app.ps(_ID4))] == [4, 4, 4]


def test_o_jogo_adotado_com_outro_id_nao_apaga_o_que_mudou_no_ps(app):
    pc = app.pc(1, rating=3, notes="v1", shortcut_path="C:/x/a.lnk")
    app.sincronizar(_titulo())
    restauracao.gravar({"shortcuts_1"}, 5)
    pc.update()
    girar(0.03)
    _mudar(app.ps(), notes="v2")
    achado = {"game_id": "shortcuts_9", "source": "shortcuts", "name": "Elden Ring", "executable": "y", "shortcut_path": "C:/x/a.lnk"}
    app.store.add_game(Jogo(achado), {"identity_anchor": True})
    restauracao.gravar(set(), 5)
    pc.update()
    girar(0.03)
    assert app.cartoes() == [("shortcuts_9", ("pc", "ps5"))]
    assert _comum(pc) == _comum(app.ps()) == ("", 3, "v2")


def test_remover_e_desfazer_com_dois_do_pc_de_mesmo_nome(app):
    a = app.pc(1, status="playing", rating=5, notes="A")
    b = app.pc(2, "Elden Ring Remastered", rating=3, notes="B")
    app.sincronizar(_titulo())
    a.remove_game()
    girar(0.03)
    assert _comum(b) == _comum(app.ps()) == ("playing", 3, "B")
    a.removed = False
    _mudar(a)
    girar(0.03)
    assert _comum(a) == _comum(app.ps()) == ("playing", 5, "A")
    assert _comum(b) == ("playing", 3, "B")


@pytest.mark.parametrize("pendente", [True, False])
def test_backup_feito_no_meio_da_sessao(app, monkeypatch, pendente):
    """O backup copia os jogos como estão no disco, sem esperar o app fechar."""
    app.pc(1, rating=2)
    app.sincronizar(_titulo())
    _mudar(app.store.get("shortcuts_1"), rating=3, notes="v1")
    girar(0.1)
    if pendente:
        restauracao.gravar({"shortcuts_1"}, 5)
    novo = _reabrir(monkeypatch)
    _mudar(novo.ps(), rating=5, notes="v2")
    restauracao.gravar(set(), 5)
    novo.store.get("shortcuts_1").update()
    girar(0.03)
    assert _comum(novo.ps()) == _comum(novo.store.get("shortcuts_1")) == ("", 5, "v2")


def test_queda_entre_as_duas_gravacoes_fica_com_a_mais_nova(app, monkeypatch):
    pc = app.pc(1, rating=2)
    app.sincronizar(_titulo())
    girar(0.1)
    async_manager.esperar_gravacoes()
    arquivo = shared.games_dir / "shortcuts_1.json"
    antes = arquivo.read_bytes()
    _mudar(app.ps(), rating=0, notes="nova")
    girar(0.1)
    async_manager.esperar_gravacoes()
    arquivo.write_bytes(antes)
    novo = _reabrir(monkeypatch)
    assert _comum(novo.store.get(pc.game_id)) == _comum(novo.ps()) == ("", 0, "nova")


def test_o_registro_esvaziado_do_ps_nao_apaga_os_dados_do_pc(app):
    pc = app.pc(1, status="beaten", rating=5, notes="A")
    app.sincronizar(_titulo())
    app.ps().remove_game()
    girar(0.03)
    app.store.excluir(app.ps())
    girar(0.03)
    app.ps().definir_status("beaten")
    _mudar(app.ps())
    app.ps().definir_status("")
    _mudar(app.ps())
    girar(0.03)
    assert app.cartoes() == [("shortcuts_1", ("pc", "ps5"))]
    assert _comum(pc) == _comum(app.ps()) == ("beaten", 5, "A")


def test_mudancas_dos_dois_lados_vale_a_mais_nova(app):
    pc = app.pc(rating=1)
    app.sincronizar(_titulo())
    dados.separar([f"ps:{_CONTA}:{_PS5}"])
    versoes.recalcular()
    _mudar(pc, rating=2, notes="do pc")
    _mudar(app.ps(), rating=5)
    dados.mesclar([f"ps:{_CONTA}:{_PS5}"], "pc:shortcuts_1")
    versoes.recalcular()
    assert _comum(pc) == _comum(app.ps()) == ("", 5, "do pc")


def test_empate_na_data_fica_com_o_preenchido(app):
    pc = app.pc(notes="n")
    app.sincronizar(_titulo())
    dados.separar([f"ps:{_CONTA}:{_PS5}"])
    versoes.recalcular()
    pc.receber("notes", "", pc.marcas["notes"])
    dados.mesclar([f"ps:{_CONTA}:{_PS5}"], "pc:shortcuts_1")
    versoes.recalcular()
    assert pc.notes == app.ps().notes == "n"


def test_metadados_que_chegam_nao_tocam_nas_marcas(app):
    """O Steam chama o `update_values` de outra thread."""
    pc = app.pc(notes="n")
    app.sincronizar(_titulo())
    marcas = pc.marcas
    pc.update_values({"genre": "RPG"})
    assert pc.marcas is marcas


def test_o_do_ps_que_volta_recebe_o_que_mudou_no_pc(app):
    pc = app.pc(rating=4, notes="n")
    app.sincronizar(_titulo())
    app.ps().remove_game()
    girar(0.03)
    _mudar(pc, rating=0, notes="outra")
    app.ps().removed = False
    _mudar(app.ps())
    girar(0.03)
    assert _comum(pc) == _comum(app.ps()) == ("", 0, "outra")


def test_jogo_que_nunca_se_juntou_nao_ganha_marcas(app):
    pc = app.pc(nome="Outro")
    app.sincronizar(_titulo())
    _mudar(pc, rating=3)
    _mudar(app.ps(), rating=4)
    assert pc.marcas is app.ps().marcas is None


# --- vários do PC com o mesmo nome -----------------------------------------------------------------------


def _alternar(app, jogo):
    if jogo.removed:
        jogo.removed = False
        _mudar(jogo)
    else:
        jogo.remove_game()
    girar(0.03)


def test_remover_o_remaster_que_assumiu_o_cartao_nao_muda_o_original(app):
    original = app.pc(5, status="beaten", rating=5, notes="A")
    app.sincronizar(_titulo())
    remaster = app.pc(2, "Elden Ring Remastered")
    assert app.cartoes()[0][0] == remaster.game_id
    _mudar(remaster, status="playing", rating=3, notes="B")
    _alternar(app, remaster)
    assert _comum(original) == _comum(app.ps()) == ("beaten", 5, "A")
    _alternar(app, remaster)
    assert _comum(remaster) == _comum(app.ps()) == ("playing", 3, "B")
    assert _comum(original) == ("beaten", 5, "A")


def test_desfazer_duas_vezes_com_o_outro_editado_no_meio(app):
    a, b = app.pc(1, notes="A"), app.pc(2, "Elden Ring Remastered")
    app.sincronizar(_titulo())
    _alternar(app, a)
    _alternar(app, a)
    _mudar(b, notes="B")
    _alternar(app, a)
    assert app.ps().notes == "B"
    _alternar(app, a)
    assert (a.notes, app.ps().notes, b.notes) == ("A", "A", "B")


def test_a_mudanca_do_ps_que_ninguem_mais_tem_vale_na_volta(app):
    a, b = app.pc(1, notes="A"), app.pc(2, "Elden Ring Remastered")
    app.sincronizar(_titulo())
    _alternar(app, a)
    _alternar(app, b)
    _mudar(app.ps(), notes="nova do ps5")
    _alternar(app, a)
    assert a.notes == app.ps().notes == "nova do ps5"


@pytest.mark.parametrize("quantos, passos", [(2, 4), (3, 3)])
def test_mexer_num_jogo_do_pc_nunca_muda_a_anotacao_de_outro(app_qt, monkeypatch, quantos, passos):  # noqa: ARG001
    """Toda ordem de instalar, editar, remover, desfazer, separar e mesclar, sem disco nem laço de eventos."""
    solto = {f"ps:{_CONTA}:{_PS5}": "solo"}
    titulo = {"nome": "Elden Ring", "plataforma": "ps5", "segundos": 1, "ultima": 1}
    acoes = [(acao, n) for n in range(quantos) for acao in ("alternar", "editar")] + [("editar", "ps"), ("separar", "ps")]
    for ordem in itertools.product(acoes, repeat=passos):
        store = Store()
        store.add_manager(ExibicaoManager(ModeloDaBiblioteca()))
        monkeypatch.setattr(shared, "store", store)
        monkeypatch.setattr(versoes, "_estado", versoes._Estado())  # noqa: SLF001
        lido = {"titulos": {f"{_CONTA}:{_PS5}": titulo}, "mesclas": {}}
        versoes._estado.lido = lido  # noqa: SLF001
        jogos: dict = {"ps": Jogo({"game_id": _ID5, "source": "playstation", "name": "Elden Ring", "executable": ""})}
        store.add_game(jogos["ps"], {})
        for i, (acao, quem) in enumerate(ordem):
            versoes._refazer()  # noqa: SLF001
            jogo, novo = jogos.get(quem), False
            if jogo is None:  # instalar; o de número maior tem o id menor, e assume o cartão
                jogo = jogos[quem] = Jogo(
                    {"game_id": f"s_{9 - quem}", "source": "s", "name": "Elden Ring", "executable": "x", "notes": "" if quem else "0"}
                )
                store.add_game(jogo, {})
                novo = True
            antes = {q: j.notes for q, j in jogos.items()}
            marcas = {q: (j.marcas or {}).get("notes") for q, j in jogos.items()}
            if acao == "separar":
                lido["mesclas"] = {} if lido["mesclas"] else solto
            elif acao == "editar":
                _mudar(jogo, notes=f"{quem}-{i}")
            elif not novo:
                jogo.removed = not jogo.removed
                _mudar(jogo)
            versoes._refazer()  # noqa: SLF001
            representante = versoes.representante(_ID5)
            for q, outro in jogos.items():
                if q == "ps" or (acao, quem) == ("editar", q) or not antes[q] or outro.notes == antes[q]:
                    continue
                # Só muda no cartão que junta as versões: por uma edição no do PS, ou porque ele tinha algo mais novo que
                # nenhum outro jogo do PC guarda.
                assert outro.game_id == representante, (ordem[: i + 1], q)
                guardado = any(marca == marcas["ps"] for outra, marca in marcas.items() if outra not in ("ps", q))
                assert (acao, quem) == ("editar", "ps") or not guardado, (ordem[: i + 1], q)


# --- mesclar e separar à mão ------------------------------------------------------------------------------

_DO_PS5, _DO_PS4 = f"ps:{_CONTA}:{_PS5}", f"ps:{_CONTA}:{_PS4}"


def _dois_jogos(app):
    """O mesmo jogo com nomes diferentes: só a pessoa sabe que é um só."""
    pc = app.pc(nome="Directive 8020", status="beaten", rating=4, notes="do pc")
    app.sincronizar(_titulo(nome="The Dark Pictures: D8020"))
    _mudar(app.ps(), status="playing", rating=2, notes="do ps5")
    return pc, app.ps()


def test_mesclar_vale_o_do_pc_e_separar_devolve_o_de_cada_um(app):
    pc, ps = _dois_jogos(app)
    antes = [(_comum(jogo), jogo.marcas) for jogo in (pc, ps)]
    assert versoes.vencedor_da_mescla([_DO_PS5], "pc:shortcuts_1") is pc
    versoes.mesclar([_DO_PS5], "pc:shortcuts_1")
    assert app.cartoes() == [("shortcuts_1", ("pc", "ps5"))]
    assert _comum(pc) == _comum(ps) == ("beaten", 4, "do pc")
    versoes.separar([_DO_PS5, "pc:shortcuts_1"])
    girar(0.03)
    assert len(app.cartoes()) == 2
    assert [(_comum(jogo), jogo.marcas) for jogo in (pc, ps)] == antes
    assert pc.antes_da_mescla is ps.antes_da_mescla is None


def test_na_mescla_o_vazio_do_pc_vem_do_ps_e_nada_e_perguntado(app):
    pc = app.pc(nome="Directive 8020", rating=4)
    app.sincronizar(_titulo(nome="D8020"))
    _mudar(app.ps(), notes="do ps5", rating=4)
    assert versoes.vencedor_da_mescla([_DO_PS5], "pc:shortcuts_1") is None
    versoes.mesclar([_DO_PS5], "pc:shortcuts_1")
    assert _comum(pc) == _comum(app.ps()) == ("", 4, "do ps5")
    versoes.separar([_DO_PS5, "pc:shortcuts_1"])
    assert (_comum(pc), _comum(app.ps())) == (("", 4, ""), ("", 4, "do ps5"))


@pytest.mark.parametrize("quem", ["pc", "ps"])
def test_editado_depois_da_mescla_cada_um_fica_com_a_copia(app, quem):
    pc, ps = _dois_jogos(app)
    versoes.mesclar([_DO_PS5], "pc:shortcuts_1")
    _mudar(pc if quem == "pc" else ps, rating=5)
    versoes.separar([_DO_PS5, "pc:shortcuts_1"])
    assert _comum(pc) == _comum(ps) == ("beaten", 5, "do pc")
    assert pc.antes_da_mescla is ps.antes_da_mescla is None


def test_a_mescla_a_mao_vale_o_do_pc_mesmo_com_o_do_ps_mais_novo(app):
    """Já estiveram juntos: pelas marcas venceria o mais novo, e a tela diz que vale o do PC."""
    pc = app.pc(notes="n")
    app.sincronizar(_titulo())
    versoes.separar([_DO_PS5, "pc:shortcuts_1"])
    _mudar(app.ps(), notes="nova do ps5", rating=3)
    versoes.mesclar([_DO_PS5], "pc:shortcuts_1")
    assert _comum(pc) == _comum(app.ps()) == ("", 3, "n")
    versoes.recalcular()
    assert _comum(pc) == _comum(app.ps()) == ("", 3, "n")
    versoes.separar([_DO_PS5, "pc:shortcuts_1"])
    assert (_comum(pc), _comum(app.ps())) == (("", 0, "n"), ("", 3, "nova do ps5"))


def test_duas_mesclas_seguidas_devolvem_o_de_antes_da_primeira(app):
    pc, ps5 = _dois_jogos(app)
    app.sincronizar(_titulo(nome="The Dark Pictures: D8020"), _titulo(_PS4, "Outro nome", "ps4"))
    ps4 = app.ps(_ID4)
    _mudar(ps4, notes="do ps4")
    versoes.mesclar([_DO_PS4], _DO_PS5)
    assert _comum(ps4) == ("playing", 2, "do ps5")
    versoes.mesclar([_DO_PS4, _DO_PS5], "pc:shortcuts_1")
    assert _comum(pc) == _comum(ps5) == _comum(ps4) == ("beaten", 4, "do pc")
    versoes.separar([_DO_PS4, _DO_PS5, "pc:shortcuts_1"])
    assert [j.notes for j in (pc, ps5, ps4)] == ["do pc", "do ps5", "do ps4"]


@pytest.mark.parametrize("estragado", [False, True])
def test_separar_depois_de_reabrir(app, monkeypatch, estragado):
    _dois_jogos(app)
    versoes.mesclar([_DO_PS5], "pc:shortcuts_1")
    girar(0.2)
    if estragado:
        arquivo = shared.games_dir / f"{_ID5}.json"
        lido = json.loads(arquivo.read_text(encoding="utf-8"))
        lido["antes_da_mescla"]["rating"][0] = "ótimo"
        arquivo.write_text(json.dumps(lido), encoding="utf-8")
    novo = _reabrir(monkeypatch)
    assert novo.cartoes() == [("shortcuts_1", ("pc", "ps5"))]
    versoes.separar([_DO_PS5, "pc:shortcuts_1"])
    assert _comum(novo.store.get("shortcuts_1")) == ("beaten", 4, "do pc")
    assert _comum(novo.ps()) == (("beaten", 4, "do pc") if estragado else ("playing", 2, "do ps5"))


def test_separar_com_o_do_pc_removido_ou_com_outro_id(app):
    pc, ps = _dois_jogos(app)
    pc.shortcut_path = "C:/x/a.lnk"
    app.store._index_shortcut(pc)  # noqa: SLF001
    versoes.mesclar([_DO_PS5], "pc:shortcuts_1")
    achado = {"game_id": "shortcuts_9", "source": "shortcuts", "name": pc.name, "executable": "y", "shortcut_path": "C:/x/a.lnk"}
    app.store.add_game(Jogo(achado), {"identity_anchor": True})
    girar(0.03)
    assert pc.game_id == "shortcuts_9"
    pc.remove_game()
    girar(0.03)
    versoes.separar([_DO_PS5, "pc:shortcuts_9"])
    assert (_comum(pc), _comum(ps)) == (("beaten", 4, "do pc"), ("playing", 2, "do ps5"))


def test_mescla_que_nao_foi_gravada_nao_muda_nada(app, monkeypatch):
    pc, ps = _dois_jogos(app)
    respostas = []
    with monkeypatch.context() as sem_disco:
        sem_disco.setattr(dados, "_gravar", lambda _dados: False)
        versoes.mesclar([_DO_PS5], "pc:shortcuts_1", respostas.append)
    assert (_comum(pc), _comum(ps)) == (("beaten", 4, "do pc"), ("playing", 2, "do ps5"))
    versoes.mesclar([_DO_PS5], "pc:shortcuts_1", respostas.append)
    monkeypatch.setattr(dados, "_gravar", lambda _dados: False)
    versoes.separar([_DO_PS5, "pc:shortcuts_1"], respostas.append)
    assert respostas == [False, True, False]  # quem pediu avisa a pessoa
    assert versoes.mesclas() == {_DO_PS5: "pc:shortcuts_1"}
    assert _comum(pc) == _comum(ps) == ("beaten", 4, "do pc")
    assert ps.antes_da_mescla is not None


@pytest.mark.parametrize(
    "ruim",
    [
        [], {"id": ""}, {"id": "a"}, {"id": "a", "versoes": 2},
        {"id": "a", "status": ["", None, ["o", 1]], "rating": [1, None, ["o", 1]], "notes": ["", None, ["o", 1]]},
        {"id": "a", "versoes": 2, "status": ["", None, ["o", 1]], "rating": [9, None, ["o", 1]], "notes": ["", None, ["o", 1]]},
        {"id": "a", "versoes": 2, "status": ["", None, ["o", 1]], "rating": [True, None, ["o", 1]], "notes": ["", None, ["o", 1]]},
        {"id": "a", "versoes": 2, "status": ["", ["o", 1e300], ["o", 1]], "rating": [1, None, ["o", 1]], "notes": ["", None, ["o", 1]]},
        {"id": "a", "versoes": 2, "status": ["", None, None], "rating": [1, None, ["o", 1]], "notes": ["", None, ["o", 1]]},
    ],
)  # fmt: skip
def test_o_guardado_da_mescla_fora_do_formato_e_ignorado(app, ruim):
    assert Jogo({"game_id": "a", "source": "imported", "name": "A", "antes_da_mescla": ruim}).antes_da_mescla is None


def test_mesclar_e_separar_nunca_perdem_o_que_estava_escrito(app_qt, monkeypatch):  # noqa: ARG001
    """Toda ordem de editar, limpar, remover, desfazer, mesclar e separar à mão, sem disco nem laço de eventos."""
    titulo = {"nome": "Outro nome", "plataforma": "ps5", "segundos": 1, "ultima": 1}
    chaves = [_DO_PS5, "pc:s_1"]
    acoes = ["editar pc", "editar ps", "limpar ps", "alternar pc", "mesclar", "separar"]
    for ordem in itertools.product(acoes, repeat=4):
        store = Store()
        store.add_manager(ExibicaoManager(ModeloDaBiblioteca()))
        monkeypatch.setattr(shared, "store", store)
        monkeypatch.setattr(versoes, "_estado", versoes._Estado())  # noqa: SLF001
        lido = {"titulos": {f"{_CONTA}:{_PS5}": titulo}, "mesclas": {}}
        monkeypatch.setattr(dados, "guardados", lambda lido=lido: lido)
        monkeypatch.setattr(dados, "mesclar", lambda itens, com, lido=lido: lido["mesclas"].update(dict.fromkeys(itens, com)) or lido)
        monkeypatch.setattr(dados, "separar", lambda itens, lido=lido: lido["mesclas"].update(dict.fromkeys(itens, "solo")) or lido)
        ps = Jogo({"game_id": _ID5, "source": "playstation", "name": "Outro nome", "executable": "", "notes": "ps"})
        pc = Jogo({"game_id": "s_1", "source": "s", "name": "Elden Ring", "executable": "x", "notes": "pc"})
        for jogo in (ps, pc):
            store.add_game(jogo, {})
        versoes.recalcular()
        devolver = None  # o que cada um tinha antes da mescla, enquanto ninguém editou nada
        for i, acao in enumerate(ordem):
            onde, antes = ordem[: i + 1], (pc.notes, ps.notes)
            juntos = versoes.representante(_ID5) == "s_1"
            if acao == "alternar pc":
                pc.removed = not pc.removed
                _mudar(pc)
            elif acao == "mesclar":
                avisa = versoes.vencedor_da_mescla([_DO_PS5], "pc:s_1") is not None
                versoes.mesclar([_DO_PS5], "pc:s_1")
                assert avisa or {*antes} - {""} <= {pc.notes, ps.notes}, onde
                if not juntos and not pc.removed:
                    assert pc.notes == ps.notes == (antes[0] or antes[1]), onde
                    devolver = antes
            elif acao == "separar":
                versoes.separar(chaves)
                assert (pc.notes, ps.notes) == (devolver or antes), onde
                devolver = None
            else:
                devolver = None
                _mudar(pc if acao == "editar pc" else ps, notes="" if acao == "limpar ps" else f"{acao}-{i}")
            versoes._refazer()  # noqa: SLF001


@pytest.mark.parametrize("semente", range(3))
def test_quatro_versoes_ao_acaso_nunca_perdem_o_que_estava_escrito(app_qt, monkeypatch, semente):  # noqa: ARG001
    """Dois do PC, um do PS5 e um do PS4, com nomes iguais ou não: só uma mescla com aviso, ou uma edição, some com um texto."""
    sorte = random.Random(semente)
    for _ in range(300):
        store = Store()
        store.add_manager(ExibicaoManager(ModeloDaBiblioteca()))
        monkeypatch.setattr(shared, "store", store)
        monkeypatch.setattr(versoes, "_estado", versoes._Estado())  # noqa: SLF001
        nomes = [sorte.choice("AB") for _ in range(4)]
        titulos = {f"{_CONTA}:{_PS5}": (nomes[2], "ps5"), f"{_CONTA}:{_PS4}": (nomes[3], "ps4")}
        lido = {
            "titulos": {k: {"nome": n, "plataforma": p, "segundos": 1, "ultima": 1} for k, (n, p) in titulos.items()},
            "mesclas": {},
        }  # fmt: skip

        def mesclar(itens, com, lido=lido):
            lido["mesclas"].update(dict.fromkeys(itens, com))
            return lido

        def separar(itens, lido=lido):
            mesclas = lido["mesclas"]
            for item in itens:
                for outro in [outro for outro, alvo in mesclas.items() if alvo == item]:
                    del mesclas[outro]
                mesclas[item] = "solo"
            return lido

        monkeypatch.setattr(dados, "guardados", lambda lido=lido: lido)
        monkeypatch.setattr(dados, "mesclar", mesclar)
        monkeypatch.setattr(dados, "separar", separar)
        jogos = {
            f"pc:s_{n}": Jogo({"game_id": f"s_{n}", "source": "s", "name": nomes[n], "executable": "x", "notes": f"pc{n}"})
            for n in range(2)
        }
        for chave, id_, nome, plataforma in ((_DO_PS5, _ID5, nomes[2], "ps5"), (_DO_PS4, _ID4, nomes[3], "ps4")):
            campos = {"game_id": id_, "source": "playstation", "name": nome, "executable": "", "plataforma": plataforma}
            jogos[chave] = Jogo({**campos, "notes": plataforma})
        for jogo in jogos.values():
            store.add_game(jogo, {})
        versoes.recalcular()
        feito = []
        for i in range(9):
            acao, quem = sorte.choice(["editar", "limpar", "alternar", *["mesclar", "separar"] * 2]), sorte.choice([*jogos])
            itens = [versoes._item(chave, jogo) for chave, jogo in jogos.items()]  # noqa: SLF001
            juntos = [[item.chave for item in jogo.itens] for jogo in versoes.consolidar(itens, lido["mesclas"])]
            partes = next(partes for partes in juntos if quem in partes)
            escritos = {jogo.notes for jogo in jogos.values()} - {""}
            avisa = False
            if acao in ("editar", "limpar"):
                _mudar(jogos[quem], notes=f"e{i}" if acao == "editar" else "")
            elif acao == "alternar":
                _mudar(jogos[quem], removed=not jogos[quem].removed)
            elif acao == "separar":
                versoes.separar(partes)
            elif outros := [chave for chave in jogos if chave not in partes]:
                com = sorte.choice(outros)
                avisa = versoes.vencedor_da_mescla(partes, com) is not None
                versoes.mesclar(partes, com)
            feito.append((acao, quem))
            if acao in ("mesclar", "separar") and not avisa:
                assert escritos <= {jogo.notes for jogo in jogos.values()}, (nomes, feito)
            versoes._refazer()  # noqa: SLF001


# --- Jogos Zerados ---------------------------------------------------------------------------------------


@pytest.mark.parametrize("outra", ["pc", "ps5"])
def test_versao_zerada_retirada_do_cartao_nao_vai_para_zerados(app, outra):
    """Some só o selo; se a que ficou também sair, vale a regra de sempre."""
    if outra == "pc":
        fica = app.pc(status="beaten")
        app.sincronizar(_titulo())
        sai = app.ps()
    else:
        app.sincronizar(_titulo(), _titulo(_PS4, "Elden Ring", "ps4"))
        fica, sai = app.ps(), app.ps(_ID4)
        _mudar(fica, status="beaten")
    avisos = []
    sai.aviso.connect(lambda texto, _acao: avisos.append(texto))
    sai.remove_game()
    assert avisos == [f"{sai.name} removido"]
    assert app.cartoes(app.zerados) == []
    girar(0.03)
    assert app.cartoes(app.zerados) == []
    assert app.cartoes() == [(fica.game_id, (outra,))]
    fica.remove_game()
    girar(0.03)
    assert app.cartoes() == []
    assert sorted(c[0] for c in app.cartoes(app.zerados)) == sorted([fica.game_id, sai.game_id])


def test_seletor_de_zerados_nao_oferece_a_versao_retirada_do_cartao(app):
    """Escolhida, ela sairia da lista sem aparecer em Jogos Zerados."""
    pc = app.pc(status="playing")
    app.sincronizar(_titulo())
    app.ps().remove_game()
    girar(0.03)
    assert candidatos() == []
    pc.remove_game()
    girar(0.03)
    assert {jogo.game_id for jogo in candidatos()} == {pc.game_id, _ID5}


def test_versao_retirada_continua_fora_de_zerados_depois_de_reabrir(app, monkeypatch):
    app.pc(status="beaten")
    app.sincronizar(_titulo())
    app.ps().remove_game()
    novo = _reabrir(monkeypatch)
    assert novo.cartoes(novo.zerados) == []


# --- custo -------------------------------------------------------------------------------------------


def test_mudar_um_jogo_nao_rele_o_arquivo_nem_refaz_os_grupos(app, monkeypatch):
    pc = app.pc()
    app.sincronizar(_titulo())
    girar(0.05)
    monkeypatch.setattr(dados, "_ler", lambda: pytest.fail("leu playstation.json"))
    refeitos = []
    original = versoes.consolidar
    monkeypatch.setattr(versoes, "consolidar", lambda *a: (refeitos.append(1), original(*a))[1])
    for n in range(5):
        _mudar(pc, playtime=n, status=["", "playing"][n % 2])
    girar(0.05)
    assert refeitos == []
    # Vinte de uma vez: um cálculo só.
    for n in range(20):
        app.store.add_game(Jogo({"game_id": f"i_{n}", "source": "imported", "name": f"N {n}", "executable": "x"}), {})
    girar(0.05)
    assert refeitos == [1]


# --- o resto do app ----------------------------------------------------------------------------------


def test_a_pagina_do_jogo_do_ps_diz_o_tempo_e_a_ultima_vez(app):
    app.sincronizar(_titulo(segundos=7200, ultima=1_700_000_000))
    pagina = DetalhesDoJogo(app.store)
    assert pagina.mostrar(_ID5)
    assert pagina.tempoDeJogo == "Tempo de jogo: 2 horas"
    assert "nunca" not in pagina.jogadoPorUltimo
    # Uma sincronização com a página aberta.
    app.sincronizar(_titulo(segundos=10800, ultima=1_700_000_000))
    assert pagina.tempoDeJogo == "Tempo de jogo: 3 horas"
    pagina.esquecer()


def test_ter_no_console_nao_impede_o_zerado_do_pc(app):
    app.sincronizar(_titulo(nome="God of War"))
    assert zerado_manual.situacao("God of War") == ("novo", None)
    app.ps().remove_game()
    assert zerado_manual.situacao("God of War") == ("novo", None)
    assert descricao(app.ps()).startswith("1 hora · Jogado por último: ")


def test_tirar_a_marca_de_zerado_do_ps_o_devolve_a_biblioteca(app):
    app.sincronizar(_titulo())
    _mudar(app.ps(), status="beaten")
    app.ps().remove_game()
    girar(0.03)
    assert app.cartoes(app.zerados) == [(_ID5, ("ps5",))]
    app.ps().definir_status("playing")
    _mudar(app.ps())
    girar(0.03)
    assert app.cartoes() == [(_ID5, ("ps5",))]
    assert app.cartoes(app.zerados) == []


# --- o disco fora da thread da tela --------------------------------------------------------------------


def test_a_mescla_e_gravada_fora_da_thread_da_tela(app, monkeypatch):
    monkeypatch.setattr(versoes, "_no_disco", _NO_DISCO)
    _dois_jogos(app)
    onde, respostas, gravar = [], [], dados.gravar_atomico
    monkeypatch.setattr(dados, "gravar_atomico", lambda *a: onde.append(threading.current_thread()) or gravar(*a))
    versoes.mesclar([_DO_PS5], "pc:shortcuts_1", respostas.append)
    assert len(app.cartoes()) == 2  # até gravar, nada muda na tela
    for _ in range(50):
        girar(0.02)
        if respostas:
            break
    assert respostas == [True]
    assert onde and threading.main_thread() not in onde
    assert app.cartoes() == [("shortcuts_1", ("pc", "ps5"))]


def test_reler_depois_da_sincronizacao_so_refaz_os_grupos_se_algo_mudou(app, monkeypatch):
    app.pc()
    app.sincronizar(_titulo(segundos=100))
    refeitos, refazer = [], versoes._refazer  # noqa: SLF001
    monkeypatch.setattr(versoes, "_refazer", lambda *a: refeitos.append(1) or refazer(*a))
    versoes.reler()
    assert refeitos == []
    dados.registrar(_CONTA, [_titulo(segundos=200)], 1_700_000_100)
    versoes.reler()
    assert refeitos == [1] and versoes.tempo_e_ultima(app.ps())[0] == 200


def test_o_nome_editado_no_app_decide_a_juncao(app):
    app.pc(nome="Directive 8020")
    app.sincronizar(_titulo(nome="The Dark Pictures: D8020"))
    assert len(app.cartoes()) == 2
    _mudar(app.ps(), name="Directive 8020")
    girar(0.03)
    assert app.cartoes() == [("shortcuts_1", ("pc", "ps5"))]


def test_arquivo_da_2_3_0_com_o_jogo_do_ps_renomeado_continua_num_cartao_so(app):
    """Na 2.3.0 só o nome da Sony juntava as versões: renomear o do PlayStation não separava nada."""
    app.pc()
    app.sincronizar(_titulo())
    _mudar(app.ps(), name="Elden Ring (meu console)")
    titulo = {
        "nome": "ELDEN RING™", "plataforma": "ps5", "imagem": "", "vezes": 4, "primeira": 1_650_000_000, "ultima": 1_700_000_000,
        "segundos": 7200,
    }  # fmt: skip
    conta = {"nome": "jogador", "totais": {_PS5: 7200}, "partida_pendente": False, "sincronizado_em": 1_700_000_000, "trofeus": {}}
    arquivo = {"versao": 1, "contas": {_CONTA: conta}, "titulos": {f"{_CONTA}:{_PS5}": titulo}, "mesclas": {}}
    (shared.app_dir / "playstation.json").write_text(json.dumps(arquivo, ensure_ascii=False, indent=1), encoding="utf-8")
    sessao = {"item": f"ps:{_CONTA}:{_PS5}", "end": 1_690_000_000, "seconds": 1800}
    (shared.app_dir / "playstation_sessions.jsonl").write_text(json.dumps(sessao) + "\n", encoding="utf-8")
    versoes._estado = versoes._Estado()  # noqa: SLF001  (o app abre de novo)
    versoes.recalcular()
    girar(0.03)
    assert app.cartoes() == [("shortcuts_1", ("pc", "ps5"))]
    assert dados.guardados() == arquivo
    assert [(item.total, item.sessoes) for item in dados.itens()] == [(7200, [(1_690_000_000, 1800)])]
    # A sincronização seguinte conta só o que passou do total da 2.3.0.
    dados.registrar(_CONTA, [_titulo(segundos=7260)], 1_700_003_600)
    assert dados.itens()[0].sessoes[1:] == [(1_700_003_600, 60)]


def test_mescla_na_hora_de_fechar_e_aplicada_e_pode_ser_desfeita(app, monkeypatch):
    monkeypatch.setattr(versoes, "_no_disco", _NO_DISCO)
    pc, ps = _dois_jogos(app)
    versoes.mesclar([_DO_PS5], "pc:shortcuts_1")
    versoes.encerrar()  # sem passar pelo ciclo de eventos
    assert _comum(ps) == ("beaten", 4, "do pc") and ps.antes_da_mescla is not None
    versoes.separar([_DO_PS5])
    versoes.encerrar()
    assert (_comum(pc), _comum(ps)) == (("beaten", 4, "do pc"), ("playing", 2, "do ps5"))


def test_duas_mesclas_seguidas_ficam_as_duas(app, monkeypatch):
    monkeypatch.setattr(versoes, "_no_disco", _NO_DISCO)
    _dois_jogos(app)
    app.sincronizar(_titulo(), _titulo(_PS4, "D8020", "ps4"))
    respostas = []
    for chave in (f"ps:{_CONTA}:{_PS5}", f"ps:{_CONTA}:{_PS4}"):
        versoes.mesclar([chave], "pc:shortcuts_1", respostas.append)
    versoes.encerrar()
    assert respostas == [True, True]
    assert app.cartoes() == [("shortcuts_1", ("pc", "ps5", "ps4"))]
