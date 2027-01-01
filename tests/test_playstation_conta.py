"""A conta PSN: NPSSO colado, guarda com DPAPI, chave girada, desconexão sem apagar os dados."""

import json
import logging
import time

import pytest

from kyron import shared
from kyron.conquistas import conta_da_loja
from kyron.playstation import api, conta, dados

_NPSSO = "NPSSOSECRETO" + "x" * 52
_ID = "1234567890123456789"


@pytest.fixture(autouse=True)
def limpa(monkeypatch):
    monkeypatch.setattr(conta._conta, "_sessao", None)
    monkeypatch.setattr(conta._conta, "_avisou", False)
    monkeypatch.setattr(conta._conta, "_sem_gravar", False)
    monkeypatch.setattr(conta._conta, "_ouvintes", [])
    monkeypatch.setattr(conta_da_loja, "na_thread_principal", lambda funcao, *args: funcao(*args))


def _tokens(renovacao="RENOVACAO-SECRETA", acesso="ACESSO-SECRETO", vence=3600, renovacao_vence=864000):
    agora = time.time()
    return api.Tokens(acesso, renovacao, agora + vence, agora + renovacao_vence)


@pytest.fixture
def sony(monkeypatch):
    """A Sony falsa: aceita o NPSSO e devolve tokens e conta."""
    chamadas = []
    monkeypatch.setattr(conta.api, "codigo_do_npsso", lambda npsso: chamadas.append(("codigo", npsso)) or "CODIGO-SECRETO")
    monkeypatch.setattr(conta.api, "tokens_do_codigo", lambda codigo: chamadas.append(("tokens", codigo)) or _tokens())
    monkeypatch.setattr(conta.api, "id_e_nome", lambda acesso: chamadas.append(("perfil", acesso)) or (_ID, "Jogador"))
    return chamadas


def _arquivo():
    return shared.contas_dir / "playstation.json"


def test_conectar_grava_so_a_renovacao_cifrada(sony):
    conta.conectar(_NPSSO)
    assert conta.conectada() and conta.nome() == "Jogador" and conta.id_da_conta() == _ID
    texto = _arquivo().read_text(encoding="utf-8")
    for segredo in ("RENOVACAO-SECRETA", "ACESSO-SECRETO", "CODIGO-SECRETO", "NPSSOSECRETO", _ID, "Jogador"):
        assert segredo not in texto
    assert list(json.loads(texto)) == ["cifrado"]
    # Relida do disco, a conta volta com o que foi guardado (e sem o token de acesso).
    conta._conta._sessao = None
    conta.carregar()
    assert conta.conectada() and conta.nome() == "Jogador" and conta.id_da_conta() == _ID
    assert conta._conta._sessao.renovacao == "RENOVACAO-SECRETA" and conta._conta._sessao.acesso is None


def test_conectar_marca_partida(sony, monkeypatch):
    marcadas = []
    monkeypatch.setattr(conta.dados, "marcar_partida", lambda id_, nome: marcadas.append((id_, nome)) or True)
    conta.conectar(_NPSSO)
    conta.conectar(_NPSSO)  # reconexão
    assert marcadas == [(_ID, "Jogador"), (_ID, "Jogador")]


def test_a_partida_e_marcada_antes_de_gravar_a_conta(sony, monkeypatch):
    """O app pode morrer entre os dois: com a conta gravada e sem a marca, o tempo do intervalo viraria sessão."""
    ordem = []
    salvar = conta._conta._salvar
    monkeypatch.setattr(conta.dados, "marcar_partida", lambda *_a: ordem.append("partida") or True)
    monkeypatch.setattr(conta._conta, "_salvar", lambda sessao: ordem.append("conta") or salvar(sessao))
    conta.conectar(_NPSSO)
    assert ordem == ["partida", "conta"]


def test_conectar_npsso_recusado(monkeypatch):
    def recusa(_npsso):
        raise api.NpssoRecusado()

    monkeypatch.setattr(conta.api, "codigo_do_npsso", recusa)
    with pytest.raises(api.NpssoRecusado):
        conta.conectar(_NPSSO)
    assert not conta.conectada() and not _arquivo().exists()


def test_conectar_que_nao_grava_levanta(sony, monkeypatch):
    monkeypatch.setattr(conta_da_loja.dpapi, "proteger", lambda _dados: None)
    with pytest.raises(OSError):
        conta.conectar(_NPSSO)
    assert not conta.conectada()


def test_autorizacao_usa_o_token_e_renova_gravando_a_chave_nova(sony, monkeypatch):
    conta.conectar(_NPSSO)
    assert conta.autorizacao() == "ACESSO-SECRETO"
    renovadas = []
    monkeypatch.setattr(
        conta.api, "renovar", lambda r: renovadas.append(r) or _tokens(renovacao="NOVA-RENOVACAO", acesso="NOVO-ACESSO")
    )
    assert conta.autorizacao(forcar=True) == "NOVO-ACESSO"
    assert renovadas == ["RENOVACAO-SECRETA"]
    conta._conta._sessao = None
    conta.carregar()
    assert conta._conta._sessao.renovacao == "NOVA-RENOVACAO"


def test_autorizacao_perto_de_vencer_renova(sony, monkeypatch):
    monkeypatch.setattr(conta.api, "tokens_do_codigo", lambda _c: _tokens(vence=60))
    conta.conectar(_NPSSO)
    monkeypatch.setattr(conta.api, "renovar", lambda _r: _tokens(acesso="NOVO-ACESSO"))
    assert conta.autorizacao() == "NOVO-ACESSO"


def test_falha_de_rede_na_renovacao_nao_desconecta(sony, monkeypatch):
    conta.conectar(_NPSSO)

    def cai(_r):
        raise api.requests.ConnectionError("x")

    monkeypatch.setattr(conta.api, "renovar", cai)
    assert conta.autorizacao(forcar=True) is None
    assert conta.conectada()


def _negado():
    resposta = api.requests.Response()
    resposta.status_code = 400
    raise api.requests.HTTPError(response=resposta)


def test_relogio_adiantado_nao_desconecta_sem_perguntar_a_sony(sony, monkeypatch):
    conta.conectar(_NPSSO)
    monkeypatch.setattr(conta.api, "renovar", lambda _r: _tokens(acesso="NOVO-ACESSO"))
    agora = time.time()
    monkeypatch.setattr(time, "time", lambda: agora + 30 * 86400)
    assert conta.autorizacao() == "NOVO-ACESSO"
    assert conta.conectada() and _arquivo().exists()


def test_sem_gravar_o_ponto_de_partida_nao_conecta(sony, monkeypatch):
    """Conectada sem a marca, o tempo do período desconectado viraria uma sessão de hoje."""
    monkeypatch.setattr(dados, "gravar_atomico", lambda *_a: (_ for _ in ()).throw(PermissionError("preso")))
    with pytest.raises(OSError):
        conta.conectar(_NPSSO)
    assert not conta.conectada() and not _arquivo().exists()


@pytest.mark.parametrize("motivo", ["recusada", "vencida"])
def test_renovacao_recusada_desconecta_e_mantem_dados(sony, monkeypatch, motivo):
    conta.conectar(_NPSSO)
    assert dados._caminho().exists()
    antes = dados._caminho().read_bytes()
    avisos = []
    monkeypatch.setattr(shared, "aplicativo", type("A", (), {"avisos": type("V", (), {"adicionar": staticmethod(avisos.append)})()})(), raising=False)
    ouvidos = []
    conta.ao_mudar(lambda: ouvidos.append(1))

    def recusa(_r):
        raise api.RenovacaoRecusada()

    monkeypatch.setattr(conta.api, "renovar", recusa)
    if motivo == "vencida":
        # Um 400 sem o código da recusa: sozinho, não desconecta; com a chave já vencida, não há o que esperar.
        monkeypatch.setattr(conta.api, "renovar", lambda _r: _negado())
        assert conta.autorizacao(forcar=True) is None and conta.conectada()
        avisos.clear()
        conta._conta._sessao.renovacao_vence = time.time() - 1
    assert conta.autorizacao(forcar=True) is None
    assert not conta.conectada() and not _arquivo().exists()
    assert avisos == ["A conta PlayStation foi desconectada. Entre novamente para atualizar os jogos, o tempo de jogo e os troféus."]
    assert ouvidos == [1]
    assert dados._caminho().read_bytes() == antes


def test_sair_nao_apaga_dados(sony):
    conta.conectar(_NPSSO)
    antes = dados._caminho().read_bytes()
    conta.sair()
    assert not conta.conectada() and not _arquivo().exists()
    assert dados._caminho().read_bytes() == antes


@pytest.mark.parametrize("conteudo", ["", "{", '{"cifrado": "!!"}', '{"cifrado": "QUJD"}', "[]"])
def test_carregar_ilegivel_fica_desconectada(conteudo):
    _arquivo().parent.mkdir(parents=True, exist_ok=True)
    _arquivo().write_text(conteudo, encoding="utf-8")
    conta.carregar()
    assert not conta.conectada()


def test_nada_secreto_no_log(sony, monkeypatch, caplog):
    caplog.set_level(logging.DEBUG)
    conta.conectar(_NPSSO)

    def recusa(_r):
        raise api.RenovacaoRecusada()

    monkeypatch.setattr(conta.api, "renovar", lambda _r: (_ for _ in ()).throw(api.requests.ConnectionError("RENOVACAO-SECRETA")))
    conta.autorizacao(forcar=True)
    monkeypatch.setattr(conta.api, "renovar", recusa)
    conta.autorizacao(forcar=True)
    conta.conectar(_NPSSO)
    conta.sair()
    for segredo in ("RENOVACAO-SECRETA", "ACESSO-SECRETO", "CODIGO-SECRETO", "NPSSOSECRETO", _ID):
        assert segredo not in caplog.text


def _disco_falha(monkeypatch):
    proteger = conta_da_loja.dpapi.proteger
    falha = {"sim": True}
    monkeypatch.setattr(conta_da_loja.dpapi, "proteger", lambda d: None if falha["sim"] else proteger(d))
    return falha


def test_chave_girada_que_nao_gravou_e_gravada_ao_fechar(sony, monkeypatch):
    """A Sony invalida a chave antiga: a nova que não coube no disco é regravada depois (`gravar_pendente`)."""
    conta.conectar(_NPSSO)
    falha = _disco_falha(monkeypatch)
    monkeypatch.setattr(conta.api, "renovar", lambda _r: _tokens(renovacao="R2", acesso="A2"))
    assert conta.autorizacao(forcar=True) == "A2"
    assert conta._conta._sem_gravar and conta.gravar_pendente() is False
    falha["sim"] = False
    assert conta.gravar_pendente() is True and not conta._conta._sem_gravar
    conta._conta._sessao = None
    conta.carregar()
    assert conta._conta._sessao.renovacao == "R2"


def test_renovacao_seguinte_regrava_a_chave_pendente(sony, monkeypatch):
    conta.conectar(_NPSSO)
    falha = _disco_falha(monkeypatch)
    novas = iter([_tokens(renovacao="R2", acesso="A2"), _tokens(renovacao="R3", acesso="A3")])
    monkeypatch.setattr(conta.api, "renovar", lambda _r: next(novas))
    conta.autorizacao(forcar=True)
    falha["sim"] = False
    assert conta.autorizacao(forcar=True) == "A3" and not conta._conta._sem_gravar
    conta._conta._sessao = None
    conta.carregar()
    assert conta._conta._sessao.renovacao == "R3"


def test_desconectar_e_conectar_zeram_a_gravacao_pendente(sony, monkeypatch):
    conta.conectar(_NPSSO)
    monkeypatch.setattr(conta._conta, "_sem_gravar", True)
    conta.sair()
    assert not conta._conta._sem_gravar
    monkeypatch.setattr(conta._conta, "_sem_gravar", True)
    conta.conectar(_NPSSO)
    assert not conta._conta._sem_gravar


def test_recusado_ja_trocado_nao_gira_a_chave_de_novo(sony, monkeypatch):
    """Dois 401 com o mesmo token: o segundo recebe o token novo, sem gastar outra chave."""
    conta.conectar(_NPSSO)
    renovadas = []
    monkeypatch.setattr(conta.api, "renovar", lambda r: renovadas.append(r) or _tokens(renovacao="R2", acesso="A2"))
    assert conta.autorizacao(True, recusado="ACESSO-SECRETO") == "A2"
    assert conta.autorizacao(True, recusado="ACESSO-SECRETO") == "A2"
    assert renovadas == ["RENOVACAO-SECRETA"]


def test_repr_nao_mostra_o_token(sony):
    conta.conectar(_NPSSO)
    assert "ACESSO-SECRETO" not in repr(conta._conta._sessao.acesso)
    assert "RENOVACAO-SECRETA" not in repr(conta._conta._sessao)
