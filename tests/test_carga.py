# test_carga.py
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""A carga da biblioteca do disco (`carga`)."""

import json
import threading
from types import SimpleNamespace

import pytest

from kyron import app as app_modulo
from kyron import carga, shared
from kyron.carga import carregar_jogos_do_disco, sanitize_game_fields
from kyron.jogo import Jogo
from tests.apoio_acervo import Preso, acervo  # noqa: F401  (fixture)


class _StoreDeMentira:
    """Só o `add_game` que a carga chama."""

    def __init__(self) -> None:
        self.recebidos: list[tuple[Jogo, dict]] = []

    def add_game(self, game, additional_data, run_pipeline=True):
        self.recebidos.append((game, additional_data))


def _gravar(app_dirs, nome: str, conteudo) -> None:
    texto = conteudo if isinstance(conteudo, str) else json.dumps(conteudo)
    (app_dirs.games / nome).write_text(texto, encoding="utf-8")


def _ficha(game_id: str, **campos) -> dict:
    return {
        "game_id": game_id,
        "source": "shortcuts",
        "name": game_id,
        "executable": "x.exe",
        **campos,
    }


def test_json_quebrado_e_pulado_e_os_outros_carregam(app_dirs):
    _gravar(app_dirs, "shortcuts_a.json", _ficha("shortcuts_a"))
    _gravar(app_dirs, "quebrado.json", "{ isto não é json")
    _gravar(app_dirs, "shortcuts_b.json", _ficha("shortcuts_b"))
    _gravar(app_dirs, "shortcuts_c.json.abc123.tmp", _ficha("shortcuts_c"))
    store = _StoreDeMentira()

    assert carregar_jogos_do_disco(store) == 2

    ids = sorted(jogo.game_id for jogo, _ in store.recebidos)
    assert ids == ["shortcuts_a", "shortcuts_b"]
    assert all(isinstance(jogo, Jogo) for jogo, _ in store.recebidos)
    assert all(dados == {"skip_save": True} for _, dados in store.recebidos)


def test_ficha_malformada_e_pulada(app_dirs):
    sem_id = _ficha("x")
    del sem_id["game_id"]
    _gravar(app_dirs, "sem_id.json", sem_id)
    _gravar(app_dirs, "fora.json", _ficha("..\\fora"))
    _gravar(app_dirs, "lista.json", [1, 2])
    _gravar(app_dirs, "shortcuts_e.json", _ficha("shortcuts_e", executable=""))
    _gravar(app_dirs, "shortcuts_t.json", _ficha("shortcuts_t", executable="", removed=True))
    store = _StoreDeMentira()

    assert carregar_jogos_do_disco(store) == 1
    assert [jogo.game_id for jogo, _ in store.recebidos] == ["shortcuts_t"]


def test_registro_com_game_id_de_caminho_nao_e_carregado(app_dirs):
    # O game_id vira nome de arquivo (capa, logo, exclusão): só o formato que o app gera é carregado.
    barra = chr(92)
    _gravar(app_dirs, "imported_1.json", _ficha("imported_1"))
    _gravar(app_dirs, "fuga.json", _ficha(f"..{barra}..{barra}Documents{barra}x"))
    _gravar(app_dirs, "absoluto.json", _ficha(f"C:{barra}x"))
    _gravar(app_dirs, "barra.json", _ficha("a/b"))
    store = _StoreDeMentira()

    assert carregar_jogos_do_disco(store) == 1
    assert [jogo.game_id for jogo, _ in store.recebidos] == ["imported_1"]


def test_campo_de_tipo_errado_e_saneado(app_dirs):
    _gravar(
        app_dirs,
        "shortcuts_s.json",
        _ficha("shortcuts_s", playtime="5h", removed="false", notes=5, rating=4),
    )
    store = _StoreDeMentira()

    carregar_jogos_do_disco(store)

    (jogo, _), = store.recebidos
    assert jogo.playtime == 0
    assert jogo.removed is False
    assert jogo.notes == ""
    assert jogo.rating == 4


def test_falha_no_add_game_custa_so_aquele_jogo(app_dirs):
    _gravar(app_dirs, "shortcuts_a.json", _ficha("shortcuts_a"))
    _gravar(app_dirs, "shortcuts_b.json", _ficha("shortcuts_b"))

    class Exigente(_StoreDeMentira):
        def add_game(self, game, additional_data, run_pipeline=True):
            if game.game_id == "shortcuts_a":
                raise RuntimeError("ruim")
            super().add_game(game, additional_data)

    store = Exigente()
    assert carregar_jogos_do_disco(store) == 1
    assert [jogo.game_id for jogo, _ in store.recebidos] == ["shortcuts_b"]


def test_sem_pasta_de_jogos_nao_carrega_nada(app_dirs, monkeypatch):
    monkeypatch.setattr(shared, "games_dir", app_dirs.root / "nao_existe")
    assert carregar_jogos_do_disco(_StoreDeMentira()) == 0


def test_wrong_typed_numeric_fields_are_dropped_on_load():
    """`"playtime": "5h"` num registro
 editado à mão passava e estourava
    TypeError na tela de detalhes e na ordenação. Cai o campo, não o jogo."""
    data = {
        "name": "Probe",
        "playtime": "5h",
        "metacritic": "bom",
        "install_size": 1024,
        "hltb_main": None,
    }
    cleaned = sanitize_game_fields(data, "probe.json")

    assert "playtime" not in cleaned
    assert "metacritic" not in cleaned
    assert cleaned["install_size"] == 1024
    assert cleaned["hltb_main"] is None
    assert cleaned["name"] == "Probe"


def test_campo_conquistas_de_tipo_errado_cai_no_saneador():
    """`"conquistas": "false"` (texto) mantinha o recurso ligado e `null`
    o desligava; o campo precisa passar pelo saneador como os outros booleanos."""
    for ruim in ("false", None, 0, "sim"):
        limpo = sanitize_game_fields({"name": "Probe", "conquistas": ruim}, "p.json")
        assert "conquistas" not in limpo, ruim

    assert sanitize_game_fields({"conquistas": False}, "p.json")["conquistas"] is False
    assert sanitize_game_fields({"conquistas": True}, "p.json")["conquistas"] is True


def test_campo_do_aviso_dos_saves_de_tipo_errado_cai_no_saneador():
    """Um texto qualquer em `saves_local_desconhecido_avisado` contaria como "já avisado"."""
    for ruim in ("false", None, 0, "sim"):
        limpo = sanitize_game_fields({"saves_local_desconhecido_avisado": ruim}, "p.json")
        assert "saves_local_desconhecido_avisado" not in limpo, ruim

    assert sanitize_game_fields({"saves_local_desconhecido_avisado": True}, "p.json") == {
        "saves_local_desconhecido_avisado": True
    }


def test_campo_do_backup_desligado_persiste_e_tipo_errado_cai_no_saneador(app_dirs):
    from kyron.store.managers import async_manager  # noqa: PLC0415
    from kyron.store.managers.file_manager import FileManager  # noqa: PLC0415

    dados = {"source": "shortcuts", "game_id": "shortcuts_d", "name": "D", "executable": "x", "added": 0}
    jogo = Jogo({**dados, "backup_dos_saves_desligado": True})
    FileManager().main(jogo, {})
    async_manager.esperar_gravacoes()
    gravado = json.loads((shared.games_dir / "shortcuts_d.json").read_text(encoding="utf-8"))
    assert gravado["backup_dos_saves_desligado"] is True
    assert Jogo({**dados, **gravado}).backup_dos_saves_desligado is True
    assert Jogo(dados).backup_dos_saves_desligado is False

    for ruim in ("false", None, 0, "sim"):
        assert "backup_dos_saves_desligado" not in sanitize_game_fields(
            {"backup_dos_saves_desligado": ruim}, "p.json"
        ), ruim


def test_file_manager_grava_exatamente_as_chaves_da_ficha(app_dirs):
    from kyron.jogo import PERSISTED_ATTRS  # noqa: PLC0415
    from kyron.store.managers import async_manager  # noqa: PLC0415
    from kyron.store.managers.file_manager import FileManager  # noqa: PLC0415

    jogo = Jogo(_ficha("shortcuts_f"))
    FileManager().main(jogo, {})
    async_manager.esperar_gravacoes()
    texto = (shared.games_dir / "shortcuts_f.json").read_text(encoding="utf-8")

    assert set(json.loads(texto)) == set(PERSISTED_ATTRS)
    assert texto.startswith('{\n    "added": 0,')  # indent=4, sort_keys


def test_appid_manual_de_tipo_errado_cai_no_saneador():
    for ruim in ("false", None, 0, "sim"):
        assert "appid_manual" not in sanitize_game_fields({"appid_manual": ruim}, "p.json"), ruim
    assert sanitize_game_fields({"appid_manual": True}, "p.json") == {"appid_manual": True}


def test_carga_aceita_playstation_sem_executavel(app_dirs):
    _gravar(app_dirs, "playstation_PPSA01234_00.json", _ficha("playstation_PPSA01234_00", source="playstation", executable="", plataforma="ps5"))
    store = _StoreDeMentira()

    assert carregar_jogos_do_disco(store) == 1
    assert store.recebidos[0][0].plataforma == "ps5"


def test_carga_ainda_recusa_outra_fonte_sem_executavel(app_dirs):
    _gravar(app_dirs, "imported_1.json", _ficha("imported_1", source="imported", executable=""))
    _gravar(app_dirs, "shortcuts_b.json", _ficha("shortcuts_b", executable=""))
    store = _StoreDeMentira()

    assert carregar_jogos_do_disco(store) == 0


# -- O que não pôde ser lido -------------------------------------------------------------------------------------------


def test_registro_fora_do_utf8_nao_impede_a_abertura(app_dirs, store):
    _gravar(app_dirs, "imported_1.json", _ficha("imported_1"))
    ruim = json.dumps(_ficha("imported_2", notes="Fase é"), ensure_ascii=False).encode("cp1252")
    (app_dirs.games / "imported_2.json").write_bytes(ruim)
    assert carregar_jogos_do_disco(store) == 1
    assert store.estragados == 1
    assert (app_dirs.games / "imported_2.json.corrompido").read_bytes() == ruim
    assert store.proximo_id_importado() == "imported_3"


def test_registro_preso_nao_empresta_o_id_nem_sai_do_lugar(app_dirs, store):
    _gravar(app_dirs, "imported_1.json", _ficha("imported_1"))
    _gravar(app_dirs, "imported_2.json", _ficha("imported_2", playtime=36000))
    with Preso(app_dirs.games / "imported_2.json"):
        assert carregar_jogos_do_disco(store) == 1
    assert store.proximo_id_importado() == "imported_3"
    assert store.nao_lidos == {"imported_2"} and store.estragados == 0


def test_registro_preso_na_abertura_volta_na_importacao(acervo):  # noqa: F811
    acervo.atalho("Jogo A", 10)
    acervo.importar()
    jogo = acervo.jogo("Jogo A")
    jogo.playtime = 36000
    jogo.save()
    acervo.gravar_tudo()
    with Preso(acervo.registro(jogo.game_id)):  # só durante a carga
        acervo.reabrir()
    assert len(acervo.store) == 0
    acervo.importar()
    assert acervo.jogo("Jogo A").playtime == 36000
    assert acervo.no_disco(jogo.game_id)["playtime"] == 36000


@pytest.mark.parametrize("o_que", ["registro", "troca"])
def test_sem_importacao_a_abertura_tenta_de_novo_depois(acervo, monkeypatch, o_que):  # noqa: F811
    acervo.atalho("Jogo A", 10)
    acervo.importar()
    velho = acervo.jogo("Jogo A").game_id
    acervo.gravar_tudo()
    if o_que == "registro":
        with Preso(acervo.registro(velho)):
            acervo.reabrir()
    else:
        (shared.covers_dir / f"{velho}.gif").write_bytes(b"capa")
        acervo.atalho("Jogo A", 11)
        with Preso(shared.covers_dir / f"{velho}.gif"):
            acervo.importar()
            acervo.reabrir()
        assert acervo.registro(velho).exists()
    shared.schema["auto-import"] = False
    importou, threads, real = [], [], carga.reler_os_que_faltaram
    monkeypatch.setattr(carga, "reler_os_que_faltaram", lambda store: threads.append(threading.current_thread()) or real(store))
    monkeypatch.setattr(app_modulo, "_ESPERA_DA_RETOMADA_MS", 50)
    app_modulo._importar_na_abertura(SimpleNamespace(importar=lambda **_kw: importou.append(1)), None)  # noqa: SLF001
    assert threads == [], "fora do caminho da abertura"
    acervo.esperar(lambda: threads and not acervo.store.nao_lidos and not any(jogo.incorporado for jogo in acervo.store))
    acervo.gravar_tudo()
    jogo = acervo.jogo("Jogo A")
    assert threads[0] is not threading.main_thread() and importou == [] and len(acervo.store) == 1
    assert (jogo.game_id == velho) is (o_que == "registro")
    assert acervo.registro(velho).exists() is (o_que == "registro")


def test_registro_em_releitura_continua_protegido(acervo, monkeypatch):  # noqa: F811
    acervo.atalho("Jogo A", 10)
    acervo.importar()
    id_ = acervo.jogo("Jogo A").game_id
    with Preso(acervo.registro(id_)):
        acervo.reabrir()
    real, protegido = carga._ler_jogo, []  # noqa: SLF001

    def ler(*args, **kwargs):
        protegido.append(id_ in acervo.store.nao_lidos)
        return real(*args, **kwargs)

    monkeypatch.setattr(carga, "_ler_jogo", ler)
    assert carga.reler_os_que_faltaram(acervo.store) == 1
    assert protegido == [True] and acervo.store.nao_lidos == set()


def test_registro_que_segue_preso_nao_ganha_outro_por_cima(acervo):  # noqa: F811
    acervo.atalho("Jogo A", 10)
    acervo.importar()
    id_ = acervo.jogo("Jogo A").game_id
    with Preso(acervo.registro(id_)):
        acervo.reabrir()
        acervo.importar()
        assert len(acervo.store) == 0
    acervo.importar()
    assert acervo.jogo("Jogo A").game_id == id_


def test_registro_de_versao_mais_nova_nao_e_coberto(acervo):  # noqa: F811
    acervo.atalho("Jogo A", 10)
    acervo.importar()
    id_ = acervo.jogo("Jogo A").game_id
    acervo.gravar_tudo()
    acervo.registro(id_).write_text(json.dumps(acervo.no_disco(id_) | {"version": 9.9, "playtime": 36000}), encoding="utf-8")
    acervo.reabrir()
    acervo.importar()
    assert acervo.no_disco(id_)["playtime"] == 36000


def test_copia_do_registro_na_pasta_nao_mexe_no_original(app_dirs, store):
    _gravar(app_dirs, "shortcuts_a - Copia.json", _ficha("shortcuts_a", removed=True, shortcut_mtime=100))
    _gravar(app_dirs, "shortcuts_a.json", _ficha("shortcuts_a", shortcut_mtime=200, playtime=36000))
    assert carregar_jogos_do_disco(store) == 1
    assert store["shortcuts_a"].playtime == 36000 and not store["shortcuts_a"].removed
    assert (app_dirs.games / "shortcuts_a.json").exists()


@pytest.mark.parametrize("valor", ["Infinity", "NaN", "1e300", "-1e12"])
def test_data_absurda_no_registro_e_ignorada(app_dirs, store, valor):
    texto = json.dumps(_ficha("imported_1", last_played=0)).replace('"last_played": 0', f'"last_played": {valor}')
    _gravar(app_dirs, "imported_1.json", texto)
    carregar_jogos_do_disco(store)
    assert store["imported_1"].last_played == 0


def test_pasta_que_nega_a_leitura_nao_prende_a_abertura(app_dirs, store, monkeypatch):
    from pathlib import Path  # noqa: PLC0415

    from kyron.utils import gravar_atomico  # noqa: PLC0415

    for n in range(1, 31):
        _gravar(app_dirs, f"imported_{n}.json", _ficha(f"imported_{n}"))
    esperas = []
    monkeypatch.setattr(gravar_atomico.time, "sleep", esperas.append)
    with monkeypatch.context() as negada:
        negada.setattr(Path, "open", lambda *_args, **_kwargs: (_ for _ in ()).throw(PermissionError(13, "negado")))
        assert carregar_jogos_do_disco(store) == 0
    assert len(esperas) == 3 * 4, "só os três primeiros insistem"
    assert store.nao_lidos == {f"imported_{n}" for n in range(1, 31)} and store.estragados == 0
    assert len(list(app_dirs.games.glob("*.json"))) == 30
    assert store.proximo_id_importado() == "imported_31"


def test_capa_manual_de_tipo_errado_cai_no_saneador():
    assert "capa_manual" not in sanitize_game_fields({"game_id": "g", "capa_manual": "sim"}, "g.json")
