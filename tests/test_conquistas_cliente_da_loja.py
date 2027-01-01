"""O que os clientes das lojas com conta dividem: falhas separadas, uma renovação por recusa e os índices do cache."""

import contextlib
import json
from types import SimpleNamespace

import pytest
import requests

from kyron import shared
from kyron.conquistas import cliente_da_loja
from kyron.conquistas.cliente_da_loja import Cliente, FalhaDeRede, LojaIndisponivel, RespostaRuim
from kyron.utils import gravar_atomico as gravacao
from tests.apoio_xbox import Resposta


@pytest.fixture
def conta():
    estado = SimpleNamespace(acesso="A0", renovadas=0, conectada=lambda: True, sem_conexao=lambda: False)

    def autorizacao(forcar=False, recusado=None):
        if forcar and recusado == estado.acesso:
            estado.renovadas += 1
            estado.acesso = f"A{estado.renovadas}"
        return estado.acesso

    estado.autorizacao = autorizacao
    return estado


def _cliente(conta, *respostas):
    cliente = Cliente("Loja", conta)
    cliente.limite = contextlib.nullcontext
    fila, cliente.usados = list(respostas), []

    def requisitar(_metodo, _url, **kwargs):
        cliente.usados.append(kwargs.get("headers"))
        resposta = fila.pop(0)
        if isinstance(resposta, Exception):
            raise resposta
        return resposta

    cliente.requisitar = requisitar
    return cliente


def _pedir(cliente):
    return cliente.autorizado("GET", "https://x", lambda acesso: {"a": acesso})


@pytest.mark.parametrize(
    ("resposta", "tipo"),
    [
        (requests.ConnectionError("x"), FalhaDeRede),
        (requests.ConnectTimeout("x"), FalhaDeRede),
        (requests.ReadTimeout("x"), RespostaRuim),
        (requests.exceptions.ChunkedEncodingError("x"), RespostaRuim),
        (Resposta(500), RespostaRuim),
        (Resposta(302), RespostaRuim),
        (Resposta(200), RespostaRuim),  # sem JSON
        (Resposta(429), LojaIndisponivel),
    ],
)
def test_cada_falha_diz_ate_onde_vai(conta, resposta, tipo):
    with pytest.raises(FalhaDeRede) as levantada:
        _pedir(_cliente(conta, resposta))
    assert type(levantada.value) is tipo


def test_4xx_e_so_daquele_pedido(conta):
    assert _pedir(_cliente(conta, Resposta(404))) is None


@pytest.mark.parametrize(("sem_conexao", "tipo"), [(True, FalhaDeRede), (False, LojaIndisponivel)])
def test_renovacao_que_falhou_com_a_conta_conectada(conta, sem_conexao, tipo):
    conta.autorizacao = lambda forcar=False, recusado=None: None
    conta.sem_conexao = lambda: sem_conexao
    with pytest.raises(FalhaDeRede) as levantada:
        _pedir(_cliente(conta))
    assert type(levantada.value) is tipo


def test_recusa_que_persiste_renova_uma_vez_so(conta):
    """O vigia pergunta a cada 15 s: sem o teto, uma loja com defeito gastaria uma chave por consulta."""
    cliente = _cliente(conta, *[Resposta(401)] * 4)
    for _vez in range(3):
        assert _pedir(cliente) is None
    assert conta.renovadas == 1 and [u["a"] for u in cliente.usados] == ["A0", "A1", "A1", "A1"]


def test_pedido_com_credencial_nao_segue_redirecionamento(conta, monkeypatch):
    vistos = []
    monkeypatch.setattr(
        cliente_da_loja.download, "request_capped", lambda *_a, **k: vistos.append(k["allow_redirects"]) or Resposta(200, {})
    )
    Cliente("Loja", conta).requisitar("GET", "https://x")
    assert vistos == [False]


def test_indice_preso_nao_e_gravado_por_cima(conta, monkeypatch):
    cliente = Cliente("Loja", conta)
    cliente.anotar_no_indice("i.json", "a", 1)
    monkeypatch.setattr(gravacao, "_PAUSA", 0)
    arquivo = shared.conquistas_cache_dir / "i.json"
    with monkeypatch.context() as parcial:

        def preso(_caminho):
            raise PermissionError("em uso")

        parcial.setattr(cliente_da_loja, "ler_json", preso)
        cliente.anotar_no_indice("i.json", "b", 2)
    assert json.loads(arquivo.read_text(encoding="utf-8")) == {"a": 1}
    cliente.anotar_no_indice("i.json", "b", 2)
    assert cliente.ler_indice("i.json") == {"a": 1, "b": 2}
