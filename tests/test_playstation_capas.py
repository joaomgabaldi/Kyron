# test_playstation_capas.py
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""As capas dos títulos da PSN: baixadas uma vez, reduzidas e guardadas; uma falha não para as outras."""

import pytest
import requests
from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QUrl
from PySide6.QtGui import QImage

from kyron.playstation import capas
from kyron.playstation.api import Titulo

_A = "https://image.api.playstation.com/a.png"
_B = "https://image.api.playstation.com/b.png"


def _png(largura=1024, altura=1024):
    imagem = QImage(largura, altura, QImage.Format.Format_RGB32)
    imagem.fill(0x3366CC)
    dados = QByteArray()
    saida = QBuffer(dados)
    saida.open(QIODevice.OpenModeFlag.WriteOnly)
    imagem.save(saida, "PNG")
    return bytes(dados)


def _titulo(imagem):
    return Titulo("PPSA01234_00", "Elden Ring", "ps5", imagem, 1, None, None, 60)


@pytest.fixture
def rede(monkeypatch):
    respostas, pedidos = {}, []

    def baixar(url, **_kwargs):
        pedidos.append(url)
        if isinstance(resposta := respostas[url], Exception):
            raise resposta
        return resposta

    monkeypatch.setattr(capas, "download_bytes", baixar)
    return respostas, pedidos


def _baixar(titulos, avancar=lambda: None):
    return capas.baixar(capas.faltam(titulos), avancar)


def test_baixa_reduz_e_guarda(app_qt, rede):
    respostas, _pedidos = rede
    respostas[_A] = _png(1024, 512)
    assert capas.url(_A) == ""

    _baixar([_titulo(_A)])

    guardada = QImage(QUrl(capas.url(_A)).toLocalFile())
    assert (guardada.width(), guardada.height()) == (512, 256)


def test_capa_guardada_nao_e_baixada_de_novo(app_qt, rede):
    respostas, pedidos = rede
    respostas[_A] = _png()
    _baixar([_titulo(_A), _titulo(_A)])
    _baixar([_titulo(_A)])
    assert pedidos == [_A]


@pytest.mark.parametrize("falha", [requests.ConnectionError(_A), b"<html>portal</html>"])
def test_falha_nao_guarda_nada_nem_para_as_outras(app_qt, rede, falha):
    respostas, _pedidos = rede
    respostas.update({_A: falha, _B: _png()})
    avancos = []
    _baixar([_titulo(_A), _titulo(_B)], lambda: avancos.append(True))
    assert len(avancos) == 2
    assert capas.url(_A) == ""
    assert capas.url(_B) != ""


def test_imagem_de_dimensoes_absurdas_e_recusada(app_qt, rede):
    respostas, _pedidos = rede
    respostas[_A] = _png(9000, 1)
    _baixar([_titulo(_A)])
    assert capas.url(_A) == ""


def test_titulo_sem_imagem_nao_pede_nada(app_qt, rede):
    _baixar([_titulo("")])
    assert rede[1] == []
    assert capas.url("") == ""
