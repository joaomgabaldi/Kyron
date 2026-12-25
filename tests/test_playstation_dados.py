"""Os dados do PlayStation em disco: totais por conta, sessões das diferenças e mesclagens."""

import dataclasses
import json
import logging

import pytest

from kyron import shared
from kyron.playstation import dados
from kyron.playstation.api import Titulo

_CONTA = "1234567890"
_OUTRA = "9876543210"
_DIA = 1_800_000_000


def _titulo(title_id="PPSA01234_00", segundos=3600, nome="Elden Ring", plataforma="ps5", vezes=3, primeira=_DIA - 86400 * 30):
    return Titulo(
        title_id=title_id,
        nome=nome,
        plataforma=plataforma,
        imagem="https://image.api.playstation.com/a.png",
        vezes=vezes,
        primeira=primeira,
        ultima=_DIA - 60,
        segundos=segundos,
    )


def _por_chave():
    return {item.chave: item for item in dados.itens()}


def test_primeira_sincronizacao_nao_cria_sessao():
    dados.registrar(_CONTA, [_titulo(segundos=100 * 3600)], _DIA)

    item = _por_chave()[f"ps:{_CONTA}:PPSA01234_00"]
    assert item.total == 100 * 3600
    assert item.sessoes == []
    assert item.nome == "Elden Ring"
    assert item.plataforma == "ps5"
    assert item.vezes == 3
    assert item.status == ""
    assert item.game_id is None
    assert not (shared.app_dir / "playstation_sessions.jsonl").exists()


def test_leitura_da_ultima_sincronizacao():
    assert dados.sincronizado_em(_CONTA) == 0

    assert dados.registrar(_CONTA, [_titulo()], _DIA) is True
    assert dados.sincronizado_em(_CONTA) == _DIA
    assert dados.sincronizado_em(_OUTRA) == 0


def test_diferenca_vira_sessao():
    dados.registrar(_CONTA, [_titulo(segundos=3600)], _DIA)
    dados.registrar(_CONTA, [_titulo(segundos=3600 + 1800)], _DIA + 86400)

    item = _por_chave()[f"ps:{_CONTA}:PPSA01234_00"]
    assert item.total == 5400
    assert item.sessoes == [(_DIA + 86400, 1800)]


def test_titulo_novo_depois_da_partida_vira_sessao():
    dados.registrar(_CONTA, [_titulo()], _DIA)
    dados.registrar(_CONTA, [_titulo(), _titulo("CUSA00001_00", 900, "Bloodborne", "ps4", primeira=_DIA + 5)], _DIA + 60)

    item = _por_chave()[f"ps:{_CONTA}:CUSA00001_00"]
    assert item.sessoes == [(_DIA + 60, 900)]
    assert item.plataforma == "ps4"


@pytest.mark.parametrize("primeira", [_DIA - 1, None])
def test_titulo_antigo_que_so_chegou_agora_nao_vira_sessao(primeira):
    """Faltou na sincronização anterior (teto de páginas, sem duração): o total dele não é de hoje."""
    dados.registrar(_CONTA, [_titulo()], _DIA)
    dados.registrar(_CONTA, [_titulo(), _titulo("CUSA00001_00", 500 * 3600, primeira=primeira)], _DIA + 60)
    item = _por_chave()[f"ps:{_CONTA}:CUSA00001_00"]
    assert (item.total, item.sessoes) == (500 * 3600, [])
    dados.registrar(_CONTA, [_titulo("CUSA00001_00", 500 * 3600 + 90, primeira=primeira)], _DIA + 120)
    assert _por_chave()[f"ps:{_CONTA}:CUSA00001_00"].sessoes == [(_DIA + 120, 90)]


@pytest.mark.parametrize("instante", [-1, 32503680000])
def test_data_fora_do_calendario_no_arquivo_e_ignorada(instante):
    dados.registrar(_CONTA, [dataclasses.replace(_titulo(primeira=instante), ultima=instante)], _DIA)
    item = _por_chave()[f"ps:{_CONTA}:PPSA01234_00"]
    assert (item.primeira, item.ultima) == (None, None)


def test_total_menor_nao_vira_sessao_e_vira_referencia():
    dados.registrar(_CONTA, [_titulo(segundos=7200)], _DIA)
    dados.registrar(_CONTA, [_titulo(segundos=6000)], _DIA + 60)
    dados.registrar(_CONTA, [_titulo(segundos=6600)], _DIA + 120)

    item = _por_chave()[f"ps:{_CONTA}:PPSA01234_00"]
    assert item.total == 6600
    # Só os 600 s acima do total corrigido; a queda não vira sessão negativa nem nula.
    assert item.sessoes == [(_DIA + 120, 600)]


def test_partida_pendente_apos_reconectar():
    dados.registrar(_CONTA, [_titulo(segundos=3600)], _DIA)
    dados.registrar(_CONTA, [_titulo(segundos=4000)], _DIA + 60)

    dados.marcar_partida(_CONTA, "jogador")
    # Jogado enquanto desconectado: não sabemos quando, então não vira sessão.
    dados.registrar(_CONTA, [_titulo(segundos=90000)], _DIA + 86400 * 10)
    dados.registrar(_CONTA, [_titulo(segundos=90060)], _DIA + 86400 * 11)

    item = _por_chave()[f"ps:{_CONTA}:PPSA01234_00"]
    assert item.total == 90060
    assert item.sessoes == [(_DIA + 60, 400), (_DIA + 86400 * 11, 60)]


def test_partida_vazia_nao_consome_o_ponto_de_partida():
    dados.marcar_partida(_CONTA, "jogador")
    # Resposta da PSN sem títulos (fora do formato ou todos recusados): não é a primeira sincronização de verdade.
    dados.registrar(_CONTA, [], _DIA)
    dados.registrar(_CONTA, [_titulo(segundos=100 * 3600)], _DIA + 60)

    item = _por_chave()[f"ps:{_CONTA}:PPSA01234_00"]
    assert item.total == 100 * 3600
    assert item.sessoes == []

    # Ao reconectar, os totais antigos continuam: a resposta vazia também não pode consumir a partida.
    dados.marcar_partida(_CONTA, "jogador")
    dados.registrar(_CONTA, [], _DIA + 120)
    dados.registrar(_CONTA, [_titulo(segundos=200 * 3600)], _DIA + 180)
    assert _por_chave()[f"ps:{_CONTA}:PPSA01234_00"].sessoes == []


def test_duas_contas_somam():
    dados.registrar(_CONTA, [_titulo(segundos=3600)], _DIA)
    dados.registrar(_OUTRA, [_titulo(segundos=1800)], _DIA)
    dados.registrar(_OUTRA, [_titulo(segundos=2000)], _DIA + 60)

    itens = _por_chave()
    assert itens[f"ps:{_CONTA}:PPSA01234_00"].total == 3600
    assert itens[f"ps:{_OUTRA}:PPSA01234_00"].total == 2000
    assert itens[f"ps:{_OUTRA}:PPSA01234_00"].sessoes == [(_DIA + 60, 200)]
    assert itens[f"ps:{_CONTA}:PPSA01234_00"].sessoes == []


def test_mesclar_e_separar_persistem():
    ps = f"ps:{_CONTA}:PPSA01234_00"
    dados.mesclar(ps, "pc:steam_1245620")
    dados.mesclar("pc:imported_1", "pc:steam_1245620")
    assert dados.mesclas() == {ps: "pc:steam_1245620", "pc:imported_1": "pc:steam_1245620"}

    dados.separar("pc:steam_1245620")
    # Quem apontava para o separado volta à regra automática; ele fica sozinho.
    assert dados.mesclas() == {"pc:steam_1245620": "solo"}

    # Nomes, chaves sem prefixo e o próprio item não entram.
    dados.mesclar("Elden Ring", ps)
    dados.mesclar(ps, "Elden Ring")
    dados.mesclar(ps, ps)
    assert dados.mesclas() == {"pc:steam_1245620": "solo"}


def test_arquivo_corrompido_nao_e_sobrescrito(caplog):
    caminho = shared.app_dir / "playstation.json"
    for conteudo in ("{nao é json", json.dumps({"versao": 99, "contas": {}})):
        caminho.write_text(conteudo, encoding="utf-8")
        dados._avisado = False

        with caplog.at_level(logging.WARNING):
            assert dados.itens() == []
            assert dados.itens() == []
            assert dados.registrar(_CONTA, [_titulo()], _DIA) is False
            dados.marcar_partida(_CONTA, "jogador")
            dados.mesclar("pc:a", "pc:b")

        assert caminho.read_text(encoding="utf-8") == conteudo
        assert dados.mesclas() == {}
        assert len([r for r in caplog.records if "playstation.json" in r.getMessage()]) == 1
        caplog.clear()


def test_lixo_no_arquivo_e_nas_sessoes_e_ignorado():
    conta_titulo = f"{_CONTA}:PPSA01234_00"
    (shared.app_dir / "playstation.json").write_text(
        json.dumps(
            {
                "versao": 1,
                "contas": {_CONTA: {"nome": "j", "totais": {"PPSA01234_00": 60}, "partida_pendente": False}, "x y": {}},
                "titulos": {
                    conta_titulo: {"nome": "Elden Ring", "plataforma": "ps5", "segundos": 60, "vezes": "3"},
                    f"{_CONTA}:../x": {"nome": "Mal", "plataforma": "ps5", "segundos": 1},
                    f"{_CONTA}:CUSA1_00": {"nome": "Sem plataforma", "plataforma": "pc", "segundos": 1},
                    "lixo": [],
                },
                "metadados": {"PPSA01234_00": {"genre": "RPG", "release_date": "2022"}},
                "mesclas": {"pc:a": "Elden Ring", "Elden": "pc:a", "pc:b": "solo"},
            }
        ),
        encoding="utf-8",
    )
    (shared.app_dir / "playstation_sessions.jsonl").write_text(
        "\n".join(
            [
                json.dumps({"item": f"ps:{conta_titulo}", "end": _DIA, "seconds": 30}),
                "{cortado",
                json.dumps({"item": f"ps:{conta_titulo}", "end": "x", "seconds": 30}),
                json.dumps({"item": f"ps:{conta_titulo}", "end": _DIA, "seconds": -5}),
                json.dumps({"item": "pc:steam_1", "end": _DIA, "seconds": 30}),
                json.dumps([1, 2]),
            ]
        ),
        encoding="utf-8",
    )

    itens = dados.itens()
    assert [item.chave for item in itens] == [f"ps:{conta_titulo}"]
    item = itens[0]
    assert (item.total, item.vezes, item.genero, item.ano, item.imagem) == (60, 0, None, None, "")
    assert item.sessoes == [(_DIA, 30)]
    assert dados.mesclas() == {"pc:b": "solo"}

    # A linha cortada no fim não come a próxima sessão.
    dados.registrar(_CONTA, [_titulo(segundos=120)], _DIA + 60)
    assert _por_chave()[f"ps:{conta_titulo}"].sessoes == [(_DIA, 30), (_DIA + 60, 60)]
