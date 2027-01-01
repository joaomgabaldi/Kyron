# test_edicao.py
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""A regra da edição (`kyron.edicao`), sem tela: validar e aplicar o formulário."""

import subprocess
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

from kyron import shared
from kyron.store.managers import async_manager
from tests.apoio_edicao import aplicar, girar, jogo, stub_sgdb


@pytest.fixture
def edicao():
    from kyron import edicao  # noqa: PLC0415

    return edicao


@pytest.fixture
def sgdb(store):
    return stub_sgdb(store)


@pytest.fixture
def aplicativo(monkeypatch):
    """O `shared.aplicativo` com a fila de avisos de verdade e um verificador falso."""
    from kyron.modelos.avisos import FilaDeAvisos  # noqa: PLC0415

    verificacoes = []
    dialogos = []
    paginas = []
    app = SimpleNamespace(
        avisos=FilaDeAvisos(),
        verificador_de_atualizacoes=SimpleNamespace(check_async=lambda: verificacoes.append(1)),
        pedir_dialogo=lambda titulo, corpo, itens, ao_fechar, preferencias=None: (
            dialogos.append((titulo, corpo)),
            paginas.append(preferencias),
        ),
        verificacoes=verificacoes,
        dialogos=dialogos,
        paginas=paginas,
    )
    monkeypatch.setattr(shared, "aplicativo", app, raising=False)
    return app


def _aplicar(edicao, game, **mudancas):
    """Abre o formulário do jogo, muda o que o teste pede e aplica, como o Aplicar."""
    form = edicao.Formulario.do_jogo(game)
    appid_inicial = form.appid
    for nome, valor in mudancas.items():
        setattr(form, nome, valor)
    assert edicao.validar(form, game) is None
    return aplicar(form, game, appid_inicial)


def _buscar(form, appid, **dados):
    """Como a busca na Steam: ela também preenche o campo do AppID."""
    form.appid = appid
    form.buscado = {"steam_appid": appid, **dados}


# region Validações


def test_ordem_das_validacoes(edicao):
    form = edicao.Formulario.do_jogo(None)
    form.rastrear_processo = True
    form.appid = "abc"
    form.lancamento = "31/13/2026"

    esperadas = [
        ("nome", "Jogo", "O título do jogo não pode ficar vazio."),
        ("executavel", "x.exe", "O executável não pode ficar vazio."),
        ("lancamento", "2/set./2026", "A data de lançamento informada é inválida. Utilize o formato 2/set./2026."),
        ("appid", " 620 ", "O AppID da Steam deve conter apenas números."),
        ("executavel_do_processo", "x.exe", "Informe o nome do executável para rastrear o tempo de jogo."),
    ]
    for campo, valor, mensagem in esperadas:
        assert edicao.validar(form, None) == mensagem
        setattr(form, campo, valor)
    assert edicao.validar(form, None) is None


def test_titulos_do_erro(edicao):
    assert edicao.titulo_do_erro(True) == "Não foi possível adicionar o jogo"
    assert edicao.titulo_do_erro(False) == "Não foi possível aplicar as alterações"


def test_executavel_vazio_vale_num_jogo_removido(edicao, store):
    """Um zerado não tem linha de executável na tela."""
    zerado = jogo(store, 1, removed=True, status="beaten", executable="")
    form = edicao.Formulario.do_jogo(zerado)
    assert edicao.validar(form, zerado) is None
    vivo = jogo(store, 2, executable="")
    assert edicao.validar(edicao.Formulario.do_jogo(vivo), vivo) == "O executável não pode ficar vazio."


def test_appid_nao_numerico_bloqueia(edicao, store):
    game = jogo(store, 3, steam_appid="620")
    form = edicao.Formulario.do_jogo(game)
    for invalido in ("abc", "６２０", "6 2"):
        form.appid = invalido
        assert edicao.validar(form, game) == "O AppID da Steam deve conter apenas números."
    form.appid = ""
    assert edicao.validar(form, game) is None


# endregion
# region Jogo novo


@pytest.mark.parametrize(
    ("data", "rastrear", "aviso"),
    [
        ("31/13/2026", False, "A data de lançamento informada é inválida. Utilize o formato 2/set./2026."),
        ("", True, "Informe o nome do executável para rastrear o tempo de jogo."),
    ],
)
def test_jogo_novo_so_nasce_depois_de_validar(edicao, store, sgdb, data, rastrear, aviso):
    """Uma validação que falha no "Adicionar" não deixa um jogo novo pela metade."""
    form = edicao.Formulario.do_jogo(None)
    form.nome, form.executavel = "Jogo novo", "cmd /c exit"
    form.lancamento, form.rastrear_processo = data, rastrear

    assert edicao.validar(form, None) == aviso
    with pytest.raises(ValueError, match=aviso):
        aplicar(form, None, "")
    assert list(store) == []
    assert store.proximo_id_importado() == "imported_1"


def test_adicionar_cria_imported_com_proximo_id(edicao, store, sgdb):
    from kyron.jogo import Jogo  # noqa: PLC0415

    store.add_game(Jogo({"game_id": "imported_1", "source": "imported", "name": "Já", "executable": "a"}), {}, run_pipeline=False)
    form = edicao.Formulario.do_jogo(None)
    assert form.conquistas is True  # o "Adicionar" já vem com as conquistas ligadas
    form.nome, form.executavel = "Jogo novo", "cmd /c exit"
    antes = int(time.time())

    resultado = aplicar(form, None, "")

    novo = resultado.jogo
    assert (novo.game_id, novo.source, novo.base_source) == ("imported_2", "imported", "imported")
    assert novo.added >= antes
    assert novo.executable == "cmd /c exit"
    assert store.get("imported_2") is novo
    assert not resultado.fechar_sem_gravar and not resultado.sair_dos_detalhes


# endregion
# region Zerado que saiu da store


def test_zerado_que_saiu_da_store_nao_volta(edicao, store, sgdb, app_dirs):
    """Se o zerado saiu da store com o diálogo aberto, aplicar não grava a ficha nem o põe de volta na store."""
    zerado = jogo(store, 40, removed=True, status="beaten", playtime=120)
    form = edicao.Formulario.do_jogo(zerado)
    form.nome = "Outro nome"
    store.excluir(zerado, apagar_sessoes=False)  # a ligação rodou por baixo
    salvou = []
    zerado.salvar.connect(lambda: salvou.append(1))

    resultado = aplicar(form, zerado, "")

    assert resultado.fechar_sem_gravar is True
    assert salvou == []
    assert zerado.name == "Jogo 40"
    assert store.get(zerado.game_id) is None
    assert sgdb.pedidos == []


def test_jogo_vivo_fora_da_store_e_gravado(edicao, store, sgdb):
    """O guarda é só do zerado: um jogo vivo nunca é apagado por baixo."""
    vivo = jogo(None, 41)
    resultado = _aplicar(edicao, vivo, nome="Novo")
    assert not resultado.fechar_sem_gravar
    assert store.get(vivo.game_id) is vivo


# endregion
# region AppID e Ludusavi


def test_appid_digitado_manda_sobre_o_buscado(edicao, store, sgdb):
    from kyron.utils.steam import STEAM_METADATA_VERSION  # noqa: PLC0415

    game = jogo(store, 30, steam_appid="10")
    form = edicao.Formulario.do_jogo(game)
    _buscar(form, "620")
    form.appid = "10"  # de volta ao antigo depois da busca
    aplicar(form, game, "10")
    assert game.steam_appid == "10"
    assert game.steam_checked == 0

    form = edicao.Formulario.do_jogo(game)
    _buscar(form, "620")
    form.appid = ""  # apagado depois da busca
    aplicar(form, game, "10")
    assert game.steam_appid is None

    form = edicao.Formulario.do_jogo(game)
    _buscar(form, "620")  # sem mexer no campo: vale o da busca, carimbado
    aplicar(form, game, "")
    assert game.steam_appid == "620"
    assert game.steam_checked == STEAM_METADATA_VERSION


def test_appid_com_espacos_grava_cortado(edicao, store, sgdb):
    game = jogo(store, 31, steam_appid="620")
    _aplicar(edicao, game, appid=" 400 ")
    assert game.steam_appid == "400"


def test_campo_do_appid_intocado_nao_mexe_no_appid(edicao, store, sgdb):
    game = jogo(store, 32, steam_appid="620", ludusavi_nome="Portal", steam_checked=3)
    _aplicar(edicao, game, nome="Outro")
    assert (game.steam_appid, game.ludusavi_nome, game.steam_checked) == ("620", "Portal", 3)


def test_mudar_appid_zera_ludusavi_e_aviso(edicao, store, sgdb):
    game = jogo(store, 33, steam_appid="620", ludusavi_nome="Portal", saves_local_desconhecido_avisado=True)
    _aplicar(edicao, game, appid="400")
    assert game.steam_appid == "400"
    assert game.ludusavi_nome == ""
    assert game.saves_local_desconhecido_avisado is False

    mesmo = jogo(store, 34, steam_appid="10", ludusavi_nome="Jogo", saves_local_desconhecido_avisado=True)
    form = edicao.Formulario.do_jogo(mesmo)
    _buscar(form, "10")  # a busca devolveu o mesmo appID: nada a zerar
    form.executavel = "y.exe"
    aplicar(form, mesmo, "10")
    assert (mesmo.ludusavi_nome, mesmo.saves_local_desconhecido_avisado) == ("Jogo", True)


def test_ludusavi_escolhido_ganha_do_zeramento(edicao, store, sgdb):
    game = jogo(store, 35, steam_appid="10", ludusavi_nome="Antigo", backup_dos_saves_desligado=True)
    _aplicar(edicao, game, appid="620", ludusavi_escolhido="Portal 2")
    assert game.steam_appid == "620"
    assert game.ludusavi_nome == "Portal 2"
    assert game.backup_dos_saves_desligado is False


def test_ludusavi_nenhum_desliga_o_backup(edicao, store, sgdb):
    game = jogo(store, 36, ludusavi_nome="Portal")
    _aplicar(edicao, game, ludusavi_escolhido="")
    assert game.ludusavi_nome == ""
    assert game.backup_dos_saves_desligado is True


def test_mudar_o_appid_nao_mexe_no_backup_desligado(edicao, store, sgdb):
    game = jogo(store, 37, steam_appid="10", backup_dos_saves_desligado=True)
    _aplicar(edicao, game, appid="620")
    assert game.backup_dos_saves_desligado is True


# endregion
# region Buscados


def test_hltb_parcial_preserva_as_outras_chaves(edicao, store, sgdb):
    game = jogo(store, 50, hltb_id=1, hltb_main=100, hltb_main_extra=200, hltb_completionist=300)
    form = edicao.Formulario.do_jogo(game)
    form.buscado = {"hltb": {"hltb_id": 2, "hltb_main": 150}}
    aplicar(form, game, "")
    assert (game.hltb_id, game.hltb_main, game.hltb_main_extra, game.hltb_completionist) == (2, 150, 200, 300)


def test_buscados_so_entram_quando_chegaram(edicao, store, sgdb):
    game = jogo(store, 51, metacritic=90, gamepad_recommended=True, description="d", steam_review="r")
    _aplicar(edicao, game, nome="Outro")
    assert (game.metacritic, game.gamepad_recommended, game.description, game.steam_review) == (90, True, "d", "r")

    form = edicao.Formulario.do_jogo(game)
    form.buscado = {"gamepad_recommended": False, "metacritic": 70}
    aplicar(form, game, "")
    assert game.gamepad_recommended is False  # False é resposta, não ausência
    assert (game.metacritic, game.description) == (70, "d")


# Todo campo de metadados que a ficha guarda, com valor diferente do padrão da classe: um que a edição esquece aparece como mudança.
PERSISTED_METADATA = {
    "developer": "Team Cherry",
    "publisher": "Team Cherry",
    "release_date": "24/fev./2017",
    "metacritic": 90,
    "steam_review": "Extremamente positivas",
    "genre": "Metroidvania",
    "controller_support": "full",
    "gamepad_recommended": True,
    "description": "Forje seu caminho em Hollow Knight!",
    "steam_appid": "367520",
    "steam_checked": 1,
    "steam_idioma": "en",
    "plataforma": "ps4",
    "hltb_id": 26286,
    "hltb_main": 90000,
    "hltb_main_extra": 140000,
    "hltb_completionist": 230000,
    "hltb_chapters": [{"number": 1, "name": "Prólogo", "hltb_main": 3600}],
    "track_updates": True,
    "process_executable": "hollow_knight.exe",
    "status": "beaten",
    "rating": 4,
    "notes": "Parei no capítulo 4.\nSenha do cofre: 8815",
    "conquistas": False,
    "ludusavi_nome": "Hollow Knight",
    "backup_dos_saves_desligado": True,
    "saves_local_desconhecido_avisado": True,
    "update_available_ts": 5,
    "update_url": "https://x",
    "run_as_admin": True,
}


# O que a ficha guarda e não é metadado do jogo: identidade, contas do app, o rastreio e o aviso dispensado.
NOT_GAME_METADATA = {
    "added", "blacklisted", "comando_a_conferir", "executable", "game_id", "install_size", "install_size_ts",
    "idioma_proprio", "idiomas_steam", "inis", "appid_manual", "nome_proprio", "aviso_dos_inis_ligado",
    "last_played", "name", "playtime", "removed", "shortcut_mtime", "shortcut_path", "source", "track_process",
    "update_dismissed_ts", "version", "marcas", "antes_da_mescla",
    "ausente", "removido_em", "zerado_removido", "excluido", "incorporado", "capa_manual", "preterido",
}  # fmt: skip


def test_the_guard_covers_every_persisted_field():
    """Campo novo em `PERSISTED_ATTRS` obriga a pô-lo na guarda acima ou a dizer aqui por que ele não pertence a ela."""
    from kyron.jogo import PERSISTED_ATTRS  # noqa: PLC0415

    cobertos = set(PERSISTED_METADATA) | NOT_GAME_METADATA
    assert set(PERSISTED_ATTRS) - cobertos == set(), "campo fora da guarda"
    assert cobertos - set(PERSISTED_ATTRS) == set(), "a guarda lista um campo que ninguém grava"


def test_aplicar_sem_mudar_nada_nao_custa_nada(edicao, store, sgdb):
    game = jogo(store, 52, executable="x.exe", **PERSISTED_METADATA)
    _aplicar(edicao, game)
    for campo, valor in PERSISTED_METADATA.items():
        assert getattr(game, campo) == valor, f"aplicar perdeu {campo}"


def test_mudar_um_campo_deixa_os_outros(edicao, store, sgdb):
    game = jogo(store, 53, executable="x.exe", **PERSISTED_METADATA)
    _aplicar(edicao, game, nome="Hollow Knight")
    assert game.name == "Hollow Knight"
    for campo, valor in PERSISTED_METADATA.items():
        assert getattr(game, campo) == valor, f"mudar o título perdeu {campo}"


def test_genero_e_controle(edicao, store, sgdb):
    """Espaço é vazio, e "não informado" desfaz um valor."""
    game = jogo(store, 54, genre="Metroidvania", controller_support="full")
    form = edicao.Formulario.do_jogo(game)
    assert (form.genero, form.controle) == ("Metroidvania", "full")
    _aplicar(edicao, game, genero="  Soulslike  ", controle="partial")
    assert (game.genre, game.controller_support) == ("Soulslike", "partial")
    _aplicar(edicao, game, genero="   ", controle=None)
    assert (game.genre, game.controller_support) == (None, None)


def test_valores_desconhecidos_abrem_como_vazios(edicao, store):
    game = jogo(store, 55, controller_support="talvez", status="estranho", rating=9)
    form = edicao.Formulario.do_jogo(game)
    assert (form.controle, form.status, form.nota) == (None, "", 5)


def test_nota_e_status(edicao, store, sgdb):
    game = jogo(store, 56, rating=4, status="beaten")
    _aplicar(edicao, game, nota=0, status="playing")
    assert (game.rating, game.status) == (0, "playing")
    _aplicar(edicao, game, status="")
    assert game.status == ""


def test_nome_do_processo_vem_do_comando(edicao, store):
    game = jogo(store, 57, executable='start "" "C:\\Jogos\\HK\\hollow_knight.exe"')
    assert edicao.Formulario.do_jogo(game).executavel_do_processo == "hollow_knight.exe"
    assert edicao.exe_name_from_command("steam://rungameid/620") == ""
    assert edicao.exe_name_from_command('explorer.exe "C:\\a\\b.exe"') == "b.exe"
    assert edicao.exe_name_from_command('"C:\\GOG Galaxy\\GalaxyClient.exe" /command=runGame') == ""


# endregion
# region Atualizações


def test_desligar_notificar_zera_o_aviso(edicao, store, sgdb, aplicativo):
    game = jogo(store, 60, track_updates=True, update_available_ts=5, update_url="https://x", update_dismissed_ts=3)
    _aplicar(edicao, game, notificar_atualizacoes=False)
    assert (game.track_updates, game.update_available_ts, game.update_url) == (False, 0, "")
    assert game.update_dismissed_ts == 3
    assert aplicativo.verificacoes == []


def test_ligar_notificar_pede_verificacao(edicao, store, sgdb, aplicativo):
    game = jogo(store, 61)
    _aplicar(edicao, game, notificar_atualizacoes=True)
    assert game.track_updates is True
    assert aplicativo.verificacoes == [1]

    _aplicar(edicao, game)  # já estava ligado: sem nova verificação
    assert aplicativo.verificacoes == [1]


def test_ligar_notificar_sem_aplicativo_nao_quebra(edicao, store, sgdb):
    game = jogo(store, 62)
    _aplicar(edicao, game, notificar_atualizacoes=True)
    assert game.track_updates is True


# endregion
# region Rastreio do processo


def _pasta_de_jogo(tmp_path):
    """Pasta que o app reconhece como a de um jogo só: tem desinstalador."""
    pasta = tmp_path / "Jogo"
    pasta.mkdir()
    (pasta / "unins000.exe").write_bytes(b"")
    (pasta / "jogo.exe").write_bytes(b"")
    return f'"{pasta / "jogo.exe"}"'


def test_rastrear_sem_nome_e_forcado_desligado(edicao, store, sgdb, tmp_path):
    """Com a pasta reconhecida ou a identidade do pacote, o tempo já é contado: o switch escondido não trava o Aplicar."""
    for comando in (_pasta_de_jogo(tmp_path), "explorer.exe shell:AppsFolder\\Pacote_8wekyb3d8bbwe!App"):
        assert edicao.acompanha_sem_nome(comando)
        form = edicao.Formulario.do_jogo(None)
        form.nome, form.executavel = "Jogo com pasta", comando
        form.rastrear_processo, form.executavel_do_processo = True, ""
        assert edicao.validar(form, None) is None
        novo = aplicar(form, None, "").jogo
        assert novo.track_process is False

    assert not edicao.acompanha_sem_nome("steam://rungameid/620")


# endregion
# region Zerados


@pytest.mark.parametrize(
    ("numero", "executavel", "volta"),
    [(24, "", False), (26, "x", True)],
    ids=["sem-executavel", "com-executavel"],
)
def test_desmarcar_pela_edicao_passa_pela_mesma_regra(edicao, store, sgdb, tmp_path, numero, executavel, volta):
    atalho = tmp_path / "Jogo.lnk"
    atalho.write_bytes(b"")
    game = jogo(store, numero, removed=True, status="beaten", executable=executavel, shortcut_path=str(atalho))

    resultado = _aplicar(edicao, game, status="")

    # Chegar ao status vazio prova que o executável vazio não barrou a edição.
    assert game.status == ""
    assert game.removed is not volta
    assert resultado.sair_dos_detalhes is not volta


def test_zerado_que_vira_desinstalado_sai_dos_detalhes(edicao, store, sgdb):
    zerado = jogo(store, 70, removed=True, status="beaten")  # sem atalho na pasta
    assert _aplicar(edicao, zerado, status="playing").sair_dos_detalhes is True
    assert zerado.removed is True

    outro = jogo(store, 71, removed=True, status="beaten")
    assert _aplicar(edicao, outro, nome="Outro nome").sair_dos_detalhes is False
    vivo = jogo(store, 72, status="beaten")
    assert _aplicar(edicao, vivo, status="").sair_dos_detalhes is False


# endregion
# region Capa, logo e papel de parede


def test_sem_capa_pede_sgdb(edicao, store, sgdb, app_dirs):
    game = jogo(store, 80)
    _aplicar(edicao, game)
    assert sgdb.pedidos == [game.game_id]
    assert game.loading == 0

    com_capa = jogo(store, 81)
    Image.new("RGB", (6, 9), "red").save(app_dirs.covers / f"{com_capa.game_id}.tiff")
    _aplicar(edicao, com_capa)
    assert sgdb.pedidos == [game.game_id]


def test_erro_amigavel_do_sgdb_vira_dialogo(edicao, store, aplicativo):
    from kyron.errors.friendly_error import FriendlyError  # noqa: PLC0415

    stub_sgdb(store, erros=[FriendlyError("Não foi possível autenticar no SteamGridDB", "Verifique a chave."), ValueError("x")])
    _aplicar(edicao, jogo(store, 82))
    assert aplicativo.dialogos == [("Não foi possível autenticar no SteamGridDB", "Verifique a chave.")]


def test_erro_do_sgdb_oferece_as_preferencias_do_sgdb(edicao, store, aplicativo):
    from kyron.errors.friendly_error import FriendlyError  # noqa: PLC0415

    stub_sgdb(store, erros=[FriendlyError("Não foi possível autenticar no SteamGridDB", "Verifique a chave.")])
    _aplicar(edicao, jogo(store, 84))
    assert aplicativo.paginas == ["metadados"]


def test_capa_que_nao_grava_nao_derruba_o_aplicar(edicao, store, sgdb, monkeypatch, tmp_path, caplog):
    game = jogo(store, 83)
    capa = tmp_path / "nova.tiff"
    Image.new("RGB", (60, 90), "green").save(capa)

    def recusa(*_args):
        raise PermissionError(5, "Acesso negado")

    monkeypatch.setattr(edicao, "save_cover", recusa)
    _aplicar(edicao, game, capa=capa, capa_mudou=True, nome="Outro nome")
    girar()

    assert game.name == "Outro nome"
    assert store.get(game.game_id) is game
    assert "Could not save the cover" in caplog.text
    assert capa.exists(), "a provisória ainda é a capa desta sessão"
    assert sgdb.pedidos == []


@pytest.fixture
def abandonadas(monkeypatch):
    from kyron.utils import copias_animadas  # noqa: PLC0415

    lista = []
    monkeypatch.setattr(copias_animadas, "abandonar", lista.append)
    return lista


def test_capa_aplicada_e_lida_ate_a_recarga(edicao, store, sgdb, app_dirs, tmp_path, abandonadas):
    """A provisória só sai depois da recarga que o `save_cover` agenda: até lá a tela de detalhes ainda pode lê-la."""
    game = jogo(store, 84)
    provisoria = tmp_path / "escolhida.tiff"
    Image.new("RGB", (60, 90), "red").save(provisoria)

    form = edicao.Formulario.do_jogo(game)
    form.capa, form.capa_mudou = provisoria, True
    edicao.aplicar(form, game, "")
    async_manager.esperar_gravacoes()
    assert provisoria.exists()
    assert (app_dirs.covers / f"{game.game_id}.tiff").is_file()

    girar()
    assert not provisoria.exists()
    assert abandonadas == [provisoria]
    assert sgdb.pedidos == []


def test_provisoria_presa_ainda_abandona_as_copias(edicao, store, sgdb, tmp_path, abandonadas, monkeypatch):
    """Um antivírus segurando a provisória não pode deixar a geração dela na fila."""
    game = jogo(store, 85)
    provisoria = tmp_path / "a.tiff"
    Image.new("RGB", (60, 90), "red").save(provisoria)
    unlink = Path.unlink

    def unlink_preso(self, missing_ok=False):
        if self == provisoria:
            raise PermissionError(32, "arquivo em uso")
        return unlink(self, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", unlink_preso)
    _aplicar(edicao, game, capa=provisoria, capa_mudou=True)
    girar()
    assert abandonadas == [provisoria]


def test_excluir_a_capa(edicao, store, sgdb, app_dirs):
    game = jogo(store, 86)
    capa = app_dirs.covers / f"{game.game_id}.tiff"
    Image.new("RGB", (6, 9), "red").save(capa)
    _aplicar(edicao, game, capa=None, capa_mudou=True)
    assert not capa.exists()
    assert sgdb.pedidos == [game.game_id]


def test_logo_e_parede_sao_gravados_com_o_nome_final(edicao, store, sgdb, tmp_path):
    from kyron.utils import game_logo, session_wallpaper  # noqa: PLC0415

    game = jogo(store, 87)
    logo = tmp_path / "logo_tmp.png"
    Image.new("RGBA", (40, 12)).save(logo)
    parede = tmp_path / "parede_tmp.jpg"
    Image.new("RGB", (64, 36), "blue").save(parede)
    posicoes = session_wallpaper.Posicoes(retrato=0.2, paisagem=0.8)

    _aplicar(
        edicao,
        game,
        nome="Nome final",
        logo=edicao.Escolha("manual", logo, temporario=True),
        papel_de_parede=edicao.Escolha("manual", parede, posicoes=posicoes, temporario=True),
    )

    assert game_logo.logo_choice(game) == "manual"
    assert session_wallpaper.escolha(game) == "manual"
    assert session_wallpaper.posicoes_escolhidas(game.game_id) == posicoes
    assert not logo.exists(), "o logo já foi copiado para a pasta dos logos"
    assert not parede.exists(), "a imagem já foi copiada para a pasta das paredes"


def test_logo_de_um_arquivo_do_disco_nao_e_apagado(edicao, store, sgdb, tmp_path):
    game = jogo(store, 88)
    logo = tmp_path / "meu_logo.png"
    Image.new("RGBA", (40, 12)).save(logo)
    _aplicar(edicao, game, logo=edicao.Escolha("manual", logo))
    assert logo.exists()


def test_titulo_e_nao_trocar_e_voltar_ao_automatico(edicao, store, sgdb):
    from kyron.utils import game_logo, session_wallpaper  # noqa: PLC0415

    game = jogo(store, 89)
    _aplicar(edicao, game, logo=edicao.Escolha("title"), papel_de_parede=edicao.Escolha("none"))
    assert game_logo.logo_choice(game) == "title"
    assert session_wallpaper.escolha(game) == "none"

    _aplicar(edicao, game, nome="Intocado")  # sem escolha: nada muda
    assert game_logo.logo_choice(game) == "title"

    _aplicar(edicao, game, logo=edicao.Escolha("auto"), papel_de_parede=edicao.Escolha("auto"))
    assert game_logo.logo_choice(game) == "auto"
    assert session_wallpaper.escolha(game) == "auto"


# endregion


def test_edicao_sem_gi():
    codigo = (
        "import builtins, sys; builtins._ = lambda m: m; "
        "builtins.ngettext = lambda s, p, n: s if n == 1 else p; "
        "import kyron.edicao, kyron.utils.ligacao_zerado, kyron.utils.session_wallpaper; "
        "assert 'gi' not in sys.modules"
    )
    subprocess.run([sys.executable, "-c", codigo], check=True, cwd=Path(__file__).resolve().parent.parent)


# region Capa preparada e capa presa


def test_a_copia_das_imagens_sai_da_thread_principal(edicao, store, sgdb, tmp_path, monkeypatch):
    onde = []
    for alvo, nome in ((edicao, "save_cover"), (edicao.game_logo, "save_manual_logo"), (edicao.session_wallpaper, "salvar_escolha")):
        monkeypatch.setattr(alvo, nome, lambda *_a: onde.append(threading.current_thread()) or True)
    arquivo = tmp_path / "a.png"
    Image.new("RGB", (60, 90)).save(arquivo)
    escolha = edicao.Escolha("manual", arquivo)
    _aplicar(edicao, jogo(store, 140), capa=arquivo, capa_mudou=True, logo=escolha, papel_de_parede=escolha)
    assert len(onde) == 3 and threading.main_thread() not in onde


def _aplicar_duas_capas(edicao, game, tmp_path, monkeypatch, falham):
    """A segunda é aplicada com a primeira ainda na fila; ``falham`` são as que não chegam ao disco."""
    real = edicao.save_cover
    capas = [tmp_path / "primeira.tiff", tmp_path / "segunda.tiff"]

    def gravar(game_id, capa):
        if capa in [capas[i] for i in falham]:
            raise PermissionError(5, "preso")
        real(game_id, capa)

    monkeypatch.setattr(edicao, "save_cover", gravar)
    vez = threading.Event()
    async_manager.rodar_na_gravacao(vez.wait, 5)
    for capa, cor in zip(capas, ("red", "blue"), strict=True):
        Image.new("RGB", (60, 90), cor).save(capa)
        form = edicao.Formulario.do_jogo(game)
        form.capa, form.capa_mudou = capa, True
        edicao.aplicar(form, game, "")
    vez.set()
    async_manager.esperar_gravacoes()
    girar()
    return capas


def test_capa_que_falha_nao_desfaz_a_aplicada_depois(edicao, store, sgdb, aplicativo, app_dirs, tmp_path, monkeypatch):
    game = jogo(store, 144)
    primeira, segunda = _aplicar_duas_capas(edicao, game, tmp_path, monkeypatch, falham=[0])
    assert game.capa_manual is True and game.capa_da_sessao is None
    with Image.open(app_dirs.covers / f"{game.game_id}.tiff") as capa:
        assert capa.convert("RGB").getpixel((5, 5)) == (0, 0, 255)
    assert not primeira.exists() and not segunda.exists()
    assert _textos(aplicativo) == [""], "a que falhou já não era a capa pedida"


@pytest.mark.parametrize(("falham", "manual"), [([0, 1], False), ([1], True)])
def test_segunda_capa_que_falha_volta_a_marca_da_que_esta_no_disco(
    edicao, store, sgdb, aplicativo, tmp_path, monkeypatch, falham, manual
):
    game = jogo(store, 145)
    primeira, segunda = _aplicar_duas_capas(edicao, game, tmp_path, monkeypatch, falham)
    assert game.capa_manual is manual and game.get_cover_path() == segunda
    assert segunda.exists() and not primeira.exists()
    assert _textos(aplicativo) == ["Não foi possível salvar a capa de Jogo 145."]


def test_fechar_o_app_espera_as_imagens(edicao, store, sgdb, app_dirs, tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor  # noqa: PLC0415

    monkeypatch.setattr(async_manager, "_rede", async_manager._PoolDaemon(1, "rede"))  # noqa: SLF001
    monkeypatch.setattr(async_manager, "_gravacao", ThreadPoolExecutor(max_workers=1))
    game = jogo(store, 146)
    arquivos = [tmp_path / nome for nome in ("capa.tiff", "logo.png", "papel.png")]
    for arquivo in arquivos:
        Image.new("RGB", (60, 90)).save(arquivo)
    form = edicao.Formulario.do_jogo(game)
    form.capa, form.capa_mudou = arquivos[0], True
    form.logo, form.papel_de_parede = edicao.Escolha("manual", arquivos[1]), edicao.Escolha("manual", arquivos[2])
    async_manager.rodar_na_gravacao(time.sleep, 0.3)
    edicao.aplicar(form, game, "")
    async_manager.encerrar()
    assert (app_dirs.covers / f"{game.game_id}.tiff").is_file()
    assert (app_dirs.logos / f"{game.game_id}.png").is_file() and (app_dirs.wallpapers / f"{game.game_id}.png").is_file()


def test_jogo_excluido_antes_da_vez_nao_ganha_imagem_sem_dono(edicao, store, sgdb, app_dirs, tmp_path):
    game = jogo(store, 141)
    capa = tmp_path / "c.tiff"
    Image.new("RGB", (60, 90)).save(capa)
    form = edicao.Formulario.do_jogo(game)
    form.capa, form.capa_mudou = capa, True
    vez = threading.Event()
    async_manager.rodar_na_gravacao(vez.wait, 5)
    edicao.aplicar(form, game, "")
    del store.games_by_id[game.game_id]
    vez.set()
    async_manager.esperar_gravacoes()
    girar()
    assert list(app_dirs.covers.iterdir()) == [] and not capa.exists()


def _aplicar_capa(edicao, game, capa, **mudancas):
    """Aplica sem esperar a gravação."""
    Image.new("RGB", (60, 90)).save(capa)
    form = edicao.Formulario.do_jogo(game)
    form.capa, form.capa_mudou = capa, True
    for campo, valor in mudancas.items():
        setattr(form, campo, valor)
    edicao.aplicar(form, game, form.ao_abrir.appid)


def test_a_capa_nova_e_o_nome_aparecem_antes_de_gravados(edicao, store, sgdb, app_dirs, tmp_path):
    game = jogo(store, 147)
    (app_dirs.covers / f"{game.game_id}.tiff").write_bytes(b"a de antes")
    vistos = []
    game.atualizado.connect(lambda: vistos.append((game.name, game.get_cover_path())))
    vez, outra_vez = threading.Event(), threading.Event()
    async_manager.rodar_na_gravacao(vez.wait, 5)
    _aplicar_capa(edicao, game, tmp_path / "a.tiff", nome="Novo")
    assert vistos[-1] == ("Novo", tmp_path / "a.tiff")
    # Outra logo depois: a primeira, ao chegar ao disco, não volta à tela.
    async_manager.rodar_na_gravacao(outra_vez.wait, 5)
    _aplicar_capa(edicao, game, tmp_path / "b.tiff")
    vez.set()
    girar(0.3)
    assert not (tmp_path / "a.tiff").exists() and vistos[-1][1] == game.get_cover_path() == tmp_path / "b.tiff"
    outra_vez.set()
    async_manager.esperar_gravacoes()
    girar()
    assert vistos[-1][1] == game.get_cover_path() == app_dirs.covers / f"{game.game_id}.tiff"
    assert not (tmp_path / "b.tiff").exists() and game.capa_da_sessao is None


def test_fechar_o_app_termina_o_aplicar(edicao, store, sgdb, tmp_path, monkeypatch):
    def recusa(*_args):
        raise PermissionError(5, "preso")

    ligados, salvos = [], []
    monkeypatch.setattr(edicao, "save_cover", recusa)
    monkeypatch.setattr(edicao, "ligar_zerado", ligados.append)
    game = jogo(store, 148)
    game.salvar.connect(lambda: salvos.append(game.capa_manual))
    _aplicar_capa(edicao, game, tmp_path / "a.tiff", appid="620")
    edicao.encerrar()  # o laço de eventos já parou: nada mais é entregue
    assert salvos == [True, False], "a marca da capa que não chegou ao disco"
    assert ligados == [game]
    girar()
    assert ligados == [game], "uma vez só"


def test_excluido_do_playstation_antes_da_vez_nao_ganha_capa_nem_aviso(edicao, store, sgdb, aplicativo, tmp_path):
    game = jogo(store, 149)
    vez = threading.Event()
    async_manager.rodar_na_gravacao(vez.wait, 5)
    papel = tmp_path / "papel.png"
    papel.write_bytes(b"x")
    _aplicar_capa(edicao, game, tmp_path / "a.tiff", papel_de_parede=edicao.Escolha("manual", papel, temporario=True))
    del store.games_by_id[game.game_id]
    vez.set()
    async_manager.esperar_gravacoes()
    game.removed = game.excluido = True  # o registro vazio fica
    store.games_by_id[game.game_id] = game
    girar()
    assert _textos(aplicativo) == [""] and sgdb.pedidos == [] and game.capa_da_sessao is None
    assert not (tmp_path / "a.tiff").exists() and not papel.exists()


def test_juntar_jogos_espera_o_logo_recem_aplicado(edicao, store, sgdb, tmp_path):
    from kyron.utils.ligacao_zerado import mover_escolhas  # noqa: PLC0415

    sai, fica = jogo(store, 150), jogo(store, 151)
    logo = tmp_path / "logo.png"
    Image.new("RGB", (60, 20)).save(logo)
    form = edicao.Formulario.do_jogo(sai)
    form.logo = edicao.Escolha("manual", logo)
    async_manager.rodar_na_gravacao(time.sleep, 0.3)
    edicao.aplicar(form, sai, "")
    mover_escolhas(sai, fica)
    assert edicao.game_logo.logo_choice(fica) == "manual"


def test_sufixos_de_imagem_sao_de_imagens(edicao):
    sufixos = edicao.SUFIXOS_DE_IMAGEM
    assert {".png", ".apng", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".avif", ".tiff", ".wmf", ".emf"} <= set(sufixos)
    assert not {".svg", ".pdf", ".palm", ".eps", ".mpg", ".mpeg", ".mp4", ".h5"} & set(sufixos)


@pytest.mark.parametrize(
    ("nome", "tamanho", "serve"), [("a.png", (600, 200), True), ("a.png", (4097, 10), False), ("a.bmp", (600, 200), False)]
)
def test_conferir_logo(edicao, tmp_path, nome, tamanho, serve):
    arquivo = tmp_path / nome
    Image.new("RGB", tamanho).save(arquivo)
    assert edicao.conferir_logo(arquivo) is serve


def test_logo_cortado_ou_ausente_nao_serve(edicao, tmp_path):
    arquivo = tmp_path / "a.png"
    Image.effect_noise((200, 100), 50).save(arquivo)
    arquivo.write_bytes(arquivo.read_bytes()[:2000])
    assert edicao.conferir_logo(arquivo) is False
    assert edicao.conferir_logo(tmp_path / "nao_existe.png") is False


@pytest.mark.parametrize("nome", ["   ", "\t"])
def test_titulo_ou_executavel_so_de_espacos_e_recusado(edicao, nome):
    assert edicao.validar(edicao.Formulario(nome=nome, executavel="x.exe"), None) == "O título do jogo não pode ficar vazio."
    assert edicao.validar(edicao.Formulario(nome="A", executavel=nome), None) == "O executável não pode ficar vazio."


def test_espacos_nas_pontas_nao_sao_gravados(edicao, store, sgdb):
    game = jogo(store, 142)
    _aplicar(edicao, game, nome="  Portal ", executavel=" y.exe ")
    assert (game.name, game.executable) == ("Portal", "y.exe")


def test_idiomas_da_busca_so_valem_para_o_appid_dela(edicao, store, sgdb):
    game = jogo(store, 143, steam_appid="620")
    form = edicao.Formulario.do_jogo(game)
    _buscar(form, "620", idiomas_steam=["french"])
    aplicar(form, game, "620")
    assert game.idiomas_steam == ["french"], "o mesmo appID também recebe os idiomas"
    form = edicao.Formulario.do_jogo(game)
    _buscar(form, "10", idiomas_steam=["german"])
    form.appid = "400"  # corrigido à mão depois da busca
    aplicar(form, game, "620")
    assert game.steam_appid == "400" and game.idiomas_steam is None


def test_preparar_capa_de_imagem_parada_deixa_so_um_tiff(edicao, tmp_path, monkeypatch):
    temp = tmp_path / "temp"
    temp.mkdir()
    monkeypatch.setattr("tempfile.tempdir", str(temp))
    origem = tmp_path / "larga.png"
    Image.new("RGB", (300, 100), "red").save(origem)
    capa = edicao.preparar_capa(origem)
    assert capa is not None and capa.suffix == ".tiff" and list(temp.iterdir()) == [capa]
    with Image.open(capa) as pronta:
        assert pronta.size == shared.image_size


def test_preparar_capa_animada_segue_como_esta(edicao, tmp_path):
    origem = tmp_path / "anim.gif"
    quadros = [Image.new("RGB", (40, 60), cor) for cor in ("red", "blue")]
    quadros[0].save(origem, save_all=True, append_images=quadros[1:], duration=50, loop=0)
    capa = edicao.preparar_capa(origem)
    assert capa is not None and capa.suffix == ".gif"
    capa.unlink()


def test_preparar_capa_ilegivel_devolve_none_sem_deixar_temporario(edicao, tmp_path, monkeypatch):
    temp = tmp_path / "temp"
    temp.mkdir()
    monkeypatch.setattr("tempfile.tempdir", str(temp))
    origem = tmp_path / "quebrada.png"
    origem.write_bytes(b"nao e uma imagem")
    assert edicao.preparar_capa(origem) is None
    assert list(temp.iterdir()) == []


def test_capa_presa_fica_como_a_da_sessao_e_um_aplicar_bom_a_solta(edicao, store, sgdb, app_dirs, tmp_path, monkeypatch):
    game = jogo(store, 88)
    provisoria = tmp_path / "p.tiff"
    Image.new("RGB", (60, 90), "green").save(provisoria)
    real = edicao.save_cover

    def recusa(*_args):
        raise PermissionError(5, "Acesso negado")

    monkeypatch.setattr(edicao, "save_cover", recusa)
    _aplicar(edicao, game, capa=provisoria, capa_mudou=True)
    girar()

    assert game.get_cover_path() == provisoria and provisoria.exists()

    monkeypatch.setattr(edicao, "save_cover", real)
    outra = tmp_path / "o.tiff"
    Image.new("RGB", (60, 90), "blue").save(outra)
    _aplicar(edicao, game, capa=outra, capa_mudou=True)
    girar()
    assert game.get_cover_path() == app_dirs.covers / f"{game.game_id}.tiff"


def test_estado_do_logo_e_do_papel(edicao, store):
    game = jogo(store, 89)
    form = edicao.Formulario.do_jogo(game)
    assert (edicao.estado_do_logo(form, game), edicao.estado_do_papel(form, game)) == ("auto", "auto")
    form.logo, form.papel_de_parede = edicao.Escolha("title"), edicao.Escolha("none")
    assert (edicao.estado_do_logo(form, game), edicao.estado_do_papel(form, game)) == ("title", "none")
    assert edicao.estado_do_logo(edicao.Formulario(), None) == "auto"


# endregion


def test_jogo_adicionado_a_mao_durante_a_importacao_nao_entra_no_desfazer(edicao, store, sgdb, monkeypatch):
    from kyron.importer.importer import Importer  # noqa: PLC0415

    monkeypatch.setattr(Importer, "summary_toast", None)
    importer = Importer(SimpleNamespace(avisos=None))
    form = edicao.Formulario.do_jogo(None)
    form.nome, form.executavel = "Jogo novo", "cmd /c exit"

    novo = aplicar(form, None, "").jogo

    assert novo.game_id not in store.new_game_ids
    importer.imported_game_ids = store.new_game_ids  # o que o fim da importação guarda para o "Desfazer"
    importer.undo_import()
    assert novo.removed is False


def test_edicao_usa_o_temporario_do_save_cover():
    from kyron import edicao as modulo  # noqa: PLC0415
    from kyron.utils import save_cover  # noqa: PLC0415

    assert modulo._temporario is save_cover._temporario  # noqa: SLF001


def test_appid_digitado_liga_appid_manual_e_apagado_desliga(edicao, store, sgdb):
    game = jogo(store, 60, steam_appid="620")
    _aplicar(edicao, game, appid="400")
    assert game.appid_manual is True
    _aplicar(edicao, game, appid="")
    assert game.appid_manual is False and game.steam_appid is None


def test_mudar_appid_descarta_idiomas_do_anterior(edicao, store, sgdb):
    game = jogo(store, 62, steam_appid="620", idiomas_steam=["german"])
    _aplicar(edicao, game, appid="400")
    assert game.idiomas_steam is None
    form = edicao.Formulario.do_jogo(game)
    _buscar(form, "10", idiomas_steam=["french"])
    aplicar(form, game, "400")
    assert game.idiomas_steam == ["french"]


def test_appid_do_campo_intocado_nao_liga_appid_manual(edicao, store, sgdb):
    game = jogo(store, 61, steam_appid="620")
    _aplicar(edicao, game)
    assert game.appid_manual is False


@pytest.fixture
def inis_na_hora(edicao, monkeypatch):
    """A thread dos .ini roda no `start`; registra o que ela fez."""
    from kyron.emuladores import aplicacao, varredura  # noqa: PLC0415

    feitos = []
    monkeypatch.setattr(
        edicao, "threading", SimpleNamespace(Thread=lambda target, **_k: SimpleNamespace(start=target))
    )
    monkeypatch.setattr(varredura, "procurar_jogo", lambda j: feitos.append(("procurar", j.inis)))
    monkeypatch.setattr(aplicacao, "aplicar_no_jogo", lambda j: feitos.append(("aplicar", j.inis)))
    return feitos


def test_trocar_o_executavel_zera_os_inis_e_procura(edicao, store, sgdb, inis_na_hora):
    game = jogo(store, 63, executable="a.exe", inis=["C:/a/steam_emu.ini"])
    _aplicar(edicao, game, nome="Outro")
    assert game.inis == ["C:/a/steam_emu.ini"] and inis_na_hora == []  # sem troca, nada a procurar
    _aplicar(edicao, game, executavel="b.exe")
    assert game.inis is None and inis_na_hora == [("procurar", None)]


def test_jogo_com_inis_por_procurar_procura_ao_aplicar(edicao, store, sgdb, inis_na_hora):
    game = jogo(store, 64, executable="a.exe")
    _aplicar(edicao, game, nome="Outro")
    assert inis_na_hora == [("procurar", None)]


def test_a_busca_dos_ini_liga_o_aviso_com_a_edicao_aberta_e_o_aplicar_nao_desliga(store, edicao):
    game = jogo(store, 61)
    form = edicao.Formulario.do_jogo(game)
    game.track_updates = True  # a busca terminou depois de o diálogo abrir
    aplicar(form, game, "")
    assert game.track_updates is True
    form = edicao.Formulario.do_jogo(game)
    form.notificar_atualizacoes = False  # o usuário mexeu: vale a escolha dele
    aplicar(form, game, "")
    assert game.track_updates is False
# region O que chega com a janela aberta


def _aplicar_depois_de(edicao, game, chegou, **mudancas):
    form = edicao.Formulario.do_jogo(game)
    chegou(game)
    for nome, valor in mudancas.items():
        setattr(form, nome, valor)
    return aplicar(form, game, form.appid)


def test_metadados_que_chegam_com_a_janela_aberta_ficam(edicao, store, sgdb):
    chegada = {
        "developer": "Valve", "publisher": "Valve", "genre": "RPG", "release_date": "2004-11-16", "controller_support": "full",
        "playtime": 90, "status": "playing", "notes": "n", "conquistas": False, "run_as_admin": True, "track_process": True,
        "process_executable": "hl2.exe", "idioma_proprio": "french", "nome_proprio": "Ana",
    }  # fmt: skip
    game = jogo(store, 120)
    _aplicar_depois_de(edicao, game, lambda g: g.update_values(chegada), nota=5)
    assert {campo: getattr(game, campo) for campo in chegada} == chegada
    assert game.rating == 5


def test_comando_atualizado_pela_varredura_fica(edicao, store, sgdb):
    game = jogo(store, 121, executable='"C:\\velho\\a.exe"')
    _aplicar_depois_de(edicao, game, lambda g: setattr(g, "executable", '"D:\\novo\\a.exe"'), nota=3)
    assert game.executable == '"D:\\novo\\a.exe"'


def test_o_que_a_pessoa_mudou_ganha_do_que_chegou(edicao, store, sgdb):
    game = jogo(store, 122)
    _aplicar_depois_de(edicao, game, lambda g: g.update_values({"developer": "Valve", "genre": "RPG"}), genero="Ação")
    assert (game.developer, game.genre) == ("Valve", "Ação")


def test_capa_que_chegou_com_a_janela_aberta_nao_e_buscada_de_novo(edicao, store, sgdb, app_dirs):
    game = jogo(store, 123)
    _aplicar_depois_de(
        edicao, game, lambda g: Image.new("RGB", (60, 90)).save(app_dirs.covers / f"{g.game_id}.tiff"), nota=3
    )
    assert sgdb.pedidos == []


def test_ligar_o_rastreio_grava_o_processo_mostrado(edicao, store, sgdb):
    game = jogo(store, 124, executable='start "" "C:\\nao_existe\\hk.exe"')
    form = edicao.Formulario.do_jogo(game)
    if not edicao.acompanha_sem_nome(game.executable):
        form.rastrear_processo = True
        aplicar(form, game, "")
        assert (game.track_process, game.process_executable) == (True, "hk.exe")


@pytest.mark.parametrize(
    "campos", [{"source": "playstation", "game_id": "playstation_A", "plataforma": "ps5"}, {"removed": True, "status": "beaten"}]
)
def test_executavel_escondido_nao_e_gravado(edicao, store, sgdb, campos):
    game = jogo(store, 125, executable="", **campos)
    _aplicar(edicao, game, executavel="abc", nota=2)
    assert (game.executable, game.rating) == ("", 2)


# endregion
# region Imagem presa


@pytest.fixture
def imagens_presas(monkeypatch):
    """Nada entra nas pastas de logos e de papéis de parede: nem a imagem, nem a escolha."""
    real = Path.replace

    def preso(self, alvo):
        if self.parent in (shared.logos_dir, shared.wallpapers_dir):
            raise PermissionError(13, "preso")
        return real(self, alvo)

    monkeypatch.setattr(Path, "replace", preso)
    monkeypatch.setattr("kyron.utils.gravar_atomico._PAUSA", 0)


def _textos(aplicativo):
    fila = aplicativo.avisos
    return [fila.texto, *(aviso.texto for aviso in fila._fila)]  # noqa: SLF001


def test_logo_e_papel_presos_nao_param_o_aplicar(edicao, store, sgdb, aplicativo, app_dirs, imagens_presas):
    game = jogo(store, 130)
    (app_dirs.logos / f"{game.game_id}.png").write_bytes(b"x")
    (app_dirs.wallpapers / f"{game.game_id}.jpg").write_bytes(b"x")
    salvos, atualizados = [], []
    game.salvar.connect(lambda: salvos.append(game.name))
    game.atualizado.connect(lambda: atualizados.append(1))
    _aplicar(edicao, game, nome="Nome novo", logo=edicao.Escolha("title"), papel_de_parede=edicao.Escolha("none"))
    assert salvos and salvos[0] == "Nome novo" and atualizados
    assert _textos(aplicativo) == [
        "Não foi possível salvar o logo de Nome novo.", "Não foi possível salvar o papel de parede de Nome novo."
    ]


def test_jogo_novo_nasce_mesmo_com_as_imagens_recusadas(edicao, store, sgdb, aplicativo, tmp_path, monkeypatch):
    def recusa(*_argumentos):
        raise PermissionError(5, "preso")

    monkeypatch.setattr(edicao, "save_cover", recusa)
    capa = tmp_path / "c.tiff"
    Image.new("RGB", (60, 90)).save(capa)
    form = edicao.Formulario.do_jogo(None)
    form.nome, form.executavel, form.capa, form.capa_mudou = "Novo", "x.exe", capa, True
    form.logo = edicao.Escolha("manual", tmp_path / "sumiu.png")
    form.papel_de_parede = edicao.Escolha("manual", tmp_path / "sumiu.jpg")
    novo = aplicar(form, None, "").jogo
    assert store.get(novo.game_id) is novo
    assert _textos(aplicativo) == [
        "Não foi possível salvar a capa de Novo.", "Não foi possível salvar o logo de Novo.",
        "Não foi possível salvar o papel de parede de Novo.",
    ]


# endregion
