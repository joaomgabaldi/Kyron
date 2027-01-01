# test_copias_da_importacao.py
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""A cópia da biblioteca de antes de cada importação, e a volta a ela."""

import json
import shutil
import zipfile

import pytest

from kyron import shared
from kyron.utils import backup
from kyron.utils import copias_da_importacao as copias
from tests.apoio_acervo import acervo  # noqa: F401  (fixture)


def _retrato():
    """O que a cópia guarda, como está no disco."""
    arquivos = [*shared.games_dir.glob("*"), *(shared.app_dir / nome for nome in copias._SOLTOS)]  # noqa: SLF001
    return {arquivo.name: arquivo.read_bytes() for arquivo in arquivos if arquivo.is_file()}


@pytest.fixture
def biblioteca(app_dirs, write_record):  # noqa: ARG001
    write_record("imported_1", playtime=100)
    write_record("imported_2", playtime=200)
    (shared.app_dir / "sessions.jsonl").write_text("{}\n", encoding="utf-8")
    (shared.app_dir / "playstation.json").write_text('{"versao": 1}', encoding="utf-8")


def _mudar(write_record):
    write_record("imported_1", playtime=1)
    (shared.games_dir / "imported_2.json").unlink()
    write_record("imported_3")
    (shared.app_dir / "sessions.jsonl").unlink()
    (shared.app_dir / "playstation_sessions.jsonl").write_text("nova\n", encoding="utf-8")


def test_volta_inteira_e_o_estado_de_antes_vira_copia(biblioteca, write_record):  # noqa: ARG001
    antes = _retrato()
    nome = copias.guardar().name
    _mudar(write_record)
    (shared.games_dir / "imported_9.json.corrompido").write_bytes(b"?")
    mudado = _retrato()
    copias.restaurar(nome)
    assert _retrato() == mudado, "só na abertura"
    assert copias.aplicar_agendada() is True
    assert _retrato() == antes | {"imported_9.json.corrompido": b"?"}
    assert copias.aplicar_agendada() is None
    # A cópia de antes da volta traz de volta o que havia.
    [de_antes] = [copia for copia in copias.listar() if copia.nome != nome]
    copias.restaurar(de_antes.nome)
    assert copias.aplicar_agendada() is True
    assert _retrato() == mudado
    assert sorted(p.name for p in copias._pasta().iterdir() if p.suffix != ".zip") == []  # noqa: SLF001


def test_falha_no_meio_da_troca_deixa_tudo_como_estava(biblioteca, write_record, monkeypatch):  # noqa: ARG001
    nome = copias.guardar().name
    _mudar(write_record)
    mudado = _retrato()
    real = copias.trocar_insistindo
    for falha_em in range(1, 30):
        copias.restaurar(nome)
        vez = []

        def trocar(origem, destino, falha_em=falha_em, vez=vez):
            vez.append(1)
            if len(vez) == falha_em:
                raise PermissionError("preso")
            real(origem, destino)

        monkeypatch.setattr(copias, "trocar_insistindo", trocar)
        voltou = copias.aplicar_agendada()
        monkeypatch.setattr(copias, "trocar_insistindo", real)
        if voltou:
            assert len(vez) < falha_em  # a troca tem menos passos que isto
            break
        assert copias.falhou is True
        assert _retrato() == mudado, falha_em
    else:
        raise AssertionError("a troca nunca chegou ao fim")


def test_queda_no_meio_da_troca_e_desfeita_na_abertura(biblioteca, write_record, monkeypatch):  # noqa: ARG001
    nome = copias.guardar().name
    _mudar(write_record)
    mudado = _retrato()
    real = copias.trocar_insistindo
    for queda_em in range(2, 30):
        copias.restaurar(nome)
        vez = []

        def trocar(origem, destino, queda_em=queda_em, vez=vez):
            vez.append(1)
            if len(vez) == queda_em:
                raise KeyboardInterrupt
            real(origem, destino)

        monkeypatch.setattr(copias, "trocar_insistindo", trocar)
        try:
            assert copias.aplicar_agendada() is True
            assert queda_em > 6
            break
        except KeyboardInterrupt:
            pass
        finally:
            monkeypatch.setattr(copias, "trocar_insistindo", real)
        copias.aplicar_agendada()
        assert _retrato() == mudado, queda_em


def test_guarda_as_cinco_ultimas(biblioteca):  # noqa: ARG001
    nomes = [copias.guardar().name for _vez in range(7)]
    assert [copia.nome for copia in copias.listar()] == nomes[:1:-1]
    assert {copia.jogos for copia in copias.listar()} == {2}


def _zip_de_fora(entradas):
    copias._pasta().mkdir(exist_ok=True)  # noqa: SLF001
    nome = "2027-01-01_10-00-00.zip"
    with zipfile.ZipFile(copias._pasta() / nome, "w") as arquivo:  # noqa: SLF001
        for entrada, conteudo in entradas.items():
            arquivo.writestr(entrada, conteudo)
    return nome


@pytest.mark.parametrize(
    "entradas",
    [
        {"../fora.json": "{}"},
        {"games/../../fora.json": "{}"},
        {"games/sub/a.json": "{}"},
        {"fitas.json": "{}"},
        {"games/imported_1.json": "{cortado"},
    ],
)
def test_copia_estranha_e_recusada_e_nada_muda(biblioteca, entradas):  # noqa: ARG001
    antes = _retrato()
    with pytest.raises(ValueError):
        copias.restaurar(_zip_de_fora(entradas))
    assert copias.aplicar_agendada() is None and _retrato() == antes


@pytest.mark.parametrize("nome", ["../restaurar.zip", "C:\\x.zip", "", "2027-01-01_10-00-00.zip"])
def test_nome_que_nao_e_de_uma_copia_e_recusado(biblioteca, nome):  # noqa: ARG001
    with pytest.raises((ValueError, OSError)):
        copias.restaurar(nome)
    assert copias.aplicar_agendada() is None


def test_copia_danificada_depois_de_agendada_nao_muda_nada(biblioteca):  # noqa: ARG001
    caminho = copias.guardar()
    copias.restaurar(caminho.name)
    caminho.write_bytes(caminho.read_bytes()[:50])
    antes = _retrato()
    assert copias.aplicar_agendada() is False
    assert _retrato() == antes


# -- Quem a faz --------------------------------------------------------------------------------------------------------


def test_so_a_importacao_que_muda_algo_guarda_uma_copia(acervo):  # noqa: F811
    acervo.atalho("Jogo A", 10)
    acervo.importar()
    assert [copia.jogos for copia in copias.listar()] == [0]
    acervo.importar()
    assert len(copias.listar()) == 1
    acervo.atalho("Jogo B", 20)
    acervo.atalho("Jogo C", 30)
    acervo.importar()
    assert [copia.jogos for copia in copias.listar()] == [1, 0]
    (acervo.pasta / "Jogo A.url").unlink()
    acervo.importar()
    mais_nova = copias.listar()[0]
    assert mais_nova.jogos == 3
    with zipfile.ZipFile(copias._pasta() / mais_nova.nome) as arquivo:  # noqa: SLF001
        assert not any(json.loads(arquivo.read(n))["removed"] for n in arquivo.namelist() if n.startswith("games/"))


def test_falha_na_copia_nao_impede_a_importacao(acervo, monkeypatch, caplog):  # noqa: F811
    monkeypatch.setattr(copias, "guardar", lambda: (_ for _ in ()).throw(OSError(28, "disco cheio")))
    acervo.atalho("Jogo A", 10)
    acervo.importar()
    assert acervo.jogo("Jogo A")
    assert any("cópia de antes da importação" in r.getMessage() for r in caplog.records)


def test_sem_pasta_nao_ha_copias(app_dirs):  # noqa: ARG001
    shutil.rmtree(copias._pasta(), ignore_errors=True)  # noqa: SLF001
    assert copias.listar() == [] and copias.aplicar_agendada() is None


# -- O que não pode se perder na volta -----------------------------------------------------------------------------------


def test_arquivo_alheio_na_pasta_nao_estraga_a_copia_e_fica(biblioteca, write_record):  # noqa: ARG001
    alheio = shared.games_dir / "imported_1 - Copia.json"
    shutil.copy(shared.games_dir / "imported_1.json", alheio)
    copias.restaurar(copias.guardar().name)
    assert copias.aplicar_agendada() is True
    assert alheio.exists() and copias.listar()[0].jogos == 2


def _falhar_em(monkeypatch, quando):
    """Um arquivo preso: a troca cujo par (origem, destino) ``quando`` aceita falha, até ser desfeito."""
    real = copias.trocar_insistindo

    def trocar(origem, destino):
        if quando(origem, destino):
            raise PermissionError("preso")
        real(origem, destino)

    monkeypatch.setattr(copias, "trocar_insistindo", trocar)
    monkeypatch.setattr(backup, "trocar_insistindo", trocar)
    return lambda: [monkeypatch.setattr(modulo, "trocar_insistindo", real) for modulo in (copias, backup)]


def test_falha_no_ultimo_passo_nao_leva_o_registro_posto_de_lado(biblioteca, monkeypatch):  # noqa: ARG001
    nome = copias.guardar().name
    (shared.games_dir / "imported_9.json.corrompido").write_bytes(b"?")
    antes = _retrato()
    copias.restaurar(nome)
    _falhar_em(monkeypatch, lambda _origem, destino: destino.name.startswith("lixo-"))
    assert copias.aplicar_agendada() is False
    assert _retrato() == antes


def test_biblioteca_que_nao_voltou_nao_abre_e_volta_na_tentativa_seguinte(biblioteca, write_record, monkeypatch):  # noqa: ARG001
    nome = copias.guardar().name
    _mudar(write_record)
    mudado = _retrato()
    copias.restaurar(nome)
    # Falha a entrada da cópia e também a devolução do que havia.
    soltar = _falhar_em(monkeypatch, lambda _origem, destino: destino == shared.games_dir)
    assert backup.aplicar_pendente() is False
    assert backup.biblioteca_fora_do_lugar is True
    assert backup.aplicar_pendente() is False and backup.biblioteca_fora_do_lugar is True
    soltar()
    assert backup.aplicar_pendente() is None
    assert backup.biblioteca_fora_do_lugar is False and _retrato() == mudado


def test_pasta_recriada_com_a_devolucao_por_fazer_nao_a_impede(biblioteca):  # noqa: ARG001
    antes = _retrato()
    copias._antes().mkdir(parents=True)  # noqa: SLF001
    shared.games_dir.rename(copias._antes() / "games")  # noqa: SLF001
    shared.games_dir.mkdir()
    (shared.games_dir / "imported_1.json").write_text("{}", encoding="utf-8")
    assert copias.aplicar_agendada() is None
    agora = _retrato()
    assert agora.items() >= antes.items()
    assert [conteudo for nome, conteudo in agora.items() if nome not in antes] == [b"{}"]  # ao lado, com outro nome


def test_as_sessoes_do_playstation_sao_copiadas_antes_dos_totais(biblioteca):  # noqa: ARG001
    (shared.app_dir / "playstation_sessions.jsonl").write_text("{}\n", encoding="utf-8")
    with zipfile.ZipFile(copias.guardar()) as arquivo:
        nomes = arquivo.namelist()
    assert nomes.index("playstation_sessions.jsonl") < nomes.index("playstation.json")
