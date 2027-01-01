# test_detalhes.py
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""O modelo da página de detalhes: textos, logo, desfoque e a saída da página."""

import gc
import threading
import time
import weakref

import pytest
from PIL import Image
from PySide6.QtCore import QEventLoop, QSize, QTimer

from kyron import shared
from kyron.jogo import Jogo
from kyron.modelos import detalhes as modulo
from kyron.modelos.detalhes import _FUNDO_SEM_CAPA, DetalhesDoJogo
from kyron.playstation import dados, versoes
from kyron.utils import desfoque, game_logo
from tests.apoio_edicao import girar
from tests.apoio_playstation import _ID4, _ID5, _PS4, _PS5, _titulo, app_do_playstation


def _jogo(game_id="a", **extra):
    return Jogo({"game_id": game_id, "source": "imported", "name": game_id.upper(), **extra})


def _rodar_ate(condicao, limite=5.0):
    fim = time.monotonic() + limite
    while not condicao() and time.monotonic() < fim:
        laco = QEventLoop()
        QTimer.singleShot(10, laco.quit)
        laco.exec()
    return condicao()


def _modelo(store, *jogos):
    for jogo in jogos:
        store.games_by_id[jogo.game_id] = jogo
    return DetalhesDoJogo(store)


def test_nota_cinco_simbolos(app_qt):
    assert modulo.nota(_jogo(rating=3)) == "Minha nota: ★★★☆☆"
    assert modulo.nota(_jogo(rating=0)) == ""
    assert modulo.nota(_jogo(rating=9)) == "Minha nota: ★★★★★"


def test_sem_data_esconde_a_linha(app_qt):
    assert modulo.data_de_lancamento(_jogo()) == ""
    assert modulo.data_de_lancamento(_jogo(release_date="inválida")) == ""
    assert modulo.data_de_lancamento(_jogo(release_date="2/set./2026")) == "Data de lançamento: 2/set./2026"


def test_metacritic_e_avaliacoes(app_qt):
    assert modulo.metacritic(_jogo()) == ""
    assert modulo.metacritic(_jogo(metacritic=0)) == "Metacritic: 0"
    assert modulo.avaliacoes(_jogo(steam_review="Muito positivas")) == "Avaliações: Muito positivas"
    assert modulo.avaliacoes(_jogo()) == ""


def test_controle_so_full_e_partial(app_qt):
    assert modulo.controle(_jogo(controller_support="full")) == "Compatibilidade total com controle"
    assert modulo.controle(_jogo(controller_support="partial")) == "Compatibilidade parcial com controle"
    assert modulo.controle(_jogo(controller_support="none")) == ""
    assert modulo.controle(_jogo()) == ""


def test_jogado_nunca(app_qt):
    assert modulo.jogado_por_ultimo(_jogo(last_played=0)) == "Jogado por último: nunca"
    assert modulo.jogado_por_ultimo(_jogo(last_played=int(time.time()))).startswith("Jogado por último: ")
    assert modulo.adicionado(_jogo(added=int(time.time()))).startswith("Adicionado: ")


def test_tempo_de_jogo_e_tamanho(app_qt):
    assert modulo.tempo_de_jogo(_jogo()) == ""
    assert modulo.tempo_de_jogo(_jogo(playtime=3600 * 10)) == "Tempo de jogo: 10 horas"
    assert modulo.tamanho(_jogo(install_size=3 * 1024**3)) == "Tamanho: 3 GB"
    assert modulo.tamanho(_jogo()) == ""


def test_tamanho_some_no_zerado(app_qt):
    zerado = _jogo(install_size=3 * 1024**3, removed=True, status="beaten")
    assert zerado.zerado
    assert modulo.tamanho(zerado) == ""


def test_rotulo_do_status(app_qt):
    assert modulo.rotulo_do_status(_jogo()) == "Definir status"
    assert modulo.rotulo_do_status(_jogo(status="playing")) == "Jogando"
    assert modulo.rotulo_do_status(_jogo(status="inexistente")) == "Definir status"


def test_hltb_separador_vai_com_a_celula_da_direita(app_qt):
    bloco = modulo.hltb(_jogo(hltb_main=3600 * 10, hltb_completionist=3600 * 30))
    assert [c["rotulo"] for c in bloco["celulas"]] == ["História", "Completista"]
    assert [c["separador"] for c in bloco["celulas"]] == [False, True]
    assert bloco["celulas"][0]["valor"] == "10 h"
    assert bloco["capitulos"] == []


def test_hltb_sem_dados_some_inteiro(app_qt):
    assert modulo.hltb(_jogo()) == {"colunas": ["História", "Extras", "Completista"], "celulas": [], "capitulos": []}
    todas = modulo.hltb(_jogo(hltb_main=3600, hltb_main_extra=7200, hltb_completionist=10800))
    assert [c["separador"] for c in todas["celulas"]] == [False, True, True]


def test_hltb_capitulos_trocam_o_cartao(app_qt):
    bloco = modulo.hltb(
        _jogo(
            hltb_main=3600,
            hltb_chapters=[{"number": 1, "hltb_main": 3600}, {"hltb_main_extra": 7200}],
        )
    )
    assert bloco["celulas"] == []
    assert bloco["capitulos"] == [
        {"rotulo": "Capítulo 1", "valores": ["1 h", "—", "—"]},
        {"rotulo": "Capítulo 2", "valores": ["—", "2 h", "—"]},
    ]


def test_status_so_existe_com_status_definido(app_qt, store):
    # O Big Picture mostra o status como dado: sem status a linha some, nunca "Definir status".
    detalhes = _modelo(store, _jogo(), _jogo("b", status="playing"))
    detalhes.mostrar("a")
    assert detalhes.status == ""
    detalhes.mostrar("b")
    assert detalhes.status == "Jogando"


def test_anotacao_em_jogando_ou_com_texto(app_qt):
    assert modulo.mostra_anotacao(_jogo(status="playing")) is True
    assert modulo.mostra_anotacao(_jogo(notes="fase 3")) is True
    assert modulo.mostra_anotacao(_jogo(notes="  \n")) is False
    assert modulo.mostra_anotacao(_jogo(status="backlog")) is False
    assert modulo.dica_da_anotacao(_jogo()) == "Anotar onde você parou neste jogo"


def test_anotacao_de_zerado_so_leitura(app_qt, store):
    zerado = _jogo(removed=True, status="beaten", notes="final bom")
    vazio = _jogo("b", removed=True, status="beaten")
    assert modulo.mostra_anotacao(zerado) is True
    assert modulo.mostra_anotacao(vazio) is False
    assert modulo.dica_da_anotacao(zerado) == "Ver onde você parou neste jogo"
    detalhes = _modelo(store, zerado)
    detalhes.mostrar("a")
    assert detalhes.anotacaoEditavel is False
    assert detalhes.anotacao == "final bom"


def test_opacidade_do_fundo(app_qt):
    assert modulo.opacidade_do_fundo(0.2, False) == 0.8
    assert modulo.opacidade_do_fundo(0.2, True) == 0.3


def test_opacidade_do_fundo_segue_a_capa(app_qt, store, monkeypatch):
    monkeypatch.setattr(modulo, "_alto_contraste", lambda: False)
    Image.new("RGB", (200, 300), (200, 40, 40)).save(shared.covers_dir / "a.tiff")
    detalhes = _modelo(store, _jogo())
    detalhes.mostrar("a")
    assert _rodar_ate(lambda: detalhes.fundo)
    assert detalhes.opacidadeDoFundo == 1 - desfoque.calcular(shared.covers_dir / "a.tiff").luminancia


def test_mostrar_preenche_as_propriedades(app_qt, store):
    jogo = _jogo(developer="Estúdio", status="playing", has_hltb=None)
    detalhes = _modelo(store, jogo)
    detalhes.mostrar("a")
    assert (detalhes.jogoId, detalhes.nome, detalhes.desenvolvedora) == ("a", "A", "Estúdio")
    assert detalhes.rotuloDoStatus == "Jogando"
    assert detalhes.mostraAnotacao is True
    assert detalhes.temAtualizacao is False
    detalhes.mostrar("inexistente")  # sem jogo: nada muda
    assert detalhes.jogoId == "a"


def test_atualizado_de_thread_chega_ao_qml(app_qt, store):
    jogo = _jogo()
    detalhes = _modelo(store, jogo)
    detalhes.mostrar("a")
    avisos = []
    detalhes.alterado.connect(lambda: avisos.append(1))

    def mudar():
        jogo.name = "Novo nome"
        jogo.update()

    thread = threading.Thread(target=mudar)
    thread.start()
    thread.join()
    assert _rodar_ate(lambda: detalhes.nome == "Novo nome")
    assert avisos


def test_trocar_de_jogo_desliga_o_anterior(app_qt, store):
    a, b = _jogo("a"), _jogo("b")
    detalhes = _modelo(store, a, b)
    detalhes.mostrar("a")
    detalhes.mostrar("b")
    a.name = "Outro"
    a.update()
    assert detalhes.nome == "B"


def test_excluir_emite_sair(app_qt, store):
    jogo = _jogo(removed=True, status="beaten")
    detalhes = _modelo(store, jogo)
    detalhes.mostrar("a")
    saidas = []
    detalhes.sair.connect(lambda: saidas.append(1))
    store.excluir(jogo)
    assert _rodar_ate(lambda: saidas)


def test_excluir_outro_jogo_nao_emite_sair(app_qt, store):
    detalhes = _modelo(store, _jogo("a"))
    detalhes.mostrar("a")
    saidas = []
    detalhes.sair.connect(lambda: saidas.append(1))
    store.jogo_excluido.emit("b")
    _rodar_ate(lambda: False, 0.1)
    assert not saidas


def test_remover_emite_sair(app_qt, store):
    jogo = _jogo()
    detalhes = _modelo(store, jogo)
    detalhes.mostrar("a")
    saidas = []
    detalhes.sair.connect(lambda: saidas.append(1))
    jogo.remove_game()
    assert saidas == [1]


def test_sair_do_zerado_sem_voltar(app_qt, store):
    zerado = _jogo(removed=True, status="beaten")
    detalhes = _modelo(store, zerado)
    detalhes.mostrar("a")
    saidas = []
    detalhes.sair.connect(lambda: saidas.append(1))
    zerado.update()  # continua zerado: a página fica
    assert saidas == []
    zerado.status = "dropped"
    zerado.update()
    assert saidas == [1]


def _logo_em_disco(nome):
    shared.logos_dir.mkdir(parents=True, exist_ok=True)
    caminho = shared.logos_dir / nome
    Image.new("RGBA", (400, 100), "white").save(caminho)
    return caminho


def _fetch_travado(monkeypatch, resultados):
    """`fetch_logo` falso que espera o `Event`; devolve (event, chamadas)."""
    liberar, chamadas = threading.Event(), []

    def falso(jogo):
        chamadas.append(jogo.game_id)
        liberar.wait(5)
        return resultados.get(jogo.game_id)

    monkeypatch.setattr(game_logo, "fetch_logo", falso)
    return liberar, chamadas


def test_logo_em_disco_aparece_sem_busca(app_qt, store, schema):
    schema["sgdb-key"] = "chave"
    caminho = _logo_em_disco("a.png")
    game_logo._write_sidecar("a", "A", "a.png")  # noqa: SLF001
    detalhes = _modelo(store, _jogo())
    detalhes.mostrar("a")
    assert detalhes.logo.startswith("file:///") and "a.png" in detalhes.logo
    assert detalhes.larguraDoLogo == 288  # 400x100 cabe em 72 de altura
    assert caminho.exists()


def test_logo_atrasado_de_outro_jogo_e_descartado(app_qt, store, schema, monkeypatch):
    schema["sgdb-key"] = "chave"
    liberar, chamadas = _fetch_travado(monkeypatch, {"a": _logo_em_disco("a.png")})
    detalhes = _modelo(store, _jogo("a"), _jogo("b"))
    detalhes.mostrar("a")
    detalhes.mostrar("b")
    liberar.set()
    assert _rodar_ate(lambda: not detalhes._buscas_de_logo)  # noqa: SLF001
    assert sorted(chamadas) == ["a", "b"]
    assert detalhes.jogoId == "b"
    assert detalhes.logo == ""


def test_logo_do_mesmo_jogo_revisitado_aparece(app_qt, store, schema, monkeypatch):
    schema["sgdb-key"] = "chave"
    liberar, chamadas = _fetch_travado(monkeypatch, {"a": _logo_em_disco("a.png")})
    detalhes = _modelo(store, _jogo("a"), _jogo("b"))
    detalhes.mostrar("a")
    detalhes.mostrar("b")
    detalhes.mostrar("a")
    liberar.set()
    assert _rodar_ate(lambda: detalhes.logo)
    assert "a.png" in detalhes.logo
    assert chamadas.count("a") == 1  # a busca em andamento não é repetida


def test_busca_que_falha_libera_o_jogo(app_qt, store, schema, monkeypatch):
    schema["sgdb-key"] = "chave"

    def quebra(_jogo):
        raise RuntimeError("falha")

    monkeypatch.setattr(game_logo, "fetch_logo", quebra)
    detalhes = _modelo(store, _jogo())
    detalhes.mostrar("a")
    assert _rodar_ate(lambda: not detalhes._buscas_de_logo)  # noqa: SLF001
    assert detalhes.logo == ""


def test_dlcs_dos_inis_sem_repetir_e_relidos_quando_os_inis_mudam(app_qt, store, tmp_path):
    um, outro = tmp_path / "um" / "steam_emu.ini", tmp_path / "outro" / "codex.ini"
    for caminho, corpo in ((um, b"[DLC]\n10=Primeiro\n20=Segundo\n"), (outro, b"[DLC]\n20=Repetido\n30=Terceiro\n")):
        caminho.parent.mkdir()
        caminho.write_bytes(corpo)
    jogo = _jogo(inis=[str(um)])
    detalhes = _modelo(store, jogo, _jogo("b"))
    detalhes.mostrar("a")
    assert _rodar_ate(lambda: detalhes.dlcs == ["Primeiro", "Segundo"])
    jogo.inis = [str(um), str(outro)]
    jogo.update()
    assert _rodar_ate(lambda: detalhes.dlcs == ["Primeiro", "Segundo", "Terceiro"])
    detalhes.mostrar("b")  # sem .ini: a lista do jogo anterior não fica
    assert detalhes.dlcs == []
    detalhes._dlcs_chegaram("a", (str(um),), ["Atrasado"])  # noqa: SLF001  # resultado de outro jogo
    detalhes.esquecer()
    detalhes._dlcs_chegaram("b", (), ["Depois de fechar"])  # noqa: SLF001
    assert detalhes.dlcs == []


def test_desfoque_sem_capa_usa_placeholder(app_qt, store, tmp_path):
    assert desfoque.calcular(None) is None
    assert desfoque.calcular(tmp_path / "nao-existe.tiff") is None
    detalhes = _modelo(store, _jogo())
    detalhes.mostrar("a")
    assert detalhes.fundo.endswith("library_placeholder_small.svg")
    assert detalhes._luminancia == 0.3  # noqa: SLF001


def test_desfoque_com_capa_serve_o_png(app_qt, store):
    Image.new("RGB", (200, 300), (200, 40, 40)).save(shared.covers_dir / "a.tiff")
    detalhes = _modelo(store, _jogo())
    detalhes.mostrar("a")
    assert _rodar_ate(lambda: detalhes.fundo)
    assert detalhes.fundo.startswith("image://desfoque/a?v=")
    imagem = detalhes.provedor.requestImage("a?v=1", QSize(), QSize())
    assert (imagem.width(), imagem.height()) == (100, 150)
    assert detalhes.provedor.requestImage("b", QSize(), QSize()).isNull()


def _calcular_travado(monkeypatch):
    """`desfoque.calcular` falso que espera o `Event`; devolve (event, chamadas)."""
    liberar, chamadas = threading.Event(), []
    real = desfoque.calcular

    def falso(caminho):
        chamadas.append(caminho)
        liberar.wait(5)
        return real(caminho)

    monkeypatch.setattr(desfoque, "calcular", falso)
    return liberar, chamadas


def test_desfoque_de_outro_jogo_e_descartado(app_qt, store, monkeypatch):
    Image.new("RGB", (200, 300), "red").save(shared.covers_dir / "a.tiff")
    liberar, chamadas = _calcular_travado(monkeypatch)
    detalhes = _modelo(store, _jogo("a"), _jogo("b"))
    detalhes.mostrar("a")
    assert _rodar_ate(lambda: chamadas)
    detalhes.mostrar("b")  # b não tem capa
    entregas = []
    original = detalhes._fundo_chegou  # noqa: SLF001
    monkeypatch.setattr(detalhes, "_fundo_chegou", lambda *a: (entregas.append(a), original(*a)))
    liberar.set()
    assert _rodar_ate(lambda: entregas)  # o resultado de "a" chegou, e foi descartado
    assert detalhes.jogoId == "b"
    assert detalhes.fundo == _FUNDO_SEM_CAPA


def test_desfoque_em_voo_entre_sair_e_mostrar_nao_trava_o_fundo(app_qt, store, monkeypatch):
    Image.new("RGB", (200, 300), "red").save(shared.covers_dir / "a.tiff")
    liberar, chamadas = _calcular_travado(monkeypatch)
    detalhes = _modelo(store, _jogo())
    detalhes.mostrar("a")
    assert _rodar_ate(lambda: chamadas)
    detalhes._excluido("a")  # noqa: SLF001  (o `sair`: o modelo para de seguir o jogo)
    entregas = []
    original = detalhes._fundo_chegou  # noqa: SLF001
    monkeypatch.setattr(detalhes, "_fundo_chegou", lambda *a: (entregas.append(a), original(*a)))
    liberar.set()
    assert _rodar_ate(lambda: entregas)  # chegou sem página: descartado
    assert detalhes.fundo == ""
    detalhes.mostrar("a")
    assert _rodar_ate(lambda: detalhes.fundo)


def test_desfoque_que_falha_ainda_entrega(app_qt, store, monkeypatch):
    Image.new("RGB", (200, 300), "red").save(shared.covers_dir / "a.tiff")

    def quebra(_caminho):
        raise MemoryError

    monkeypatch.setattr(desfoque, "calcular", quebra)
    detalhes = _modelo(store, _jogo())
    entregas = []
    original = detalhes._fundo_chegou  # noqa: SLF001
    monkeypatch.setattr(detalhes, "_fundo_chegou", lambda *a: (entregas.append(a), original(*a)))
    detalhes.mostrar("a")
    assert _rodar_ate(lambda: entregas)
    assert entregas[0][2] is None and detalhes.fundo == _FUNDO_SEM_CAPA


def test_a_new_cover_recomputes_the_blur_for_the_open_page(app_qt, store):
    """Uma capa dada a um jogo com a página aberta refaz o fundo, que ficaria no de reserva para sempre."""
    jogo = _jogo()
    detalhes = _modelo(store, jogo)
    detalhes.mostrar("a")
    assert detalhes.fundo == _FUNDO_SEM_CAPA
    Image.new("RGB", (200, 300), "red").save(shared.covers_dir / "a.tiff")
    jogo.update()
    assert _rodar_ate(lambda: detalhes.fundo.startswith("image://desfoque"))
    assert detalhes.fundo.startswith("image://desfoque/a?v=")


def test_editing_the_cover_refreshes_the_open_details_page(app_qt, store):
    """A capa trocada com a página aberta chega à página (a URL muda e o QML relê o arquivo)."""
    import os  # noqa: PLC0415

    capa = shared.covers_dir / "a.tiff"
    Image.new("RGB", (200, 300), "red").save(capa)
    jogo = _jogo()
    detalhes = _modelo(store, jogo)
    detalhes.mostrar("a")
    assert _rodar_ate(lambda: detalhes.fundo)  # a thread do desfoque não pode estar lendo a capa ao regravá-la
    antes = detalhes.capa
    Image.new("RGB", (200, 300), "blue").save(capa)
    os.utime(capa, ns=(1_000_000_000, 1_000_000_000))
    jogo.update()
    assert detalhes.capa.startswith("file:///") and detalhes.capa != antes


def test_an_unchanged_apply_keeps_the_computed_blur(app_qt, store, monkeypatch):
    """Aplicar sem trocar a capa não refaz o desfoque nem apaga o fundo (a página piscava preta)."""
    Image.new("RGB", (200, 300), "green").save(shared.covers_dir / "a.tiff")
    jogo = _jogo()
    detalhes = _modelo(store, jogo)
    detalhes.mostrar("a")
    assert _rodar_ate(lambda: detalhes.fundo)
    fundo = detalhes.fundo
    calculos = []
    monkeypatch.setattr(desfoque, "calcular", lambda caminho: calculos.append(caminho))
    jogo.name = "Outro nome"
    jogo.update()
    _rodar_ate(lambda: False, 0.2)
    assert calculos == [] and detalhes.fundo == fundo


def test_thread_de_fundo_e_de_logo_nao_seguram_o_modelo(app_qt, store, monkeypatch):
    """Com as threads presas, apagar o modelo o solta; ao soltá-las nada é entregue e nada quebra."""
    Image.new("RGB", (200, 300), "red").save(shared.covers_dir / "a.tiff")
    preso, solto = threading.Event(), threading.Event()
    monkeypatch.setattr(desfoque, "calcular", lambda _c: (preso.set(), solto.wait(5))[1] and None)
    monkeypatch.setattr(game_logo, "logo_lookup_needed", lambda _j: True)
    monkeypatch.setattr(game_logo, "fetch_logo", lambda _j: solto.wait(5) and None)
    detalhes = _modelo(store, _jogo())
    entregas = []
    monkeypatch.setattr(modulo.DetalhesDoJogo, "_fundo_chegou", lambda *a: entregas.append(a))
    monkeypatch.setattr(modulo.DetalhesDoJogo, "_logo_chegou", lambda *a: entregas.append(a))
    detalhes.mostrar("a")
    assert preso.wait(5)
    fraco = weakref.ref(detalhes)
    del detalhes
    gc.collect()
    assert fraco() is None
    solto.set()
    _rodar_ate(lambda: False, 0.3)
    assert entregas == []


def test_uma_atualizacao_um_aviso(app_qt, store):
    detalhes = _modelo(store, _jogo())
    avisos = []
    detalhes.alterado.connect(lambda: avisos.append(1))
    detalhes.mostrar("a")
    assert len(avisos) == 1


def test_depois_do_sair_nao_segue_mais(app_qt, store):
    jogo = _jogo()
    detalhes = _modelo(store, jogo)
    detalhes.mostrar("a")
    saidas = []
    detalhes.sair.connect(lambda: saidas.append(1))
    jogo.remove_game()
    jogo.update()
    jogo.name = "Outro"
    jogo.update()
    assert saidas == [1]
    assert detalhes.nome == "A"


def test_esquecer_descarta_logo_e_desfoque_atrasados(app_qt, store, schema, monkeypatch):
    schema["sgdb-key"] = "chave"
    Image.new("RGB", (200, 300), "red").save(shared.covers_dir / "a.tiff")
    liberar, _chamadas = _fetch_travado(monkeypatch, {"a": _logo_em_disco("a.png")})
    liberar_fundo, chamadas_fundo = _calcular_travado(monkeypatch)
    detalhes = _modelo(store, _jogo())
    detalhes.mostrar("a")
    assert _rodar_ate(lambda: chamadas_fundo)
    detalhes.esquecer()
    liberar.set()
    liberar_fundo.set()
    assert _rodar_ate(lambda: not detalhes._buscas_de_logo)  # noqa: SLF001
    _rodar_ate(lambda: False, 0.3)
    assert detalhes.logo == "" and detalhes.fundo == ""


def test_detalhes_nao_prende_o_jogo(app_qt, store):
    jogo = _jogo()
    detalhes = _modelo(store, jogo)
    detalhes.mostrar("a")
    _rodar_ate(lambda: False, 0.1)
    referencia = weakref.ref(jogo)
    store.games_by_id.clear()
    del jogo
    gc.collect()
    assert referencia() is None
    detalhes._ao_atualizar()  # noqa: SLF001  (o jogo morreu: nada a fazer)


def test_set_loading_avisa_quando_o_estado_muda(app_qt, store):
    jogo = _jogo()
    detalhes = _modelo(store, jogo)
    detalhes.mostrar("a")
    avisos = []
    jogo.atualizado.connect(lambda *_a: avisos.append(1))

    jogo.set_loading(1)
    assert len(avisos) == 1
    assert detalhes.carregando is True
    jogo.set_loading(1)  # 1 -> 2: o estado visível é o mesmo
    assert len(avisos) == 1
    jogo.set_loading(-1)
    assert len(avisos) == 1
    jogo.set_loading(-1)
    assert len(avisos) == 2
    assert detalhes.carregando is False


@pytest.fixture(autouse=True)
def _ganchos_da_pagina_limpos(monkeypatch):
    """Os ganchos da página são globais: cada teste começa sem os de outro e o `monkeypatch` os devolve no fim."""
    from kyron.utils import copias_animadas  # noqa: PLC0415

    monkeypatch.setattr(copias_animadas, "ao_terminar_da_pagina", None)
    monkeypatch.setattr(copias_animadas, "soltar_da_pagina", None)


def _com_copias(game_id="a", grade=True, grande=True):
    """Uma capa animada de verdade em `covers_dir`, com as cópias pedidas já geradas."""
    from kyron.utils import copias_animadas  # noqa: PLC0415

    shared.covers_dir.mkdir(parents=True, exist_ok=True)
    capa = shared.covers_dir / f"{game_id}.webp"
    quadros = [Image.new("RGBA", (8, 12), (tom, 0, 0, 255)) for tom in (0, 90)]
    quadros[0].save(capa, "WEBP", save_all=True, append_images=quadros[1:], duration=[100, 100], loop=0, lossless=True)
    for pedida, tamanho in zip((grade, grande), copias_animadas.tamanhos(), strict=True):
        if pedida:
            assert copias_animadas.gerar(capa, copias_animadas.caminho_para(capa, tamanho), tamanho)
    return capa


def _tamanho_no_nome(indice):
    from kyron.utils import copias_animadas  # noqa: PLC0415

    return "{}x{}".format(*copias_animadas.tamanhos()[indice])


def test_pagina_toca_a_copia_grande(app_qt, store):
    _com_copias()
    detalhes = _modelo(store, _jogo())
    detalhes.mostrar("a")
    assert _tamanho_no_nome(1) in detalhes.capaAnimada


def test_pagina_usa_a_da_grade_sem_a_grande(app_qt, store):
    _com_copias(grande=False)
    detalhes = _modelo(store, _jogo())
    detalhes.mostrar("a")
    assert _tamanho_no_nome(0) in detalhes.capaAnimada


def test_pagina_troca_para_a_copia_grande_quando_ela_fica_pronta(app_qt, store, monkeypatch):
    from kyron.utils import copias_animadas  # noqa: PLC0415

    capa = _com_copias(grande=False)
    jogo = _jogo()
    detalhes = _modelo(store, jogo)
    detalhes.mostrar("a")
    assert _tamanho_no_nome(0) in detalhes.capaAnimada
    monkeypatch.setattr(jogo, "update", lambda: pytest.fail("a página deve ser avisada sem atualizar o jogo"))
    tamanho = copias_animadas.tamanhos()[1]
    assert copias_animadas.gerar(capa, copias_animadas.caminho_para(capa, tamanho), tamanho)

    copias_animadas.ao_terminar_da_pagina("a", "pronta")

    assert _tamanho_no_nome(1) in detalhes.capaAnimada


def test_copia_pronta_nao_refaz_a_linha_com_a_copia_grande(app_qt, store, monkeypatch):
    from kyron.utils import copias_animadas  # noqa: PLC0415

    _com_copias()
    detalhes = _modelo(store, _jogo())
    detalhes.mostrar("a")
    antes = detalhes.capaAnimada
    monkeypatch.setattr(modulo.Linha, "de", classmethod(lambda *_: pytest.fail("a linha não é preciso refazer")))

    copias_animadas.ao_terminar_da_pagina("a", "pronta")

    assert detalhes.capaAnimada == antes
    assert _tamanho_no_nome(1) in antes


def test_copia_de_outro_jogo_nao_muda_a_pagina(app_qt, store):
    from kyron.utils import copias_animadas  # noqa: PLC0415

    capa = _com_copias(grande=False)
    detalhes = _modelo(store, _jogo())
    detalhes.mostrar("a")
    antes = detalhes.capaAnimada
    tamanho = copias_animadas.tamanhos()[1]
    assert copias_animadas.gerar(capa, copias_animadas.caminho_para(capa, tamanho), tamanho)

    copias_animadas.ao_terminar_da_pagina("b", "pronta")

    assert detalhes.capaAnimada == antes


def test_mudar_o_tema_nao_le_o_historico(app_qt, store, monkeypatch):
    lidos = []
    original = modulo.session_log.load
    monkeypatch.setattr(modulo.session_log, "load", lambda game_id: (lidos.append(game_id), original(game_id))[1])
    detalhes = _modelo(store, _jogo(playtime=3600))

    detalhes.mostrar("a")
    assert lidos == ["a"]
    detalhes._tema_mudou()  # noqa: SLF001

    assert lidos == ["a"], "o tema não muda as sessões"


def _capa_de_duas_cores(caminho, esquerda, direita):
    from PIL import Image  # noqa: PLC0415

    imagem = Image.new("RGB", (200, 300), esquerda)
    imagem.paste(direita, (100, 0, 200, 300))
    imagem.save(caminho, "PNG")
    return caminho


def _png(dados):
    from io import BytesIO  # noqa: PLC0415

    from PIL import Image  # noqa: PLC0415

    return Image.open(BytesIO(dados)).convert("RGB")


def test_fundo_vivo_guarda_as_cores_da_capa(tmp_path):
    """O desfoque da página vira uma média cinza; o do Big Picture mantém as manchas de cor da capa."""
    from kyron.utils import desfoque  # noqa: PLC0415

    resultado = desfoque.calcular(_capa_de_duas_cores(tmp_path / "c.png", (180, 30, 30), (30, 30, 180)))
    vivo = _png(resultado.png_vivo)
    esquerda, direita = vivo.getpixel((5, 75)), vivo.getpixel((94, 75))
    assert esquerda[0] > esquerda[2] + 40
    assert direita[2] > direita[0] + 40
    pagina = _png(resultado.png)
    assert abs(pagina.getpixel((5, 75))[0] - pagina.getpixel((94, 75))[0]) < esquerda[0] - direita[0]


def test_fundo_vivo_nao_ofusca_capa_clara(tmp_path):
    from PIL import ImageStat  # noqa: PLC0415

    from kyron.utils import desfoque  # noqa: PLC0415

    resultado = desfoque.calcular(_capa_de_duas_cores(tmp_path / "c.png", (240, 240, 235), (250, 245, 240)))
    assert ImageStat.Stat(_png(resultado.png_vivo).convert("L")).mean[0] <= desfoque.BRILHO_MAXIMO_DO_FUNDO_VIVO + 1


def test_fundo_vivo_nao_clareia_capa_escura(tmp_path):
    from PIL import ImageStat  # noqa: PLC0415

    from kyron.utils import desfoque  # noqa: PLC0415

    resultado = desfoque.calcular(_capa_de_duas_cores(tmp_path / "c.png", (20, 20, 25), (25, 20, 20)))
    assert ImageStat.Stat(_png(resultado.png_vivo).convert("L")).mean[0] < 30


def test_provedor_serve_o_desfoque_e_o_fundo_vivo(app_qt):
    from PIL import Image  # noqa: PLC0415
    from PySide6.QtCore import QSize  # noqa: PLC0415

    from kyron.modelos.detalhes import ProvedorDeDesfoque, url_do_fundo_vivo  # noqa: PLC0415
    from io import BytesIO  # noqa: PLC0415

    def png(cor):
        saida = BytesIO()
        Image.new("RGB", (2, 3), cor).save(saida, "PNG")
        return saida.getvalue()

    provedor = ProvedorDeDesfoque()
    provedor.guardar("jogo/1", png((255, 0, 0)), png((0, 255, 0)))
    assert provedor.requestImage("jogo%2F1?v=1", QSize(), QSize()).pixelColor(0, 0).red() == 255
    id_vivo = url_do_fundo_vivo("jogo/1", 1).removeprefix("image://desfoque/")
    assert provedor.requestImage(id_vivo, QSize(), QSize()).pixelColor(0, 0).green() == 255


# --- PC, PS5 e PS4 na página ------------------------------------------------------------------------


@pytest.fixture
def ps(app_qt, monkeypatch):  # noqa: ARG001
    with app_do_playstation(monkeypatch) as novo:
        novo.pagina = DetalhesDoJogo(novo.store)
        novo.sairam = []
        novo.pagina.sair.connect(lambda: novo.sairam.append(1))
        yield novo
        novo.pagina.esquecer()


def _botoes(pagina):
    return [versao["rotulo"] for versao in pagina.versoes]


def _nas_duas(ps, **do_pc):
    """Elden Ring no PC (10 horas) e no PS5 (1 hora)."""
    pc = ps.pc(**{"playtime": 36000, "last_played": 1_600_000_000, **do_pc})
    ps.sincronizar(_titulo())
    return pc


def test_abre_em_pc_com_tudo_marcado(ps):
    _nas_duas(ps)
    assert ps.pagina.mostrarNaVista("shortcuts_1", "")
    assert _botoes(ps.pagina) == ["PC", "PS5"]
    assert (ps.pagina.versao, ps.pagina.jogoId, ps.pagina.podeAbrir) == ("pc", "shortcuts_1", True)
    assert ps.pagina.idDasConquistas == "shortcuts_1"


def test_escolher_ps5_sair_e_voltar_volta_para_pc(ps):
    _nas_duas(ps)
    ps.pagina.mostrar("shortcuts_1")
    ps.pagina.escolherVersao("ps5")
    assert (ps.pagina.versao, ps.pagina.jogoId, ps.pagina.idDasConquistas) == ("ps5", _ID5, _ID5)
    ps.pagina.esquecer()
    ps.pagina.mostrar("shortcuts_1")
    assert (ps.pagina.versao, ps.pagina.jogoId) == ("pc", "shortcuts_1")


def test_abrir_outro_jogo_volta_para_pc(ps):
    _nas_duas(ps)
    ps.pc(2, nome="Hades")
    ps.sincronizar(_titulo(), _titulo("PPSA09999_00", "Hades"))
    ps.pagina.mostrar("shortcuts_1")
    ps.pagina.escolherVersao("ps5")
    ps.pagina.mostrar("shortcuts_2")  # sem o `esquecer`
    assert (ps.pagina.versao, ps.pagina.jogoId) == ("pc", "shortcuts_2")


def test_escolher_uma_plataforma_que_o_jogo_nao_tem_nao_faz_nada(ps):
    _nas_duas(ps)
    ps.pagina.mostrar("shortcuts_1")
    ps.pagina.escolherVersao("ps4")
    assert ps.pagina.versao == "pc"


def test_vista_ps_abre_no_ps5_sem_botoes(ps):
    _nas_duas(ps)
    assert ps.pagina.mostrarNaVista(_ID5, "ps")
    assert (ps.pagina.versao, ps.pagina.jogoId, ps.pagina.versoes) == ("ps5", _ID5, [])


def test_vista_pc_abre_no_pc_sem_botoes(ps):
    _nas_duas(ps)
    assert ps.pagina.mostrarNaVista("shortcuts_1", "pc")
    assert (ps.pagina.versao, ps.pagina.jogoId, ps.pagina.versoes) == ("pc", "shortcuts_1", [])


def test_vista_ps_num_jogo_so_do_pc_abre_o_do_pc(ps):
    """A anotação pedida ao fim de uma sessão do Big Picture, com a biblioteca filtrada."""
    ps.pc()
    assert ps.pagina.mostrarNaVista("shortcuts_1", "ps")
    assert (ps.pagina.versao, ps.pagina.podeAbrir) == ("pc", True)


@pytest.mark.parametrize("vista", ["", "ps"])
def test_so_ps4_e_ps5_mostra_os_dois_e_comeca_no_ps5(ps, vista):
    ps.sincronizar(_titulo(), _titulo(_PS4, plataforma="ps4", ultima=1_700_000_001))
    ps.pagina.mostrarNaVista(_ID5, vista)
    assert _botoes(ps.pagina) == ["PS5", "PS4"]
    assert ps.pagina.versao == "ps5"
    ps.pagina.escolherVersao("ps4")
    assert (ps.pagina.jogoId, ps.pagina.podeAbrir) == (_ID4, False)


def test_jogo_so_do_pc_sem_botoes(ps):
    ps.pc()
    ps.sincronizar(_titulo(nome="Outro"))
    ps.pagina.mostrar("shortcuts_1")
    assert (ps.pagina.versao, ps.pagina.versoes, ps.pagina.idDasConquistas) == ("pc", [], "shortcuts_1")


def test_ps5_troca_tempo_e_ultima_vez(ps):
    _nas_duas(ps)
    ps.pagina.mostrar("shortcuts_1")
    assert ps.pagina.tempoDeJogo == "Tempo de jogo: 10 horas"
    ultima_no_pc = ps.pagina.jogadoPorUltimo
    ps.pagina.escolherVersao("ps5")
    assert ps.pagina.tempoDeJogo == "Tempo de jogo: 1 hora"
    assert ps.pagina.jogadoPorUltimo not in (ultima_no_pc, "Jogado por último: nunca")
    ps.pagina.escolherVersao("pc")
    assert (ps.pagina.tempoDeJogo, ps.pagina.jogadoPorUltimo) == ("Tempo de jogo: 10 horas", ultima_no_pc)


def test_ps5_nunca_jogado_no_pc_nao_diz_o_do_pc(ps):
    ps.pc(playtime=36000, last_played=1_600_000_000)
    ps.sincronizar(_titulo(segundos=0, ultima=0))
    ps.pagina.mostrar("shortcuts_1")
    ps.pagina.escolherVersao("ps5")
    assert (ps.pagina.tempoDeJogo, ps.pagina.jogadoPorUltimo) == ("", "Jogado por último: nunca")


def test_ps5_esconde_iniciar_tamanho_saves_dlcs_e_atualizacao(ps, tmp_path, monkeypatch):
    lancados = []
    monkeypatch.setattr(Jogo, "launch", lambda jogo, *_a: lancados.append(jogo.game_id))
    arquivo = tmp_path / "steam_emu.ini"
    arquivo.write_text("[DLC]\n1=Expansão\n", encoding="utf-8")
    _nas_duas(ps, install_size=3 * 1024**3, inis=[str(arquivo)], track_updates=True, update_available_ts=5, update_url="https://x")
    ps.pagina.mostrar("shortcuts_1")
    assert _rodar_ate(lambda: ps.pagina.dlcs == ["Expansão"])
    assert ps.pagina.temAtualizacao and ps.pagina.tamanho and ps.pagina.podeAbrir
    ps.pagina.escolherVersao("ps5")
    assert (ps.pagina.podeAbrir, ps.pagina.tamanho, ps.pagina.dlcs, ps.pagina.temAtualizacao) == (False, "", [], False)
    # Uma mudança no jogo do PC não traz nada de volta.
    ps.store.get("shortcuts_1").update()
    girar(0.1)
    assert (ps.pagina.podeAbrir, ps.pagina.tamanho, ps.pagina.dlcs, ps.pagina.temAtualizacao) == (False, "", [], False)
    ps.pagina.escolherVersao("pc")
    assert _rodar_ate(lambda: ps.pagina.dlcs == ["Expansão"])
    assert lancados == []


def test_ps5_tem_a_capa_e_os_textos_do_cartao(ps):
    _nas_duas(ps, description="Do PC", genre="RPG", developer="FromSoftware", hltb_main=3600, hltb_id=1)
    shared.covers_dir.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (20, 30), "red").save(shared.covers_dir / "shortcuts_1.tiff")
    ps.pagina.mostrar("shortcuts_1")
    campos = ("nome", "capa", "descricao", "genero", "desenvolvedora", "hltb")
    no_pc = {campo: getattr(ps.pagina, campo) for campo in campos}
    assert _rodar_ate(lambda: ps.pagina.fundo.startswith("image://desfoque/"))
    fundo = ps.pagina.fundo
    ps.pagina.escolherVersao("ps5")
    assert no_pc["capa"] and {campo: getattr(ps.pagina, campo) for campo in campos} == no_pc
    assert ps.pagina.fundo == fundo


def test_logo_que_chega_com_o_ps5_na_tela_vale(ps, tmp_path):
    """O logo é do jogo, e não da versão: a busca começou no PC."""
    _nas_duas(ps)
    ps.pagina.mostrar("shortcuts_1")
    ps.pagina.escolherVersao("ps5")
    Image.new("RGBA", (300, 80), "red").save(tmp_path / "logo.png")
    ps.pagina._logo_chegou("shortcuts_1", tmp_path / "logo.png")  # noqa: SLF001
    assert ps.pagina.logo


def test_duas_edicoes_no_ps5_um_botao_com_o_tempo_somado(ps):
    ps.pc()
    outra = "PPSA05678_00"
    ps.sincronizar(_titulo(segundos=3600, ultima=1_600_000_000), _titulo(outra, segundos=7200, ultima=1_700_000_000))
    ps.pagina.mostrar("shortcuts_1")
    assert _botoes(ps.pagina) == ["PC", "PS5"]
    ps.pagina.escolherVersao("ps5")
    assert ps.pagina.tempoDeJogo == "Tempo de jogo: 3 horas"
    assert ps.pagina.idDasConquistas == f"playstation_{outra}"  # a jogada por último
    # A outra passa a ser a jogada por último.
    ps.sincronizar(_titulo(segundos=7200, ultima=1_700_000_500), _titulo(outra, segundos=7200, ultima=1_700_000_000))
    assert (ps.pagina.idDasConquistas, ps.pagina.tempoDeJogo) == (_ID5, "Tempo de jogo: 4 horas")


def test_sincronizacao_com_a_pagina_aberta_poe_os_botoes(ps):
    ps.pc()
    ps.sincronizar(_titulo(nome="Outro"))
    ps.pagina.mostrar("shortcuts_1")
    avisos = []
    ps.pagina.versoesMudaram.connect(lambda: avisos.append(1))
    ps.sincronizar(_titulo("PPSA07777_00"))
    assert _botoes(ps.pagina) == ["PC", "PS5"]
    assert (ps.pagina.versao, ps.sairam) == ("pc", [])
    ps.pagina.escolherVersao("ps5")
    assert avisos == [1]  # escolher não refaz os botões: o foco ficaria sem dono


def test_versoes_separadas_com_o_ps5_na_tela(ps):
    _nas_duas(ps, description="Do PC")
    ps.pagina.mostrar("shortcuts_1")
    ps.pagina.escolherVersao("ps5")
    dados.separar([f"ps:111:{_PS5}"])
    versoes.recalcular()
    assert (ps.pagina.versao, ps.pagina.jogoId, ps.pagina.versoes, ps.sairam) == ("ps5", _ID5, [], [])
    assert ps.pagina.descricao == ""  # agora são dois jogos


def test_jogo_do_pc_removido_com_o_ps5_na_tela(ps):
    pc = _nas_duas(ps)
    ps.pagina.mostrar("shortcuts_1")
    ps.pagina.escolherVersao("ps5")
    pc.remove_game()
    girar(0.05)
    assert (ps.pagina.versao, ps.pagina.jogoId, ps.pagina.versoes, ps.sairam) == ("ps5", _ID5, [], [])
    # "Desfazer" traz o botão do PC de volta, sem trocar o que está na tela.
    pc.removed = False
    pc.save()
    pc.update()
    girar(0.05)
    assert (_botoes(ps.pagina), ps.pagina.versao) == (["PC", "PS5"], "ps5")


@pytest.mark.parametrize("grupos_primeiro", [True, False])
def test_jogo_do_pc_desinstalado_pela_importacao_passa_ao_ps5(ps, grupos_primeiro):
    """O `atualizado` da thread do importador chega enfileirado, antes ou depois de os grupos se refazerem."""
    pc = _nas_duas(ps)
    ps.pagina.mostrar("shortcuts_1")

    def importador():
        pc.removed = True
        pc.save()
        pc.update()

    thread = threading.Thread(target=importador)
    thread.start()
    thread.join()
    if grupos_primeiro:
        versoes.recalcular()
        assert versoes.do_jogo("shortcuts_1") == ()
    girar(0.1)
    assert (ps.pagina.versao, ps.pagina.jogoId, ps.pagina.versoes, ps.sairam) == ("ps5", _ID5, [], [])


@pytest.mark.parametrize("grupos_primeiro", [True, False])
def test_jogo_do_pc_excluido_da_store_passa_ao_ps5(ps, grupos_primeiro):
    pc = _nas_duas(ps)
    ps.pagina.mostrar("shortcuts_1")
    pc.removed, pc.status = True, "beaten"
    ps.store.excluir(pc)
    if grupos_primeiro:
        versoes.recalcular()
    girar(0.1)
    assert (ps.pagina.versao, ps.sairam) == ("ps5", [])


def _capa(game_id, cor="red"):
    shared.covers_dir.mkdir(parents=True, exist_ok=True)
    caminho = shared.covers_dir / f"{game_id}.tiff"
    Image.new("RGB", (20, 30), cor).save(caminho)
    return caminho


def test_jogo_do_pc_sem_capa_usa_a_do_playstation(ps):
    pc = _nas_duas(ps)
    ps.pagina.mostrar("shortcuts_1")
    assert ps.modelo.linha(0).capa == ps.pagina.capa == ""
    # A capa do PS5 chega depois, com o PC na tela.
    _capa(_ID5)
    ps.ps().update()
    assert f"{_ID5}.tiff" in ps.modelo.linha(0).capa
    assert ps.pagina.capa == ps.modelo.linha(0).capa
    assert _rodar_ate(lambda: ps.pagina.fundo.startswith("image://desfoque/"))
    # A do PC vale mais.
    _capa("shortcuts_1", "blue")
    pc.update()
    assert "shortcuts_1.tiff" in ps.modelo.linha(0).capa
    assert ps.pagina.capa == ps.modelo.linha(0).capa


@pytest.fixture
def animada(ps, monkeypatch):
    """O PC sem capa, com a animada do PS5; `pedidas` guarda o que foi ao `preparar`."""
    from kyron.utils import copias_animadas  # noqa: PLC0415

    ps.pedidas = []
    monkeypatch.setattr(copias_animadas, "preparar", ps.pedidas.extend)
    monkeypatch.setattr(copias_animadas, "ao_terminar_copia", None)
    ps.pc_ = _nas_duas(ps)
    ps.animada = shared.covers_dir / f"{_ID5}.webp"
    quadros = [Image.new("RGB", (60, 90), cor) for cor in ("red", "blue")]
    quadros[0].save(ps.animada, save_all=True, append_images=quadros[1:], duration=100)
    ps.pc_.update()  # a linha da grade passa a ter a capa
    return ps


def _copiar(origem):
    from kyron.utils import copias_animadas  # noqa: PLC0415

    for tamanho in copias_animadas.tamanhos():
        assert copias_animadas.gerar(origem, copias_animadas.caminho_para(origem, tamanho), tamanho)


def test_copia_da_capa_animada_emprestada_e_do_dono(animada):
    """Trocar a capa do PS5 descarta a cópia pelo id dele: com o do PC, a tarefa "Capas animadas" esperaria para sempre."""
    from kyron.utils import copias_animadas  # noqa: PLC0415

    animada.modelo.ativar_copias()
    assert animada.pedidas == [(_ID5, animada.animada)]
    animada.pc_.update()
    assert animada.pedidas == [(_ID5, animada.animada)] * 2

    # E a grade e a página, que mostram o do PC, a recebem.
    animada.pagina.mostrar("shortcuts_1")
    assert animada.pagina.capaAnimada == animada.modelo.linha(0).capa_animada == ""
    _copiar(animada.animada)
    copias_animadas.ao_terminar_copia(_ID5, "pronta")
    copias_animadas.ao_terminar_da_pagina(_ID5, "pronta")
    assert _ID5 in animada.modelo.linha(0).capa_animada
    assert _ID5 in animada.pagina.capaAnimada


def test_copia_emprestada_que_nao_saiu_nao_e_pedida_de_novo(animada):
    from kyron.utils import copias_animadas  # noqa: PLC0415

    animada.modelo.ativar_copias()
    copias_animadas.ao_terminar_copia(_ID5, "falhou")
    animada.pc_.update()
    assert len(animada.pedidas) == 1


def test_copia_do_ps5_que_falha_nao_condena_a_capa_do_pc(animada):
    from kyron.utils import copias_animadas  # noqa: PLC0415

    propria = shared.covers_dir / "shortcuts_1.webp"
    propria.write_bytes(animada.animada.read_bytes())
    animada.pc_.update()
    animada.modelo.ativar_copias()
    copias_animadas.ao_terminar_copia(_ID5, "falhou")
    animada.pedidas.clear()
    animada.pc_.update()
    assert animada.pedidas == [("shortcuts_1", propria)]


def test_miniatura_da_capa_emprestada_e_a_do_dono(ps, monkeypatch):
    """Com o id do jogo do PC, a miniatura ficaria velha quando ele ganhasse ou perdesse a própria capa."""
    from kyron.utils import miniaturas  # noqa: PLC0415

    ps.modelo._copias_ativas = True  # noqa: SLF001
    pedidas = []
    monkeypatch.setattr(miniaturas, "preparar", pedidas.extend)
    _nas_duas(ps)
    capa = _capa(_ID5)
    ps.ps().update()
    assert pedidas[-1] == (_ID5, capa)
