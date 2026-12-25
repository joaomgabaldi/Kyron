# test_playstation_biblioteca.py
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""Os títulos da PSN como jogos da biblioteca: entrada, remoção, capa e o que não vale para um jogo do console."""

import io
import json
import threading
import time
from collections import deque

import pytest
from PIL import Image
from PySide6.QtGui import QImage

from kyron import edicao, jogo as jogo_modulo, shared
from kyron.conquistas import fontes
from kyron.jogo import Jogo
from kyron.modelos import tarefas
from kyron.modelos.biblioteca import ModeloDaBiblioteca
from kyron.playstation import biblioteca, capas, dados
from kyron.playstation.api import Titulo
from kyron.store.managers.async_manager import AsyncManager
from kyron.store.managers.exibicao_manager import ExibicaoManager
from kyron.store.managers.file_manager import FileManager
from kyron.store.managers.steam_api_manager import SteamAPIManager
from kyron.utils import restauracao
from kyron.utils.ligacao_zerado import ligar_zerado
from kyron.utils.save_cover import save_cover
from tests.apoio_edicao import girar, jogo

_IMAGEM = "https://image.api.playstation.com/a.png"


def _titulo(title_id="PPSA01234_00", nome="ELDEN RING", plataforma="ps5", primeira=1_650_000_000):
    return Titulo(title_id, nome, plataforma, _IMAGEM, 1, primeira, 1_700_000_000, 3600)


@pytest.fixture
def loja(app_qt, monkeypatch):  # noqa: ARG001
    """Uma store de verdade, só com a gravação em disco."""
    from kyron.store.store import Store  # noqa: PLC0415

    store = Store()
    store.add_manager(FileManager())
    monkeypatch.setattr(shared, "store", store, raising=False)
    # A fila é do módulo: a de um teste não pode andar no seguinte.
    monkeypatch.setattr(biblioteca, "_fila", deque())
    monkeypatch.setattr(biblioteca, "_atual", None)
    monkeypatch.setattr(biblioteca, "_andamento", None)
    yield store
    if biblioteca._andamento is not None:  # noqa: SLF001
        biblioteca._andamento[0].terminar()  # noqa: SLF001
        girar(0.02)


def _esperar(condicao, limite=5.0):
    fim = time.monotonic() + limite
    while not condicao() and time.monotonic() < fim:
        girar(0.02)
    return condicao()


def _parada():
    """Ninguém na fila nem no meio da busca de dados."""
    return not biblioteca._fila and biblioteca._atual is None  # noqa: SLF001


class _Steam(AsyncManager):
    """No lugar do `SteamAPIManager`: responde a tudo e marca o jogo como buscado."""

    def __init__(self):
        super().__init__()
        self.pedidos = []

    def main(self, game, _dados):
        self.pedidos.append(game.game_id)
        game.steam_checked = 1


class _Mudo(AsyncManager):
    """Uma busca que nunca responde (a cota da Steam esgotada)."""

    def process_game(self, game, additional_data, callback):
        pass


def _lido(game_id):
    return json.loads((shared.games_dir / f"{game_id}.json").read_text(encoding="utf-8"))


def _guardar_capa_da_psn():
    caminho = capas._caminho(_IMAGEM)  # noqa: SLF001
    caminho.parent.mkdir(parents=True, exist_ok=True)
    figura = QImage(64, 64, QImage.Format.Format_RGB32)
    figura.fill(0xFF0000)
    assert figura.save(str(caminho), "PNG")


# --- entrada e saída -----------------------------------------------------------------------------


def test_importar_cria_o_jogo(loja):
    assert biblioteca.importar([_titulo()]) == 1

    novo = loja.get(biblioteca.id_do_jogo("PPSA01234_00"))
    assert novo.game_id == "playstation_PPSA01234_00"
    assert (novo.source, novo.executable, novo.name, novo.plataforma) == ("playstation", "", "ELDEN RING", "ps5")
    assert (novo.added, novo.playtime, novo.last_played) == (1_650_000_000, 0, 0)
    assert novo.do_playstation and not novo.pode_abrir
    arquivo = shared.games_dir / "playstation_PPSA01234_00.json"
    assert _esperar(arquivo.is_file)
    assert json.loads(arquivo.read_text(encoding="utf-8"))["plataforma"] == "ps5"


def test_sem_primeira_vez_entra_com_a_data_de_agora(loja, monkeypatch):
    monkeypatch.setattr(biblioteca, "time", lambda: 1_800_000_000.5)
    biblioteca.importar([_titulo(primeira=None)])
    assert loja.get("playstation_PPSA01234_00").added == 1_800_000_000


def test_importar_de_novo_nao_duplica(loja):
    biblioteca.importar([_titulo()])
    primeiro = loja.get("playstation_PPSA01234_00")
    # O mesmo título em duas contas, e de novo na sincronização seguinte.
    assert biblioteca.importar([_titulo(), _titulo(nome="Outro nome")]) == 0
    assert len(loja) == 1
    assert loja.get("playstation_PPSA01234_00") is primeiro
    assert primeiro.name == "ELDEN RING"


def test_removido_nao_volta(loja):
    biblioteca.importar([_titulo()])
    removido = loja.get("playstation_PPSA01234_00")
    removido.remove_game()
    assert biblioteca.importar([_titulo()]) == 0
    assert loja.get("playstation_PPSA01234_00") is removido
    assert removido.removed is True


def test_excluido_dos_zerados_nao_volta(loja):
    biblioteca.importar([_titulo()])
    zerado = loja.get("playstation_PPSA01234_00")
    zerado.status, zerado.notes = "beaten", "final secreto"
    zerado.remove_game()
    loja.excluir(zerado)

    assert biblioteca.importar([_titulo()]) == 0
    marca = loja.get("playstation_PPSA01234_00")
    assert marca.removed and not marca.zerado
    assert marca.notes == ""
    arquivo = shared.games_dir / "playstation_PPSA01234_00.json"
    # A marca vai ao disco: a próxima abertura também não o traz de volta.
    assert _esperar(lambda: arquivo.is_file() and json.loads(arquivo.read_text(encoding="utf-8"))["status"] == "")


def test_lista_vazia_nao_tira_nada(loja):
    biblioteca.importar([_titulo()])
    assert biblioteca.importar([]) == 0
    assert loja.get("playstation_PPSA01234_00").removed is False


def test_title_id_que_nao_serve_de_nome_de_arquivo_e_recusado(loja):
    assert biblioteca.importar([_titulo(title_id="..\\fora"), _titulo(title_id="")]) == 0
    assert len(loja) == 0


def test_desfazer_uma_importacao_de_atalhos_nao_leva_o_jogo(loja):
    biblioteca.importar([_titulo()])
    assert "playstation_PPSA01234_00" not in loja.new_game_ids


def test_titulos_guardados_de_todas_as_contas():
    dados.registrar("111", [_titulo()], 1_700_000_000)
    dados.registrar("222", [_titulo("CUSA00001_00", "Bloodborne", "ps4", None)], 1_700_000_000)
    assert dados.titulos() == [_titulo(), _titulo("CUSA00001_00", "Bloodborne", "ps4", None)]


# --- capa ----------------------------------------------------------------------------------------


def _capa(loja):
    return loja.get("playstation_PPSA01234_00").get_cover_path()


def _provisoria(caminho):
    return caminho is not None and caminho.parent == shared.app_dir / "cache" / "playstation"


def test_capa_da_psn_vale_antes_das_buscas(loja):
    loja.add_manager(_Mudo())
    _guardar_capa_da_psn()
    biblioteca.importar([_titulo()])
    assert _esperar(lambda: _provisoria(_capa(loja)))


def test_capa_da_psn_que_chega_depois_entra_na_chamada_seguinte(loja):
    loja.add_manager(_Mudo())
    biblioteca.importar([_titulo()])
    girar(0.1)
    assert _capa(loja) is None
    _guardar_capa_da_psn()
    biblioteca.importar([_titulo()])
    assert _esperar(lambda: _capa(loja) is not None)


@pytest.fixture
def sgdb(monkeypatch):
    """O SteamGridDB ligado, que sempre acha a mesma capa."""
    from kyron.utils import steamgriddb  # noqa: PLC0415

    corpo = io.BytesIO()
    Image.new("RGB", (60, 90), (0, 0, 255)).save(corpo, "PNG")
    shared.schema.set_boolean("sgdb", True)
    monkeypatch.setattr(steamgriddb.SgdbHelper, "get_game_id", lambda _self, _game: 1)
    monkeypatch.setattr(steamgriddb.SgdbHelper, "get_image_uri", lambda _self, _id, **_kw: "https://x/y.png")
    monkeypatch.setattr(steamgriddb, "download_bytes", lambda *_a, **_kw: corpo.getvalue())
    return steamgriddb


def test_steamgriddb_troca_a_da_psn(loja, sgdb):
    _guardar_capa_da_psn()
    biblioteca.importar([_titulo()])
    assert _esperar(lambda: _provisoria(_capa(loja)))
    # Mais tarde: a chave posta depois, ou "Atualizar capas".
    sgdb.SgdbHelper().conditionaly_update_cover(loja.get("playstation_PPSA01234_00"))
    assert _capa(loja).parent == shared.covers_dir


@pytest.mark.parametrize("priorizar", [False, True])
def test_capa_da_pessoa_nunca_e_trocada(loja, sgdb, tmp_path, priorizar):
    shared.schema.set_boolean("sgdb-prefer", priorizar)
    escolhida = tmp_path / "escolhida.tiff"
    escolhida.write_bytes(b"escolhida")
    biblioteca.importar([_titulo()])
    save_cover("playstation_PPSA01234_00", escolhida)
    _guardar_capa_da_psn()
    biblioteca.importar([_titulo()])
    sgdb.SgdbHelper().conditionaly_update_cover(loja.get("playstation_PPSA01234_00"))
    girar(0.3)
    assert _capa(loja).read_bytes() == b"escolhida"


def test_capa_escolhida_durante_a_busca_do_steamgriddb_fica(loja, sgdb, tmp_path, monkeypatch):
    escolhida = tmp_path / "escolhida.tiff"
    escolhida.write_bytes(b"escolhida")
    biblioteca.importar([_titulo()])
    baixar = sgdb.download_bytes

    def escolher_no_meio(*args, **kwargs):
        save_cover("playstation_PPSA01234_00", escolhida)
        return baixar(*args, **kwargs)

    monkeypatch.setattr(sgdb, "download_bytes", escolher_no_meio)
    sgdb.SgdbHelper().conditionaly_update_cover(loja.get("playstation_PPSA01234_00"))
    assert _capa(loja).read_bytes() == b"escolhida"


def test_capa_que_nao_grava_nao_leva_o_jogo_ao_log(loja, monkeypatch, caplog):
    _guardar_capa_da_psn()
    biblioteca.importar([])

    def nao_grava(*_args):
        raise OSError

    monkeypatch.setattr(biblioteca, "gravar_atomico", nao_grava)
    biblioteca.importar([_titulo()])
    assert _esperar(lambda: "capa não gravada (OSError)" in caplog.text)
    assert "PPSA01234_00" not in [r.getMessage() for r in caplog.records if "capa" in r.getMessage()][0]


# --- as buscas, depois -----------------------------------------------------------------------------


def test_na_grade_e_no_disco_antes_das_buscas(loja):
    modelo = ModeloDaBiblioteca()
    exibicao, mudo = ExibicaoManager(modelo), _Mudo()
    # O mudo no papel da Steam: a exibição e a gravação da fila esperam por ele.
    exibicao.run_after = loja.managers[FileManager].run_after = (_Mudo,)
    loja.add_manager(exibicao)
    loja.add_manager(mudo)
    assert biblioteca.importar([_titulo(), _titulo("CUSA00001_00", "Bloodborne", "ps4")]) == 2
    assert modelo.rowCount() == 2
    assert _esperar(lambda: len(list(shared.games_dir.glob("*.json"))) == 2)
    assert _lido("playstation_CUSA00001_00")["name"] == "Bloodborne"


def test_uma_busca_por_vez(loja):
    """Todas de uma vez encheriam as threads de rede, e a importação dos atalhos esperaria a cota da Steam."""
    ao_mesmo_tempo, maximo, trava = [0], [0], threading.Lock()

    class Lento(AsyncManager):
        def main(self, _game, _dados):
            with trava:
                ao_mesmo_tempo[0] += 1
                maximo[0] = max(maximo[0], ao_mesmo_tempo[0])
            time.sleep(0.02)
            with trava:
                ao_mesmo_tempo[0] -= 1

    loja.add_manager(Lento())
    biblioteca.importar([_titulo(f"PPSA0000{n}_00") for n in range(5)])
    assert _esperar(_parada)
    assert maximo == [1]


def test_reabertura_completa_quem_ficou_pela_metade(loja):
    buscado = Jogo({"game_id": "playstation_A", "source": "playstation", "name": "A", "executable": "", "steam_checked": 1})
    metade = Jogo({"game_id": "playstation_B", "source": "playstation", "name": "B", "executable": ""})
    removido = Jogo({"game_id": "playstation_C", "source": "playstation", "name": "C", "executable": "", "removed": True})
    for game in (buscado, metade, removido):
        loja.add_game(game, {"skip_save": True})
    steam = _Steam()
    loja.managers[FileManager].run_after = (_Steam,)
    loja.add_manager(steam)
    titulos = [_titulo("A"), _titulo("B"), _titulo("C")]

    assert biblioteca.importar(titulos) == 0
    biblioteca.importar(titulos)  # a sincronização logo depois da abertura não o põe duas vezes na fila
    assert _esperar(_parada)
    assert steam.pedidos == ["playstation_B"]
    assert _esperar(lambda: (shared.games_dir / "playstation_B.json").is_file() and _lido("playstation_B")["steam_checked"] == 1)

    biblioteca.importar(titulos)
    assert _parada()


def test_com_os_metadados_da_steam_desligados_ninguem_volta_a_fila(loja):
    shared.schema.set_boolean("steam-metadata", False)
    biblioteca.importar([_titulo()])
    assert _esperar(_parada)
    biblioteca.importar([_titulo()])
    assert _parada()


@pytest.mark.parametrize("falha, buscas", [("nao_existe", 1), ("rede", 2)])
def test_so_a_falha_de_rede_volta_a_ser_buscada(loja, monkeypatch, falha, buscas):
    from kyron.store.managers import steam_api_manager  # noqa: PLC0415
    from kyron.utils.steam import SteamError, SteamGameNotFoundError  # noqa: PLC0415

    feitas = []

    class Steam:
        def __init__(self, _limitador):
            pass

        def resolve(self, nome):
            feitas.append(nome)
            raise SteamGameNotFoundError if falha == "nao_existe" else SteamError

    monkeypatch.setattr(steam_api_manager, "SteamAPIHelper", Steam)
    loja.add_manager(SteamAPIManager())
    for _vez in range(2):
        biblioteca.importar([_titulo()])
        assert _esperar(_parada)
    assert len(feitas) == buscas


def test_o_nome_editado_durante_a_busca_fica(loja, monkeypatch):
    from kyron.store.managers import steam_api_manager  # noqa: PLC0415

    class Steam:
        def __init__(self, _limitador):
            pass

        def resolve(self, _nome):
            loja.get("playstation_PPSA01234_00").name = "Meu nome"
            return "1245620", {"name": "ELDEN RING", "developer": "FromSoftware"}

    monkeypatch.setattr(steam_api_manager, "SteamAPIHelper", Steam)
    loja.add_manager(SteamAPIManager())
    biblioteca.importar([_titulo()])
    assert _esperar(_parada)
    do_ps = loja.get("playstation_PPSA01234_00")
    assert (do_ps.name, do_ps.developer) == ("Meu nome", "FromSoftware")


def test_excluido_durante_a_busca_nao_volta(loja):
    """A busca em curso termina com a gravação do jogo: ela não pode desfazer a exclusão."""
    solta = threading.Event()

    class Presa(AsyncManager):
        def main(self, _game, _dados):
            solta.wait(5)

    loja.managers[FileManager].run_after = (Presa,)
    loja.add_manager(Presa())
    biblioteca.importar([_titulo()])
    zerado = loja.get("playstation_PPSA01234_00")
    zerado.status = "beaten"
    zerado.remove_game()
    loja.excluir(zerado)
    solta.set()
    assert _esperar(_parada)
    girar(0.1)
    assert (_lido("playstation_PPSA01234_00")["status"], _lido("playstation_PPSA01234_00")["removed"]) == ("", True)


# --- o andamento -----------------------------------------------------------------------------------


def _linhas_do_painel():
    return [(t.nome, t.feitos, t.total) for t in tarefas.lista._tarefas]  # noqa: SLF001


def test_andamento_numa_linha_so(loja):
    loja.add_manager(_Mudo())
    biblioteca.somar(3)  # as capas da sincronização
    biblioteca.importar([_titulo(), _titulo("CUSA00001_00")])
    biblioteca.avancar()
    girar(0.05)
    assert _linhas_do_painel() == [("PlayStation", 1, 5)]
    biblioteca.avancar(4)
    girar(0.05)
    assert _linhas_do_painel() == []


def test_andamento_termina_mesmo_com_falha_e_avisa(loja, monkeypatch):
    class Quebrada(AsyncManager):
        def main(self, _game, _dados):
            raise RuntimeError

    avisos = []
    monkeypatch.setattr(biblioteca, "ao_completar", lambda: avisos.append(True))
    loja.add_manager(Quebrada())
    biblioteca.importar([_titulo(), _titulo("CUSA00001_00")])
    assert _esperar(_parada)
    girar(0.05)
    assert _linhas_do_painel() == []
    assert avisos == [True]


def test_removido_enquanto_espera_nao_e_buscado(loja):
    presa = _Mudo()
    loja.managers[FileManager].run_after = (_Mudo,)
    loja.add_manager(presa)
    biblioteca.importar([_titulo(), _titulo("CUSA00001_00"), _titulo("CUSA00002_00")])
    loja.get("playstation_CUSA00001_00").removed = True
    biblioteca._atual = None  # noqa: SLF001  (a primeira busca terminou)
    biblioteca.avancar()
    biblioteca._proximo()  # noqa: SLF001
    girar(0.05)
    assert biblioteca._atual.game.game_id == "playstation_CUSA00002_00"  # noqa: SLF001
    assert _linhas_do_painel() == [("PlayStation", 2, 3)]


def test_nada_a_buscar_nao_cria_tarefa(loja, monkeypatch):
    monkeypatch.setattr(tarefas, "comecar", lambda *_a: pytest.fail("criou uma tarefa"))
    biblioteca.somar(0)
    biblioteca.importar([])


# --- o que não vale para um jogo do console ------------------------------------------------------


def test_launch_sem_executavel_nao_abre(loja, monkeypatch):
    abertos = []
    monkeypatch.setattr(jogo_modulo, "run_executable", lambda *args: abertos.append(args))
    biblioteca.importar([_titulo()])
    do_ps = loja.get("playstation_PPSA01234_00")

    assert do_ps.launch() is False
    assert do_ps.launch(em_tela_cheia=True) is False
    assert abertos == []
    assert do_ps.last_played == 0


def test_a_steam_nao_liga_o_jogo_a_um_zerado_do_pc(loja, monkeypatch):
    """Com o mesmo appID, a ligação passaria o zerado do PC para o jogo do console e apagaria o registro dele."""
    from kyron.store.managers import steam_api_manager  # noqa: PLC0415
    from kyron.utils import ligacao_zerado  # noqa: PLC0415

    zerado = jogo(loja, 1, removed=True, status="beaten", steam_appid="1245620")

    class Steam:
        def __init__(self, _limitador):
            pass

        def resolve(self, _nome):
            return "1245620", {"developer": "FromSoftware"}

    monkeypatch.setattr(steam_api_manager, "SteamAPIHelper", Steam)
    pedidos = []
    monkeypatch.setattr(ligacao_zerado, "agendar", pedidos.append)
    loja.add_manager(SteamAPIManager())
    biblioteca.importar([_titulo()])
    do_ps = loja.get("playstation_PPSA01234_00")

    assert _esperar(_parada)
    assert do_ps.steam_appid == "1245620"
    assert pedidos == []
    # Pelos outros caminhos (atualizar metadados, edição) o pedido chega a `ligar_zerado`, que também recusa.
    assert ligar_zerado(do_ps) is False
    assert loja.get(zerado.game_id) is zerado


def test_o_jogo_do_console_nao_impede_a_ligacao_no_pc(loja):
    zerado = jogo(loja, 1, removed=True, status="beaten", steam_appid="1245620")
    biblioteca.importar([_titulo()])
    loja.get("playstation_PPSA01234_00").steam_appid = "1245620"
    reinstalado = jogo(loja, 2, steam_appid="1245620")

    assert ligar_zerado(reinstalado) is True
    assert loja.get(zerado.game_id) is None
    assert reinstalado.status == "beaten"


def test_zerado_do_console_nao_passa_para_o_jogo_do_pc(loja):
    biblioteca.importar([_titulo()])
    do_ps = loja.get("playstation_PPSA01234_00")
    do_ps.steam_appid, do_ps.status = "1245620", "beaten"
    do_ps.remove_game()

    assert ligar_zerado(jogo(loja, 2, steam_appid="1245620")) is False
    assert loja.get(do_ps.game_id) is do_ps


def test_sem_conquistas_do_pc(loja, monkeypatch):
    monkeypatch.setattr(fontes, "_da_steam", lambda _game: fontes.Fonte(fontes.STEAM, "1245620"))
    assert fontes.do_jogo(jogo(loja, 1)) is not None
    biblioteca.importar([_titulo()])
    assert fontes.do_jogo(loja.get("playstation_PPSA01234_00")) is None


def test_backup_restaurado_nao_espera_atalho(tmp_path):
    (tmp_path / "a.json").write_text(json.dumps({"game_id": "playstation_A", "source": "playstation"}), encoding="utf-8")
    (tmp_path / "b.json").write_text(json.dumps({"game_id": "shortcuts_b", "source": "shortcuts"}), encoding="utf-8")
    assert restauracao.ids_que_dependem_de_atalho(tmp_path) == ["shortcuts_b"]


def test_edicao_aceita_o_jogo_sem_executavel(loja):
    biblioteca.importar([_titulo()])
    do_ps = loja.get("playstation_PPSA01234_00")
    assert edicao.validar(edicao.Formulario.do_jogo(do_ps), do_ps) is None
    comum = Jogo({"game_id": "imported_1", "source": "imported", "name": "A", "executable": ""})
    assert edicao.validar(edicao.Formulario.do_jogo(comum), comum) == "O executável não pode ficar vazio."
