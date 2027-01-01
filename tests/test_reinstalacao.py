# test_reinstalacao.py
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""Um jogo que sai da biblioteca não perde nada, e volta com tudo: pelo mesmo atalho, pelo appID ou pelo nome."""

import json
import os
import time

import pytest

from kyron import shared
from kyron.carga import carregar_jogos_do_disco
from kyron.conquistas import historico
from kyron.conquistas.formatos import Desbloqueio
from kyron.importer import shortcuts_source
from kyron.jogo import Jogo
from kyron.playstation import dados
from kyron.store import store as modulo_da_store
from kyron.store.managers import async_manager, file_manager
from kyron.utils import restauracao, session_log, troca_de_id
from kyron.utils.ligacao_zerado import ligar_zerado
from tests.apoio_acervo import Preso, acervo  # noqa: F401  (fixture)


def _com_historia(acervo, nome, appid=10):  # noqa: F811
    acervo.atalho(nome, appid)
    acervo.importar()
    jogo = acervo.jogo(nome)
    jogo.playtime, jogo.notes, jogo.rating = 36000, "capítulo 7", 5
    jogo.save()
    session_log.record(jogo.game_id, 3600, end=1_700_000_000)
    historico.registrar(jogo.game_id, [Desbloqueio("A", 5)], fonte=f"steam:{appid}")
    (shared.covers_dir / f"{jogo.game_id}.gif").write_bytes(b"capa")
    (shared.logos_dir / f"{jogo.game_id}.png").write_bytes(b"logo")
    (shared.logos_dir / f"{jogo.game_id}.json").write_text(
        json.dumps({"name": nome, "file": f"{jogo.game_id}.png", "locked": True}), encoding="utf-8"
    )
    (shared.wallpapers_dir / f"{jogo.game_id}.jpg").write_bytes(b"parede")
    (shared.wallpapers_dir / f"{jogo.game_id}.json").write_text(
        json.dumps({"name": nome, "file": f"{jogo.game_id}.jpg", "locked": True}), encoding="utf-8"
    )
    shared.fitas_dir.mkdir(exist_ok=True)
    (shared.fitas_dir / f"{jogo.game_id}.json").write_text("{}", encoding="utf-8")
    acervo.gravar_tudo()
    return jogo


def _conferir_tudo(acervo, jogo, sobrou=""):  # noqa: F811
    """Cada coisa do jogo está sob o id de agora, e nada ficou sob ``sobrou``."""
    acervo.gravar_tudo()
    id_ = jogo.game_id
    no_disco = acervo.no_disco(id_)
    assert (no_disco["playtime"], no_disco["notes"], no_disco["rating"]) == (36000, "capítulo 7", 5)
    assert no_disco["removed"] is False and no_disco["incorporado"] is None
    assert [s["seconds"] for s in session_log.load(id_)] == [3600]
    assert historico.ler(id_) == {"A": 5}
    assert (shared.covers_dir / f"{id_}.gif").read_bytes() == b"capa"
    assert (shared.logos_dir / f"{id_}.png").read_bytes() == b"logo"
    assert json.loads((shared.logos_dir / f"{id_}.json").read_text("utf-8"))["file"] == f"{id_}.png"
    assert (shared.wallpapers_dir / f"{id_}.jpg").read_bytes() == b"parede"
    assert json.loads((shared.wallpapers_dir / f"{id_}.json").read_text("utf-8"))["file"] == f"{id_}.jpg"
    assert (shared.fitas_dir / f"{id_}.json").is_file()
    if sobrou:
        sobras = [p for p in shared.app_dir.rglob(f"{sobrou}*") if p.is_file()]
        assert sobras == []


# -- Ausência ------------------------------------------------------------------------------------------------------


def test_desinstalado_e_reinstalado_volta_com_tudo(acervo):  # noqa: F811
    jogo = _com_historia(acervo, "Jogo A")
    (acervo.pasta / "Jogo A.url").unlink()
    acervo.importar()
    assert jogo.removed and jogo.ausente and jogo.em_removidos
    acervo.atalho("Jogo A", 10, 2000)
    acervo.importar()
    assert acervo.jogo("Jogo A") is jogo and not jogo.removed and not jogo.ausente
    _conferir_tudo(acervo, jogo)


def test_desinstalado_e_reinstalado_depois_de_fechar_o_app(acervo):  # noqa: F811
    _com_historia(acervo, "Jogo A")
    (acervo.pasta / "Jogo A.url").unlink()
    acervo.importar()
    acervo.reabrir()
    acervo.atalho("Jogo A", 10, 2000)
    acervo.importar()
    _conferir_tudo(acervo, acervo.jogo("Jogo A"))


def test_o_ausente_volta_com_o_mesmo_atalho(acervo):  # noqa: F811
    atalho = acervo.atalho("Jogo A", 10)
    acervo.importar()
    guardado = atalho.rename(acervo.pasta.parent / "fora.url")
    acervo.importar()
    assert acervo.jogo("Jogo A").removed
    guardado.rename(atalho)
    acervo.importar()
    assert not acervo.jogo("Jogo A").removed


def test_desligar_e_religar_as_subpastas_devolve_os_jogos(acervo, schema):  # noqa: F811
    acervo.atalho("sub/Jogo A", 10)
    acervo.importar()
    schema["shortcuts-recursive"] = False
    acervo.importar()
    assert acervo.jogo("Jogo A").removed
    schema["shortcuts-recursive"] = True
    acervo.importar()
    assert not acervo.jogo("Jogo A").removed


def test_zerado_ausente_volta_para_a_biblioteca_e_o_reinstalado_segue_zerado(acervo):  # noqa: F811
    atalho = acervo.atalho("Jogo A", 10)
    acervo.importar()
    jogo = acervo.jogo("Jogo A")
    jogo.status = "beaten"
    guardado = atalho.rename(acervo.pasta.parent / "fora.url")
    acervo.importar()
    assert jogo.zerado
    guardado.rename(atalho)  # o mesmo atalho: só não tinha sido visto
    acervo.importar()
    assert not jogo.removed
    atalho.unlink()
    acervo.importar()
    acervo.atalho("Jogo A", 10, 3000)  # reinstalado: continua em Jogos Zerados até a pessoa desmarcar
    acervo.importar()
    acervo.importar()
    assert jogo.zerado


@pytest.mark.parametrize("preso", [True, False])
def test_atalho_presente_e_ilegivel_nao_e_ausencia(acervo, preso):  # noqa: F811
    atalho = acervo.atalho("Jogo A", 10)
    acervo.importar()
    if preso:
        with Preso(atalho):
            acervo.importar()
    else:
        atalho.write_text("isto não é um atalho", encoding="utf-8")
        acervo.importar()
    assert not acervo.jogo("Jogo A").removed


def test_subpasta_que_nao_abre_nao_e_ausencia(acervo, monkeypatch):  # noqa: F811
    from kyron.importer import shortcuts_source  # noqa: PLC0415

    acervo.atalho("sub/Jogo A", 10)
    acervo.atalho("Jogo B", 20)
    acervo.importar()
    real = shortcuts_source.os.walk

    def walk(raiz, onerror=None):
        for pasta, pastas, arquivos in real(raiz, onerror=onerror):
            if pasta.endswith("sub"):
                onerror(PermissionError(13, "negado", pasta))
                continue
            yield pasta, pastas, arquivos

    monkeypatch.setattr(shortcuts_source.os, "walk", walk)
    acervo.importar()
    assert not acervo.jogo("Jogo A").removed and not acervo.jogo("Jogo B").removed


def test_pasta_que_some_no_meio_da_varredura_nao_tira_ninguem(acervo, monkeypatch):  # noqa: F811
    from kyron.importer import shortcuts_source  # noqa: PLC0415

    acervo.atalho("Jogo A", 10)
    acervo.importar()
    monkeypatch.setattr(shortcuts_source.ShortcutsSource, "is_available", True)
    shared.schema["shortcuts-location"] = str(acervo.pasta / "nao existe")
    dialogos = []
    acervo.app.dialogoPedido.connect(lambda *args: dialogos.append(args[0]))
    acervo.importar()
    assert not acervo.jogo("Jogo A").removed
    assert dialogos == ["Não foi possível ler a pasta de atalhos"]


# -- Sumiço em massa -------------------------------------------------------------------------------------------------


def _pasta_vazia(acervo, quantos):  # noqa: F811
    for n in range(quantos):
        acervo.atalho(f"Jogo {n}", 10 + n)
    acervo.importar()
    vazia = acervo.pasta.parent / "vazia"
    vazia.mkdir()
    shared.schema["shortcuts-location"] = str(vazia)
    acervo.importar()


def test_sumico_em_massa_pergunta_e_manter_deixa_tudo(acervo):  # noqa: F811
    _pasta_vazia(acervo, 5)
    assert acervo.perguntas == [
        (
            "Atalhos não encontrados",
            "Não foram encontrados os atalhos de 5 jogos. Deseja removê-los da biblioteca?\n"
            "Você poderá restaurá-los depois em Preferências > Importação.",
            "Remover",
            "Manter na biblioteca",
            False,
        )
    ]
    assert not any(jogo.removed for jogo in acervo.store)
    acervo.app.confirmacaoRespondida(False)
    assert not any(jogo.removed for jogo in acervo.store)
    acervo.importar()
    assert len(acervo.perguntas) == 2, "seguem sumidos: pergunta de novo"


def test_sumico_em_massa_remover_tira_todos_e_desfazer_devolve(acervo):  # noqa: F811
    _pasta_vazia(acervo, 6)
    acervo.app.confirmacaoRespondida(True)
    assert all(jogo.ausente and jogo.em_removidos for jogo in acervo.store)
    shared.schema["shortcuts-location"] = str(acervo.pasta)
    acervo.importar()
    assert not any(jogo.removed for jogo in acervo.store)


def test_quatro_jogos_ou_a_menor_parte_saem_sem_pergunta(acervo):  # noqa: F811
    for n in range(12):
        acervo.atalho(f"Jogo {n}", 10 + n)
    acervo.importar()
    for n in range(6):  # a metade, e não mais da metade
        (acervo.pasta / f"Jogo {n}.url").unlink()
    acervo.importar()
    assert acervo.perguntas == []
    assert sum(jogo.removed for jogo in acervo.store) == 6


# -- Remover à mão ---------------------------------------------------------------------------------------------------


def test_removido_pela_pessoa_so_volta_com_atalho_mais_novo(acervo):  # noqa: F811
    jogo = _com_historia(acervo, "Jogo A")
    jogo.remove_game()
    acervo.importar()
    acervo.reabrir()
    acervo.importar()
    jogo = acervo.jogo("Jogo A")
    assert jogo.removed and not jogo.ausente
    acervo.atalho("Jogo A", 10, 2000)
    acervo.importar()
    assert not jogo.removed
    _conferir_tudo(acervo, jogo)


def test_registro_sem_a_marca_conta_como_removido_pela_pessoa(acervo):  # noqa: F811
    acervo.atalho("Jogo A", 10)
    acervo.importar()
    id_ = acervo.jogo("Jogo A").game_id
    antigo = acervo.no_disco(id_) | {"removed": True}
    for campo in ("ausente", "removido_em", "zerado_removido", "excluido", "incorporado"):
        del antigo[campo]
    acervo.registro(id_).write_text(json.dumps(antigo), encoding="utf-8")
    acervo.reabrir()
    acervo.importar()
    jogo = acervo.jogo("Jogo A")
    assert jogo.removed and jogo.em_removidos


@pytest.mark.parametrize("quem", ["pessoa", "ausencia"])
def test_reinstalado_de_outra_loja_volta_pelo_nome(acervo, quem):  # noqa: F811
    """O alvo é outro, e o arquivo também: só o nome diz que é o mesmo jogo."""
    jogo = _com_historia(acervo, "Jogo A")
    antigo = jogo.game_id
    if quem == "pessoa":
        jogo.remove_game()
    (acervo.pasta / "Jogo A.url").unlink()
    acervo.importar()
    novo = acervo.pasta / "sub" / "Jogo A.url"
    novo.parent.mkdir()
    novo.write_text("[InternetShortcut]\nURL=com.epicgames.launcher://apps/abc?action=launch\n", encoding="utf-8")
    acervo.importar()
    assert acervo.jogo("Jogo A") is jogo and not jogo.removed
    assert jogo.game_id != antigo and "epicgames" in jogo.executable
    _conferir_tudo(acervo, jogo, sobrou=antigo)


def test_reinstalado_com_outro_nome_volta_pelo_appid(acervo):  # noqa: F811
    jogo = _com_historia(acervo, "Jogo A")
    jogo.steam_appid = "10"
    (acervo.pasta / "Jogo A.url").unlink()
    acervo.importar()
    atalho = acervo.atalho("Outro Nome", 10, 2000)
    atalho.write_text("[InternetShortcut]\nURL=steam://run/10\n", encoding="utf-8")
    acervo.importar()
    assert acervo.jogo("Jogo A") is jogo and not jogo.removed
    assert len(acervo.store) == 1


def test_dois_candidatos_nao_adivinha(acervo):  # noqa: F811
    for n in (1, 2):
        acervo.store.add_game(
            Jogo({"source": "shortcuts", "game_id": f"shortcuts_v{n}", "name": "Jogo A", "executable": "x",
                  "removed": True, "ausente": True, "playtime": 60 * n}), {"skip_save": True},
        )  # fmt: skip
    acervo.atalho("Jogo A", 10)
    acervo.importar()
    vivos = [jogo for jogo in acervo.store if not jogo.removed]
    assert [jogo.playtime for jogo in vivos] == [0]
    assert len(acervo.store) == 3


def test_mesmo_nome_com_outro_appid_e_outro_jogo(acervo):  # noqa: F811
    acervo.store.add_game(
        Jogo({"source": "shortcuts", "game_id": "shortcuts_v1", "name": "Jogo A", "executable": "x", "removed": True,
              "ausente": True, "steam_appid": "99"}), {"skip_save": True},
    )  # fmt: skip
    acervo.atalho("Jogo A", 10)
    acervo.importar()
    assert acervo.store.get("shortcuts_v1").removed
    assert len(acervo.store) == 2


def test_x_no_nome_nao_e_dez(acervo):  # noqa: F811
    acervo.store.add_game(
        Jogo({"source": "shortcuts", "game_id": "shortcuts_v1", "name": "Mega Man X", "executable": "x", "removed": True,
              "ausente": True}), {"skip_save": True},
    )  # fmt: skip
    acervo.atalho("Mega Man 10", 10)
    acervo.importar()
    assert acervo.store.get("shortcuts_v1").removed
    assert len(acervo.store) == 2


def test_appid_que_so_chega_depois_junta_o_removido(store, monkeypatch):
    """O atalho de um executável não diz o appID: ele chega com os dados da Steam."""
    monkeypatch.setattr(shared, "import_time", 5_000)
    removido = Jogo({"source": "shortcuts", "game_id": "shortcuts_v", "name": "Nome velho", "executable": "x", "removed": True,
                     "ausente": True, "steam_appid": "10", "playtime": 600, "notes": "aqui", "process_executable": "a.exe"})  # fmt: skip
    novo = Jogo({"source": "shortcuts", "game_id": "shortcuts_n", "name": "Nome novo", "executable": "y", "added": 5_000,
                 "shortcut_path": "C:\\n.lnk", "steam_appid": "10"})  # fmt: skip
    for jogo in (removido, novo):
        store.add_game(jogo, {"skip_save": True}, run_pipeline=False)
    assert ligar_zerado(novo) is True
    assert store.get("shortcuts_v") is None
    assert (novo.playtime, novo.notes, novo.process_executable) == (600, "aqui", "a.exe")


def test_jogo_antigo_da_biblioteca_nao_absorve_um_removido(store):
    removido = Jogo({"source": "shortcuts", "game_id": "shortcuts_v", "name": "A", "executable": "x", "removed": True,
                     "ausente": True, "steam_appid": "10", "playtime": 600})  # fmt: skip
    antigo = Jogo({"source": "shortcuts", "game_id": "shortcuts_n", "name": "B", "executable": "y", "added": 1,
                   "shortcut_path": "C:\\n.lnk", "steam_appid": "10"})  # fmt: skip
    for jogo in (removido, antigo):
        store.add_game(jogo, {"skip_save": True}, run_pipeline=False)
    assert ligar_zerado(antigo) is False
    assert store.get("shortcuts_v") is removido


# -- A troca de id -----------------------------------------------------------------------------------------------------


def test_registro_velho_preso_nao_deixa_dois_jogos(acervo):  # noqa: F811
    jogo = _com_historia(acervo, "Jogo A")
    antigo = jogo.game_id
    acervo.atalho("Jogo A", 20, 2000)  # o launcher reapontou o atalho: id novo, pelo mesmo arquivo
    with Preso(acervo.registro(antigo)):
        acervo.importar()
    assert jogo.game_id != antigo
    acervo.reabrir()
    assert [j.game_id for j in acervo.store] == [jogo.game_id]
    jogo = acervo.jogo("Jogo A")
    acervo.importar()
    jogo.save()
    _conferir_tudo(acervo, jogo, sobrou=antigo)


def test_capa_presa_vai_por_copia_e_a_velha_sai_depois(acervo):  # noqa: F811
    jogo = _com_historia(acervo, "Jogo A")
    antigo = jogo.game_id
    capa = shared.covers_dir / f"{antigo}.gif"
    acervo.atalho("Jogo A", 20, 2000)
    with capa.open("rb"):  # a tela com o arquivo aberto: dá para ler, e não para mover
        acervo.importar()
        assert (shared.covers_dir / f"{jogo.game_id}.gif").read_bytes() == b"capa"
        assert acervo.registro(antigo).exists()
    acervo.importar()
    _conferir_tudo(acervo, jogo, sobrou=antigo)


def test_queda_entre_gravar_e_apagar_termina_na_abertura(acervo, monkeypatch):  # noqa: F811
    """O processo morre logo depois de gravar o registro novo, antes de mover qualquer coisa."""
    jogo = _com_historia(acervo, "Jogo A")
    antigo = jogo.game_id
    with monkeypatch.context() as queda, pytest.raises(KeyboardInterrupt):
        queda.setattr(troca_de_id, "levar_arquivos", lambda *_args, **_kwargs: (_ for _ in ()).throw(KeyboardInterrupt))
        modulo_da_store._migrate_game_files(antigo, "shortcuts_novo")  # noqa: SLF001
    assert acervo.registro(antigo).exists() and acervo.registro("shortcuts_novo").exists()
    acervo.reabrir()
    assert [j.game_id for j in acervo.store] == ["shortcuts_novo"]
    acervo.jogo("Jogo A").save()
    _conferir_tudo(acervo, acervo.jogo("Jogo A"), sobrou=antigo)


def test_marca_de_troca_nao_apaga_outro_jogo(acervo, write_record):  # noqa: F811
    """O id do registro velho já é de outro jogo, ou a marca veio escrita por alguém: nada é apagado."""
    write_record("shortcuts_alheio", executable="x", added=7, playtime=500)
    write_record("shortcuts_a", executable="x", added=1, incorporado=["shortcuts_alheio", 6])
    write_record("shortcuts_b", executable="x", added=1, incorporado=["..\\fora", 1])
    write_record("shortcuts_c", executable="x", added=1, incorporado=["shortcuts_c", 1])
    acervo.reabrir()
    assert {j.game_id for j in acervo.store} == {"shortcuts_alheio", "shortcuts_a", "shortcuts_b", "shortcuts_c"}
    assert acervo.no_disco("shortcuts_alheio")["playtime"] == 500


def test_sessoes_presas_nao_somem_e_passam_na_abertura(acervo):  # noqa: F811
    jogo = _com_historia(acervo, "Jogo A")
    antigo = jogo.game_id
    acervo.atalho("Jogo A", 20, 2000)
    with (shared.app_dir / "sessions.jsonl").open("rb"):  # dá para ler, e não para trocar
        acervo.importar()
    assert [s["game_id"] for s in session_log.load()] == [antigo]
    acervo.reabrir()
    acervo.jogo("Jogo A").save()
    _conferir_tudo(acervo, acervo.jogo("Jogo A"), sobrou=antigo)


def test_mescla_manual_acompanha_a_troca_de_id(acervo):  # noqa: F811
    jogo = _com_historia(acervo, "Jogo A")
    antigo = jogo.game_id
    dados.mesclar(["ps:1:PPSA1_00"], f"pc:{antigo}")
    dados.mesclar([f"pc:{antigo}"], "pc:imported_9")
    acervo.atalho("Jogo A", 20, 2000)
    acervo.importar()
    assert dados.mesclas() == {"ps:1:PPSA1_00": f"pc:{jogo.game_id}", f"pc:{jogo.game_id}": "pc:imported_9"}


def test_atalho_de_um_jogo_vivo_com_o_id_de_um_removido(acervo):  # noqa: F811
    """O removido guarda o id do atalho, e o atalho foi apontado para outro jogo: o id passa, e o removido segue guardado."""
    removido = _com_historia(acervo, "Jogo A")
    id_do_atalho = removido.game_id
    removido.remove_game()
    vivo = Jogo({"source": "shortcuts", "game_id": "shortcuts_vivo", "name": "Outro", "executable": "x", "playtime": 60})
    acervo.store.add_game(vivo, {"skip_save": True})
    acervo.store.apontar_atalho(vivo, str(acervo.pasta / "Jogo A.url"))
    acervo.importar()
    assert acervo.store.get(id_do_atalho) is vivo and not vivo.removed and vivo.playtime == 60
    assert removido.em_removidos and removido.shortcut_path == ""
    removido.restaurar()
    removido.save()
    _conferir_tudo(acervo, removido)


# -- Ligação de zerado e mescla de dados -------------------------------------------------------------------------------


def _zerado_e_vivo(store):
    zerado = Jogo({"source": "imported", "game_id": "imported_1", "name": "A", "executable": "", "removed": True,
                   "status": "beaten", "steam_appid": "10", "playtime": 600})  # fmt: skip
    vivo = Jogo({"source": "shortcuts", "game_id": "shortcuts_n", "name": "A", "executable": "y", "steam_appid": "10", "playtime": 60})
    for jogo in (zerado, vivo):
        store.add_game(jogo, {"skip_save": True}, run_pipeline=False)
        assert store.gravar(jogo)
    return zerado, vivo


def test_ligacao_que_nao_grava_nao_apaga_o_zerado(store, monkeypatch):
    zerado, vivo = _zerado_e_vivo(store)

    def cheio(*_args, **_kwargs):
        raise OSError(28, "disco cheio")

    monkeypatch.setattr(modulo_da_store, "gravar_atomico", cheio)
    assert ligar_zerado(vivo) is False
    assert store.get("imported_1") is zerado and troca_de_id.registro("imported_1").exists()
    assert vivo.playtime == 60


def test_ligacao_que_nao_copia_a_capa_nao_apaga_o_zerado(store, monkeypatch):
    from kyron.utils import ligacao_zerado  # noqa: PLC0415

    zerado, vivo = _zerado_e_vivo(store)
    capa = shared.covers_dir / "imported_1.tiff"
    capa.write_bytes(b"escolhida")
    monkeypatch.setattr(ligacao_zerado, "save_cover", lambda *_args: (_ for _ in ()).throw(PermissionError("presa")))
    assert ligar_zerado(vivo) is False
    assert store.get("imported_1") is zerado and capa.exists() and vivo.playtime == 60


def test_ligacao_grava_o_total_antes_de_apagar(store, monkeypatch):
    _zerado, vivo = _zerado_e_vivo(store)
    no_disco = []
    real = store.cleanup_game

    def espiar(jogo, **kwargs):
        no_disco.append(json.loads(troca_de_id.registro(vivo.game_id).read_text("utf-8"))["playtime"])
        return real(jogo, **kwargs)

    monkeypatch.setattr(store, "cleanup_game", espiar)
    assert ligar_zerado(vivo) is True
    assert no_disco == [660]
    assert not troca_de_id.registro("imported_1").exists()


def test_queda_no_meio_da_ligacao_nao_conta_o_tempo_duas_vezes(acervo, monkeypatch):  # noqa: F811
    _zerado, vivo = _zerado_e_vivo(acervo.store)
    with monkeypatch.context() as queda, pytest.raises(KeyboardInterrupt):
        queda.setattr(troca_de_id, "levar_historico", lambda *_args: (_ for _ in ()).throw(KeyboardInterrupt))
        ligar_zerado(vivo)
    acervo.reabrir()
    [jogo] = list(acervo.store)
    assert (jogo.game_id, jogo.playtime) == ("shortcuts_n", 660)
    assert not acervo.registro("imported_1").exists()


def _segurar_a_fila():
    """Um pedido lento na frente: os seguintes esperam na fila enquanto o teste anda."""
    async_manager.rodar_na_gravacao(time.sleep, 0.3)


def test_pedido_velho_na_fila_nao_recria_o_registro(acervo):  # noqa: F811
    jogo = _com_historia(acervo, "Jogo A")
    antigo = jogo.game_id
    _segurar_a_fila()
    jogo.save()  # ainda com o id velho
    acervo.store._adotar(jogo, Jogo({"source": "shortcuts", "game_id": "shortcuts_novo", "name": "Jogo A", "executable": "y"}))  # noqa: SLF001
    acervo.gravar_tudo()
    assert not acervo.registro(antigo).exists() and acervo.no_disco("shortcuts_novo")["playtime"] == 36000
    _segurar_a_fila()
    jogo.remove_game()
    assert acervo.store.excluir(jogo)
    acervo.gravar_tudo()
    assert not acervo.registro("shortcuts_novo").exists()


def test_ligacao_confirma_o_disco_com_um_pedido_velho_na_fila(acervo, monkeypatch):  # noqa: F811
    zerado, vivo = _zerado_e_vivo(acervo.store)
    _segurar_a_fila()
    vivo.save()
    zerado.save()
    # A queda vem depois de gravar, antes de apagar: o que está no disco já tem a soma e a marca.
    with monkeypatch.context() as queda, pytest.raises(KeyboardInterrupt):
        queda.setattr(acervo.store, "cleanup_game", lambda *_args, **_kwargs: (_ for _ in ()).throw(KeyboardInterrupt))
        ligar_zerado(vivo)
    acervo.gravar_tudo()
    assert acervo.no_disco("shortcuts_n")["playtime"] == 660
    acervo.reabrir()
    assert [(j.game_id, j.playtime) for j in acervo.store] == [("shortcuts_n", 660)]


def test_queda_no_meio_do_excluir_deixa_o_jogo_na_lista(acervo, monkeypatch):  # noqa: F811
    jogo = _com_historia(acervo, "Jogo A")
    jogo.remove_game()
    with monkeypatch.context() as queda, pytest.raises(KeyboardInterrupt):
        queda.setattr(session_log, "apagar_jogo", lambda _id: (_ for _ in ()).throw(KeyboardInterrupt))
        acervo.store.excluir(jogo)
    acervo.reabrir()
    assert acervo.jogo("Jogo A").em_removidos


# -- Excluir -------------------------------------------------------------------------------------------------------------


def test_excluir_apaga_tudo_do_jogo(acervo):  # noqa: F811
    jogo = _com_historia(acervo, "Jogo A")
    dados.mesclar(["ps:1:PPSA1_00"], f"pc:{jogo.game_id}")
    jogo.remove_game()  # a gravação ainda pode estar na fila
    assert acervo.store.excluir(jogo) is True
    acervo.gravar_tudo()
    assert [p for p in shared.app_dir.rglob(f"{jogo.game_id}*") if p.is_file()] == []
    assert session_log.load() == [] and dados.mesclas() == {}


def test_excluir_com_o_registro_preso_mantem_o_jogo_na_lista(acervo):  # noqa: F811
    jogo = _com_historia(acervo, "Jogo A")
    jogo.remove_game()
    acervo.gravar_tudo()
    with Preso(acervo.registro(jogo.game_id)):
        assert acervo.store.excluir(jogo) is False
    assert acervo.store.get(jogo.game_id) is jogo and jogo.em_removidos


def test_capa_presa_nao_para_a_importacao(acervo):  # noqa: F811
    acervo.atalho("Jogo A", 10)
    acervo.importar()
    a = acervo.jogo("Jogo A")
    a.removed = True
    capa = shared.covers_dir / f"{a.game_id}.tiff"
    capa.write_bytes(b"x")
    acervo.atalho("Jogo A", 10, 2000)
    acervo.atalho("Jogo B", 20, 2000)
    with Preso(capa):
        acervo.importar()
    assert not a.removed and acervo.jogo("Jogo B")


def test_um_jogo_que_falha_nao_para_os_outros(acervo, monkeypatch):  # noqa: F811
    acervo.atalho("Jogo A", 10)
    acervo.atalho("Jogo B", 20)
    real = acervo.store.add_game

    def falhar(game, additional_data, run_pipeline=True):
        if game.name == "Jogo A":
            raise PermissionError("preso")
        return real(game, additional_data, run_pipeline)

    monkeypatch.setattr(acervo.store, "add_game", falhar)
    acervo.importar()
    assert [j.name for j in acervo.store] == ["Jogo B"]


# -- Nada é apagado, nem herdado, por engano -----------------------------------------------------------------------------


@pytest.mark.parametrize("preso", ["capa", "sessoes", "conquistas"])
def test_excluir_com_algo_preso_mantem_o_jogo_na_lista_e_depois_apaga_tudo(acervo, preso):  # noqa: F811
    jogo = _com_historia(acervo, "Jogo A")
    jogo.remove_game()
    acervo.gravar_tudo()
    id_ = jogo.game_id
    arquivo = {
        "capa": shared.covers_dir / f"{id_}.gif", "sessoes": shared.app_dir / "sessions.jsonl", "conquistas": historico.caminho(id_),
    }[preso]  # fmt: skip
    with Preso(arquivo):
        assert acervo.store.excluir(jogo) is False
    assert jogo.em_removidos and acervo.store.get(id_) is jogo and acervo.registro(id_).exists()
    assert acervo.store.excluir(jogo) is True
    acervo.importar()
    novo = acervo.store.get(id_)
    assert novo is not jogo and (novo.playtime, novo.notes, novo.get_cover_path()) == (0, "", None)
    assert session_log.load(id_) == [] and not historico.ler(id_)


def test_excluido_do_playstation_ja_esta_no_disco_quando_a_exclusao_acaba(acervo, monkeypatch):  # noqa: F811
    jogo = Jogo({"source": "playstation", "game_id": "playstation_X", "name": "Jogo", "executable": "", "playtime": 5})
    acervo.store.add_game(jogo, {}, run_pipeline=False)
    jogo.remove_game()
    acervo.gravar_tudo()
    monkeypatch.setattr(jogo, "save", lambda: None)  # o app cai antes de a fila andar
    assert acervo.store.excluir(jogo)
    acervo.reabrir()
    lido = acervo.store.get("playstation_X")
    assert lido.removed and lido.excluido and not lido.em_removidos


def _disco_cheio(monkeypatch):
    def cheio(*_args, **_kwargs):
        raise OSError(28, "disco cheio")

    real = modulo_da_store.gravar_atomico
    for modulo in (modulo_da_store, file_manager):
        monkeypatch.setattr(modulo, "gravar_atomico", cheio)
    return lambda: [monkeypatch.setattr(modulo, "gravar_atomico", real) for modulo in (modulo_da_store, file_manager)]


@pytest.mark.parametrize("importacoes", [1, 2])
def test_disco_cheio_na_troca_de_id_deixa_o_jogo_inteiro_no_disco(acervo, monkeypatch, importacoes):  # noqa: F811
    velho = _com_historia(acervo, "Jogo A").game_id
    esvaziar = _disco_cheio(monkeypatch)
    acervo.atalho("Jogo A", 11)
    for _vez in range(importacoes):
        acervo.importar()
    assert acervo.jogo("Jogo A").game_id != velho
    esvaziar()
    # O app cai sem ter gravado o registro novo.
    acervo.store.clear()
    carregar_jogos_do_disco(acervo.store)
    jogo = acervo.jogo("Jogo A")
    assert jogo.game_id == velho
    _conferir_tudo(acervo, jogo)


def test_id_com_troca_inacabada_nao_e_dado_a_outro_jogo(acervo):  # noqa: F811
    """Os jogos de uma importação têm o mesmo `added`: a marca da troca do removido valeria para o que ficasse com o id."""
    acervo.atalho("Jogo A", 10)
    acervo.atalho("Jogo B", 20)
    acervo.importar()
    removido, vivo = acervo.jogo("Jogo A"), acervo.jogo("Jogo B")
    assert removido.added == vivo.added
    vivo.playtime = 777
    vivo.save()
    removido.remove_game()
    acervo.gravar_tudo()
    (acervo.pasta / "Jogo A.url").unlink()
    acervo.atalho("Jogo B", 10, mtime=3000)
    with Preso(acervo.registro(removido.game_id)):
        acervo.importar()
        assert not vivo.removed
    acervo.reabrir()
    acervo.importar()
    acervo.reabrir()
    assert sorted((jogo.name, jogo.removed, jogo.playtime) for jogo in acervo.store) == [("Jogo A", True, 0), ("Jogo B", False, 777)]


# -- Reinstalado sem uma importação no meio --------------------------------------------------------------------------------


def _da_epic(acervo, nome, mtime=5000):  # noqa: F811
    caminho = acervo.pasta / f"{nome}.url"
    caminho.write_text("[InternetShortcut]\nURL=com.epicgames.launcher://apps/x\n", encoding="utf-8")
    os.utime(caminho, (mtime, mtime))
    return caminho


def test_reinstalado_sem_importacao_no_meio_assume_o_registro(acervo):  # noqa: F811
    jogo = _com_historia(acervo, "Jogo A")
    velho = jogo.game_id
    (acervo.pasta / "Jogo A.url").unlink()
    novo = _da_epic(acervo, "Jogo A (Epic)")
    acervo.importar()
    assert list(acervo.store) == [jogo] and jogo.game_id != velho and jogo.shortcut_path == str(novo)
    _conferir_tudo(acervo, jogo, sobrou=velho)


def test_atalho_que_ainda_existe_nunca_e_candidato(acervo):  # noqa: F811
    jogo = _com_historia(acervo, "Jogo A")
    _da_epic(acervo, "Jogo A (Epic)")
    acervo.importar()
    assert len(acervo.store) == 2 and not jogo.removed and jogo.playtime == 36000


def test_atalho_renomeado_nao_perde_o_registro_para_o_de_mesmo_nome(acervo):  # noqa: F811
    """O atalho novo vem antes, na varredura, do arquivo renomeado do jogo."""
    jogo = _com_historia(acervo, "Jogo A")
    (acervo.pasta / "Jogo A.url").rename(acervo.pasta / "Z renomeado.url")
    _da_epic(acervo, "Jogo A (Epic)")
    id_ = jogo.game_id
    acervo.importar()
    assert len(acervo.store) == 2 and jogo.game_id == id_ and jogo.shortcut_path.endswith("Z renomeado.url")


def test_removido_e_ausente_de_mesmo_nome_sao_dois_candidatos(acervo):  # noqa: F811
    ausente = _com_historia(acervo, "Jogo A")
    acervo.store.add_game(
        Jogo({"source": "shortcuts", "game_id": "shortcuts_r", "name": "Jogo A", "executable": "x", "removed": True}), {}
    )
    (acervo.pasta / "Jogo A.url").unlink()
    _da_epic(acervo, "Jogo A (Epic)")
    acervo.importar()
    assert len(acervo.store) == 3 and ausente.ausente and ausente.playtime == 36000


@pytest.mark.parametrize("falha", ["subpasta", "varredura"])
def test_varredura_incompleta_nao_tem_ausente_para_assumir(acervo, monkeypatch, falha):  # noqa: F811
    jogo = _com_historia(acervo, "Jogo A")
    id_ = jogo.game_id
    (acervo.pasta / "Jogo A.url").unlink()
    _da_epic(acervo, "Jogo A (Epic)")
    if falha == "subpasta":
        real = shortcuts_source._varrer  # noqa: SLF001

        def varrer(raiz, sem_leitura):
            sem_leitura.append(str(raiz / "outra"))
            return real(raiz, sem_leitura)

        monkeypatch.setattr(shortcuts_source, "_varrer", varrer)
    else:
        (acervo.pasta / "Quebrado.lnk").write_bytes(b"?")
        monkeypatch.setattr(shortcuts_source, "resolve_lnk_targets", lambda _caminhos: {})
    acervo.importar()
    assert len(acervo.store) == 2 and acervo.store.get(id_) is jogo


def test_assumido_nao_conta_no_sumico_em_massa(acervo):  # noqa: F811
    for n in range(5):
        acervo.atalho(f"Jogo {'ABCDE'[n]}", 10 + n)
    acervo.importar()
    for n in range(5):
        (acervo.pasta / f"Jogo {'ABCDE'[n]}.url").unlink()
    _da_epic(acervo, "Jogo A (Epic)")
    acervo.importar()
    assert acervo.perguntas == [] and sum(jogo.removed for jogo in acervo.store) == 4


def test_appid_que_chega_depois_junta_o_ausente_desta_varredura(store):
    shared.import_time = 500
    velho = Jogo({"source": "shortcuts", "game_id": "shortcuts_v", "name": "Nome", "executable": "x", "steam_appid": "10",
                  "shortcut_path": "C:\\nao\\existe.url", "playtime": 70})  # fmt: skip
    novo = Jogo({"source": "shortcuts", "game_id": "shortcuts_n", "name": "Outro", "executable": "y", "steam_appid": "10",
                 "shortcut_path": "C:\\nao\\novo.url", "added": 500})  # fmt: skip
    for jogo in (velho, novo):
        store.add_game(jogo, {}, run_pipeline=False)
    assert ligar_zerado(novo) is False
    store.sumiu = lambda jogo: jogo is velho
    assert ligar_zerado(novo) is True
    assert list(store) == [novo] and novo.playtime == 70


# -- O sumiço em massa, com a pergunta aberta ------------------------------------------------------------------------------


def test_segunda_importacao_nao_empilha_outra_pergunta(acervo):  # noqa: F811
    _pasta_vazia(acervo, 5)
    acervo.importar()
    assert len(acervo.perguntas) == 1
    acervo.app.confirmacaoRespondida(False)
    acervo.importar()
    assert len(acervo.perguntas) == 2


def test_remover_confere_de_novo_os_atalhos(acervo):  # noqa: F811
    _pasta_vazia(acervo, 6)
    acervo.pasta = acervo.pasta.parent / "vazia"
    acervo.atalho("Jogo 0", 10)
    for jogo in acervo.store:
        jogo.shortcut_path = str(acervo.pasta / f"{jogo.name}.url")
    acervo.app.confirmacaoRespondida(True)
    assert sorted(jogo.name for jogo in acervo.store if jogo.removed) == [f"Jogo {n}" for n in range(1, 6)]


def test_remover_com_a_pasta_ilegivel_nao_tira_ninguem(acervo):  # noqa: F811
    _pasta_vazia(acervo, 5)
    (acervo.pasta.parent / "vazia").rmdir()
    acervo.app.confirmacaoRespondida(True)
    assert not any(jogo.removed for jogo in acervo.store)


# -- O lado preterido num conflito -------------------------------------------------------------------------------------------


@pytest.mark.parametrize("decisao", ["backup", "este_pc"])
def test_preterido_fica_em_jogos_removidos_com_tudo_e_nao_atrapalha(acervo, decisao):  # noqa: F811
    guardado = _com_historia(acervo, "Jogo A")
    (acervo.pasta / "Jogo A.url").unlink()
    acervo.importar()
    atalho = _da_epic(acervo, "Novo")
    acervo.importar()
    novo = acervo.jogo("Novo")
    novo.playtime, novo.name = 999, "Jogo A"
    novo.status = "beaten" if decisao == "backup" else ""  # preterido, não vai para Jogos Zerados
    novo.save()
    (shared.covers_dir / f"{novo.game_id}.gif").write_bytes(b"capa do novo")
    session_log.record(novo.game_id, 60, end=1_700_000_500)
    id_do_atalho = novo.game_id
    assert guardado.removed and not novo.removed

    assert restauracao.decidir(guardado, atalho, novo, decisao) is True
    if decisao == "backup":
        guardado.restaurar()
        acervo.store.apontar_atalho(guardado, str(atalho))
    acervo.importar()
    acervo.reabrir()
    acervo.importar()
    [mantido] = [jogo for jogo in acervo.store if not jogo.removed]
    [preterido] = [jogo for jogo in acervo.store if jogo.removed]
    assert mantido.game_id == id_do_atalho and preterido.em_removidos and not preterido.zerado
    tempos = {"backup": (36000, 999), "este_pc": (999, 36000)}[decisao]
    assert (mantido.playtime, preterido.playtime) == tempos
    capas = {36000: b"capa", 999: b"capa do novo"}
    sessoes = {36000: [3600], 999: [60]}
    for jogo in (mantido, preterido):
        assert jogo.get_cover_path().read_bytes() == capas[jogo.playtime]
        assert [s["seconds"] for s in session_log.load(jogo.game_id)] == sessoes[jogo.playtime]

    # Reinstalado depois, volta o que a pessoa escolheu, sem dúvida entre os dois.
    atalho.unlink()
    acervo.importar()
    acervo.atalho("Jogo A (GOG)", 77, mtime=9000)
    acervo.importar()
    assert not mantido.removed and preterido.removed and len(acervo.store) == 2


def test_preterido_restaurado_volta_a_biblioteca(store):
    jogo = Jogo({"source": "shortcuts", "game_id": "shortcuts_a", "name": "A", "executable": "x", "status": "beaten"})
    store.add_game(jogo, {}, run_pipeline=False)
    assert store.preterir(jogo) is True
    assert jogo.em_removidos and not jogo.zerado
    jogo.restaurar()
    assert not jogo.removed and not jogo.preterido


def test_preterir_que_nao_grava_deixa_como_estava(store, monkeypatch):
    jogo = Jogo({"source": "shortcuts", "game_id": "shortcuts_a", "name": "A", "executable": "x", "shortcut_path": "C:\\a.url"})
    store.add_game(jogo, {}, run_pipeline=False)
    monkeypatch.setattr(store, "gravar", lambda _jogo: False)
    assert store.preterir(jogo) is False
    assert not jogo.removed and not jogo.preterido and jogo.shortcut_path == "C:\\a.url"
