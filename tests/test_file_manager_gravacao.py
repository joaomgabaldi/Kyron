import json
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from kyron import shared
from kyron.jogo import Jogo
from kyron.modelos.avisos import FilaDeAvisos
from kyron.store.managers import async_manager, file_manager
from kyron.store.managers.file_manager import FileManager


def test_gravacao_do_jogo_tenta_de_novo_no_arquivo_preso(app_dirs, monkeypatch):
    jogo = Jogo({"source": "shortcuts", "game_id": "shortcuts_p", "name": "P", "executable": "x", "added": 0})
    original = Path.replace
    chamadas = []

    def preso(self, alvo):
        chamadas.append(self)
        if len(chamadas) == 1:
            raise PermissionError(13, "preso pelo antivírus")
        return original(self, alvo)

    monkeypatch.setattr(Path, "replace", preso)
    monkeypatch.setattr("kyron.utils.gravar_atomico._PAUSA", 0)

    FileManager().main(jogo, {})
    async_manager.esperar_gravacoes()

    assert len(chamadas) == 2
    assert json.loads((shared.games_dir / "shortcuts_p.json").read_text(encoding="utf-8"))["name"] == "P"
    assert [p.name for p in shared.games_dir.iterdir()] == ["shortcuts_p.json"]


def test_gravacoes_do_mesmo_jogo_saem_em_ordem():
    assert async_manager._gravacao._max_workers == 1


def _jogo(numero=1, **campos):
    return Jogo({"source": "shortcuts", "game_id": f"shortcuts_{numero}", "name": f"Jogo {numero}", "executable": "x", "added": 0, **campos})


def _gravado(numero=1):
    async_manager.esperar_gravacoes()
    return json.loads((shared.games_dir / f"shortcuts_{numero}.json").read_text(encoding="utf-8"))


@pytest.fixture
def disco(monkeypatch):
    """O `gravar_atomico` do gravador: ``cheio`` o faz falhar, e ``vez`` segura cada gravação até ser liberada."""
    real = file_manager.gravar_atomico
    estado = SimpleNamespace(cheio=False, vez=threading.Event(), gravou=[])
    estado.vez.set()

    def gravar(destino, conteudo):
        assert estado.vez.wait(10)
        if estado.cheio:
            raise OSError(28, "disco cheio")
        estado.gravou.append(destino.stem)
        real(destino, conteudo)

    monkeypatch.setattr(file_manager, "gravar_atomico", gravar)
    return estado


@pytest.fixture
def avisos(monkeypatch, app_qt):  # noqa: ARG001
    fila = FilaDeAvisos()
    textos = []
    monkeypatch.setattr(file_manager, "_ESPERA_DO_AVISO_MS", 0)
    monkeypatch.setattr(fila, "adicionar", lambda texto, *_a, **_k: textos.append(texto))
    monkeypatch.setattr(shared, "aplicativo", SimpleNamespace(avisos=fila), raising=False)
    return textos


def test_edicao_durante_a_gravacao_da_importacao_fica_no_disco(store, disco):
    store.add_manager(FileManager())
    disco.vez.clear()  # o arquivo preso segura a gravação da importação
    jogo = _jogo()
    store.add_game(jogo, {})
    jogo.notes = "capítulo 7"
    jogo.save()
    disco.vez.set()
    assert _gravado()["notes"] == "capítulo 7"


def test_varios_saves_seguidos_gravam_so_o_ultimo(store, disco):
    store.add_manager(FileManager(), in_pipeline=False)
    jogo, outro = _jogo(), _jogo(2)
    for um in (jogo, outro):
        store.add_game(um, {}, run_pipeline=False)
    disco.vez.clear()
    outro.save()  # ocupa a fila
    for nota in range(5):
        jogo.rating = nota
        jogo.save()
    disco.vez.set()
    assert _gravado()["rating"] == 4
    assert disco.gravou == ["shortcuts_2", "shortcuts_1"]


def test_o_pipeline_so_avanca_com_o_registro_no_disco(app_qt, flush_idle):  # noqa: ARG001
    visto = []
    FileManager().process_game(_jogo(), {}, lambda _m: visto.append((shared.games_dir / "shortcuts_1.json").is_file()))
    async_manager.esperar_gravacoes()
    flush_idle()
    assert visto == [True]


def test_falha_ao_gravar_avisa_uma_vez_e_a_proxima_gravacao_tenta_de_novo(store, disco, avisos, flush_idle):
    store.add_manager(FileManager(), in_pipeline=False)
    jogo, outro = _jogo(), _jogo(2)
    for um in (jogo, outro):
        store.add_game(um, {}, run_pipeline=False)
    disco.cheio = True
    for nota in (1, 2):
        jogo.rating = nota
        jogo.save()
        async_manager.esperar_gravacoes()
        flush_idle()
    assert avisos == ["Não foi possível salvar as alterações de Jogo 1."]

    disco.cheio = False
    outro.save()
    assert _gravado(1)["rating"] == 2
    flush_idle()

    disco.cheio = True  # outra falha, depois de o disco voltar: outro aviso
    jogo.save()
    async_manager.esperar_gravacoes()
    flush_idle()
    assert len(avisos) == 2


def test_falhas_de_muitos_jogos_viram_um_aviso_so(store, disco, avisos, flush_idle):
    store.add_manager(FileManager(), in_pipeline=False)
    disco.cheio = True
    for numero in range(1, 31):
        store.add_game(_jogo(numero), {}, run_pipeline=False)
        store.get(f"shortcuts_{numero}").save()
    async_manager.esperar_gravacoes()
    flush_idle()
    assert avisos == ["Não foi possível salvar as alterações de 30 jogos."]


@pytest.fixture
def filas_proprias(monkeypatch):
    """As filas deste teste, que ele pode encerrar."""
    from concurrent.futures import ThreadPoolExecutor  # noqa: PLC0415

    monkeypatch.setattr(async_manager, "_rede", async_manager._PoolDaemon(1, "teste"))  # noqa: SLF001
    monkeypatch.setattr(async_manager, "_gravacao", ThreadPoolExecutor(max_workers=1))


def test_o_que_nem_o_fechamento_gravou_e_dito_na_proxima_abertura(store, disco, filas_proprias):  # noqa: ARG001
    from kyron import app as modulo_app  # noqa: PLC0415
    from tests.apoio_aplicativo import AplicativoAnotado  # noqa: PLC0415

    store.add_manager(FileManager(), in_pipeline=False)
    jogo = _jogo()
    store.add_game(jogo, {}, run_pipeline=False)
    disco.cheio = True
    jogo.save()
    async_manager.encerrar()

    for dialogos in ([("Alterações não salvas", "Não foi possível salvar as alterações de Jogo 1.")], []):
        aplicativo = AplicativoAnotado()
        modulo_app._avisos_da_abertura(aplicativo, False)  # noqa: SLF001
        assert aplicativo.dialogos == dialogos


def test_gravacao_pedida_com_a_fila_ja_encerrando_espera_a_mais_velha(store, filas_proprias, monkeypatch):  # noqa: ARG001
    gravou, comecou = [], threading.Event()

    def gravar(_destino, conteudo):
        notas = json.loads(conteudo)["notes"]
        if notas == "velha":
            comecou.set()
            time.sleep(0.2)
        gravou.append(notas)

    monkeypatch.setattr(file_manager, "gravar_atomico", gravar)
    store.add_manager(FileManager(), in_pipeline=False)
    jogo = _jogo(notes="velha")
    store.add_game(jogo, {}, run_pipeline=False)
    jogo.save()
    assert comecou.wait(10)
    async_manager._gravacao.shutdown(wait=False)  # noqa: SLF001
    jogo.notes = "nova"
    jogo.save()
    assert gravou == ["velha", "nova"]


def test_o_que_nao_gravou_e_tentado_no_fechamento(store, disco, filas_proprias):  # noqa: ARG001
    store.add_manager(FileManager(), in_pipeline=False)
    jogo = _jogo(rating=3)
    store.add_game(jogo, {}, run_pipeline=False)
    disco.cheio = True
    jogo.save()
    async_manager.esperar_gravacoes()
    disco.cheio = False
    async_manager.encerrar()
    assert _gravado()["rating"] == 3


def test_o_jogo_excluido_que_nao_gravou_nao_volta(store, disco):
    store.add_manager(FileManager(), in_pipeline=False)
    jogo, outro = _jogo(), _jogo(2)
    for um in (jogo, outro):
        store.add_game(um, {}, run_pipeline=False)
    disco.cheio = True
    jogo.save()
    async_manager.esperar_gravacoes()
    store.excluir(jogo)
    disco.cheio = False
    outro.save()
    assert _gravado(2)["name"] == "Jogo 2"
    assert not (shared.games_dir / "shortcuts_1.json").exists()
