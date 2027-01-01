# test_pausa_geral.py
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""A pausa que um serviço pede com o 429, com o relógio falso: nenhum teste espera de verdade."""

from email.utils import formatdate
from types import SimpleNamespace

import pytest
import requests

from kyron.utils import pausa_geral


@pytest.fixture
def relogio(monkeypatch):
    estado = SimpleNamespace(agora=1000.0, dormidas=[])

    def dormir(segundos):
        estado.dormidas.append(segundos)
        estado.agora += segundos

    falso = SimpleNamespace(monotonic=lambda: estado.agora, time=lambda: 1_800_000_000 + estado.agora, sleep=dormir)
    monkeypatch.setattr(pausa_geral, "time", falso)
    return estado


def _resposta(status=429, depois=None):
    return SimpleNamespace(status_code=status, headers={} if depois is None else {"Retry-After": depois})


@pytest.mark.parametrize("depois, espera", [("7", 7), (None, pausa_geral.PADRAO), ("logo", pausa_geral.PADRAO), ("-3", 60), ("0", 1)])
def test_espera_o_que_o_servico_pediu(relogio, depois, espera):
    pausa = pausa_geral.PausaGeral()
    pausa.conferir(_resposta(depois=depois))
    pausa.esperar()
    assert sum(relogio.dormidas) == pytest.approx(espera)


def test_espera_ate_uma_data(relogio):
    pausa = pausa_geral.PausaGeral()
    pausa.conferir(_resposta(depois=formatdate(1_800_000_000 + relogio.agora + 30, usegmt=True)))
    pausa.esperar()
    assert sum(relogio.dormidas) == pytest.approx(30)


def test_pausa_longa_nao_prende_a_thread(relogio):
    pausa = pausa_geral.PausaGeral()
    pausa.conferir(_resposta(depois="99999999999999"))
    with pytest.raises(pausa_geral.LimiteAtingido):
        pausa.esperar()
    assert relogio.dormidas == []
    relogio.agora += pausa_geral.MAXIMO  # um valor absurdo não desliga o serviço até o app fechar
    pausa.esperar()


def test_outras_respostas_nao_pausam(relogio):
    pausa = pausa_geral.PausaGeral()
    for resposta in (_resposta(200, "50"), _resposta(503, "50"), None):
        pausa.conferir(resposta)
    pausa.esperar()
    assert relogio.dormidas == []


def test_uma_pausa_nova_nao_encurta_a_que_vale(relogio):
    pausa = pausa_geral.PausaGeral()
    pausa.conferir(_resposta(depois="50"))
    pausa.conferir(_resposta(depois="2"))
    pausa.esperar()
    assert sum(relogio.dormidas) == pytest.approx(50)


def test_quem_espera_na_tela_recebe_o_erro_na_hora(relogio):
    pausa = pausa_geral.PausaGeral()
    pausa.conferir(_resposta(depois="30"))
    with pausa_geral.sem_esperar(), pytest.raises(pausa_geral.LimiteAtingido) as erro:
        pausa.esperar()
    assert relogio.dormidas == []
    assert pausa_geral.aviso_do_limite(erro.value)
    assert pausa_geral.aviso_do_limite(requests.HTTPError(response=_resposta()))  # o 429 que começa a pausa
    assert pausa_geral.aviso_do_limite(requests.ConnectionError()) == ""
    pausa.esperar()  # fora do bloco, a fila volta a esperar
    assert sum(relogio.dormidas) == pytest.approx(30)
