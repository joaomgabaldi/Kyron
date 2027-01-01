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


def test_so_o_que_passa_do_maior_total_ja_visto_vira_sessao():
    """A Sony devolve às vezes um total menor, ou zero, e depois o certo: a volta não é tempo jogado."""
    for quando, segundos in enumerate((7200, 6000, 0, 7200, 7800)):
        dados.registrar(_CONTA, [_titulo(segundos=segundos)], _DIA + 60 * quando)
        # O total mostrado é sempre o que a Sony informa.
        assert _por_chave()[f"ps:{_CONTA}:PPSA01234_00"].total == segundos
    assert _por_chave()[f"ps:{_CONTA}:PPSA01234_00"].sessoes == [(_DIA + 240, 600)]


def test_titulo_que_faltou_ao_reconectar_nao_vira_sessao_quando_volta():
    outro = _titulo("CUSA00001_00", 60)
    dados.registrar(_CONTA, [_titulo(segundos=3600), outro], _DIA)
    dados.marcar_partida(_CONTA, "jogador")
    dados.registrar(_CONTA, [outro], _DIA + 86400)
    # O tempo de quando a conta estava desconectada não tem data.
    dados.registrar(_CONTA, [_titulo(segundos=500 * 3600), outro], _DIA + 86400 * 2)
    assert _por_chave()[f"ps:{_CONTA}:PPSA01234_00"].sessoes == []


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
    dados.mesclar([ps], "pc:steam_1245620")
    dados.mesclar(["pc:imported_1"], "pc:steam_1245620")
    assert dados.mesclas() == {ps: "pc:steam_1245620", "pc:imported_1": "pc:steam_1245620"}

    dados.separar(["pc:steam_1245620"])
    # Quem apontava para o separado volta à regra automática; ele fica sozinho.
    assert dados.mesclas() == {"pc:steam_1245620": "solo"}

    # Nomes, chaves sem prefixo e o próprio item não entram.
    dados.mesclar(["Elden Ring"], ps)
    dados.mesclar([ps], "Elden Ring")
    dados.mesclar([ps], ps)
    assert dados.mesclas() == {"pc:steam_1245620": "solo"}


def _escrever(conteudo):
    (shared.app_dir / "playstation.json").write_text(conteudo, encoding="utf-8")


def test_arquivo_de_versao_mais_nova_nao_e_sobrescrito(caplog):
    conteudo = json.dumps({"versao": 99, "contas": {}})
    _escrever(conteudo)
    with caplog.at_level(logging.WARNING):
        assert dados.itens() == dados.itens() == []
        assert dados.registrar(_CONTA, [_titulo()], _DIA) is False
        assert dados.marcar_partida(_CONTA, "jogador") is False
        assert dados.mesclar(["pc:a"], "pc:b") is None
        assert dados.sincronizado_em(_CONTA) is None
    assert (shared.app_dir / "playstation.json").read_text(encoding="utf-8") == conteudo
    assert dados.mesclas() == {}
    assert dados.situacao() == "versao"
    assert len([r for r in caplog.records if "playstation.json" in r.getMessage()]) == 1


@pytest.mark.parametrize("conteudo", ["{nao é json", "[]", '{"versao": "1"}', '{"versao": 1e999}', "[" * 200_000])
def test_arquivo_danificado_e_posto_de_lado_e_a_contagem_recomeca(conteudo):
    _escrever(conteudo)
    assert dados.registrar(_CONTA, [_titulo(segundos=3600)], _DIA) is True
    assert (shared.app_dir / "playstation.json.corrompido").read_text(encoding="utf-8") == conteudo
    dados.registrar(_CONTA, [_titulo(segundos=3660)], _DIA + 60)
    assert _por_chave()[f"ps:{_CONTA}:PPSA01234_00"].sessoes == [(_DIA + 60, 60)]  # a primeira foi só a partida
    assert dados.situacao() == "danificado"  # a pessoa ainda precisa saber


def test_arquivo_preso_nao_e_vazio(monkeypatch):
    dados.registrar(_CONTA, [_titulo()], _DIA)
    with monkeypatch.context() as preso:
        preso.setattr(dados, "ler_json", lambda _caminho: (_ for _ in ()).throw(PermissionError()))
        assert dados.guardados() is None and dados.registrar(_CONTA, [], _DIA + 60) is False
        assert dados.situacao() == "preso"
    assert dados.guardados() is not None and dados.situacao() == ""


def test_numero_absurdo_custa_so_o_campo_ou_o_titulo():
    outro = f"{_CONTA}:CUSA00001_00"
    dados.registrar(_CONTA, [_titulo(), _titulo("CUSA00001_00"), _titulo("CUSA00002_00", vezes=2**70)], _DIA)
    lido = json.loads((shared.app_dir / "playstation.json").read_text(encoding="utf-8"))
    lido["titulos"][outro]["segundos"] = 10**400
    lido["titulos"][f"{_CONTA}:PPSA01234_00"]["primeira"] = float("inf")
    lido["contas"][_CONTA]["sincronizado_em"] = 2**70
    _escrever(json.dumps(lido))
    itens = _por_chave()
    assert set(itens) == {f"ps:{_CONTA}:PPSA01234_00", f"ps:{_CONTA}:CUSA00002_00"}
    assert itens[f"ps:{_CONTA}:PPSA01234_00"].primeira is None
    assert itens[f"ps:{_CONTA}:CUSA00002_00"].vezes == 0
    assert dados.sincronizado_em(_CONTA) == 0


def test_nome_com_meio_caractere_no_arquivo_nao_impede_a_gravacao():
    dados.registrar(_CONTA, [_titulo()], _DIA)
    lido = json.loads((shared.app_dir / "playstation.json").read_text(encoding="utf-8"))
    lido["titulos"][f"{_CONTA}:PPSA01234_00"] |= {"nome": "Jogo \ud83d", "imagem": "https://x/\ud83d"}
    lido["contas"][_CONTA]["nome"] = "\ud83d"
    _escrever(json.dumps(lido))
    assert dados.registrar(_CONTA, [_titulo("CUSA00001_00")], _DIA + 60) is True
    assert _por_chave()[f"ps:{_CONTA}:PPSA01234_00"].nome == "Jogo ?"


def test_mesclar_varios_grava_uma_vez(monkeypatch):
    gravacoes = []
    gravar = dados.gravar_atomico
    monkeypatch.setattr(dados, "gravar_atomico", lambda *a: gravacoes.append(1) or gravar(*a))
    assert dados.mesclar(["pc:a", "pc:b"], "pc:c")["mesclas"] == {"pc:a": "pc:c", "pc:b": "pc:c"}
    assert dados.separar(["pc:a", "pc:b"])["mesclas"] == {"pc:a": "solo", "pc:b": "solo"}
    assert len(gravacoes) == 2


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


def test_segundo_arquivo_danificado_nao_apaga_o_primeiro_guardado():
    for conteudo in ("{um", "{dois"):
        _escrever(conteudo)
        assert dados.guardados()["mesclas"] == {}
    guardados = [p.read_text(encoding="utf-8") for p in shared.app_dir.glob("playstation.json.corrompido*")]
    assert sorted(guardados) == ["{dois", "{um"]
