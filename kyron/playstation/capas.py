# capas.py
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""As capas dos títulos da PSN: baixadas na sincronização, reduzidas e guardadas em ``cache/playstation``.

Fora do backup: uma sincronização as refaz. A imagem vem da Sony e é não confiável: tamanho e dimensões têm teto, e só o
PNG refeito aqui vai para a tela. Roda só em thread (menos ``url``, que apenas procura o arquivo).
"""

import hashlib
import logging
from collections.abc import Callable
from pathlib import Path

import requests
from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QSize, Qt, QUrl
from PySide6.QtGui import QImageReader

from kyron import shared
from kyron.playstation.api import Titulo
from kyron.utils.download import download_bytes
from kyron.utils.gravar_atomico import gravar_atomico

_MAX_BYTES = 10 * 1024 * 1024
_MAX_LADO = 8192
_LADO = 512


def pasta() -> Path:
    return shared.app_dir / "cache" / "playstation"


def nome(imagem: str) -> str:
    """O nome do arquivo, sem a extensão: o hash da URL, para nada do que a Sony manda virar caminho."""
    return hashlib.sha256(imagem.encode()).hexdigest()


def _caminho(imagem: str) -> Path:
    return pasta() / f"{nome(imagem)}.png"


def arquivo(imagem: str) -> Path | None:
    """A capa guardada de ``imagem`` (a URL da Sony), ou ``None`` se ainda não há."""
    caminho = _caminho(imagem)
    return caminho if imagem and caminho.is_file() else None


def url(imagem: str) -> str:
    """A URL ``file:`` da capa guardada, ou "" se ainda não há."""
    caminho = arquivo(imagem)
    return QUrl.fromLocalFile(str(caminho)).toString() if caminho else ""


def _reduzida(corpo: bytes) -> bytes | None:
    """A imagem em PNG com no máximo ``_LADO`` pixels de lado; ``None`` se não é imagem ou tem dimensões absurdas."""
    entrada = QBuffer()
    entrada.setData(QByteArray(corpo))
    entrada.open(QIODevice.OpenModeFlag.ReadOnly)
    leitor = QImageReader(entrada)
    tamanho = leitor.size()  # do cabeçalho, antes de decodificar
    if not tamanho.isValid() or max(tamanho.width(), tamanho.height()) > _MAX_LADO:
        return None
    if max(tamanho.width(), tamanho.height()) > _LADO:
        leitor.setScaledSize(tamanho.scaled(QSize(_LADO, _LADO), Qt.AspectRatioMode.KeepAspectRatio))
    figura = leitor.read()
    dados = QByteArray()
    saida = QBuffer(dados)
    saida.open(QIODevice.OpenModeFlag.WriteOnly)
    return bytes(dados) if not figura.isNull() and figura.save(saida, "PNG") else None


def faltam(titulos: list[Titulo]) -> list[str]:
    """As imagens dos títulos que ainda não estão guardadas, sem repetir."""
    return [imagem for imagem in dict.fromkeys(t.imagem for t in titulos if t.imagem) if not _caminho(imagem).is_file()]


def baixar(imagens: list[str], avancar: Callable[[], None]) -> bool:
    """Baixa as capas, uma por vez; devolve se chegou alguma. A que falha fica para a próxima sincronização."""
    chegou = False
    for imagem in imagens:
        destino = _caminho(imagem)
        try:
            if (png := _reduzida(download_bytes(imagem, timeout=15, max_bytes=_MAX_BYTES))) is None:
                logging.info("PSN: capa ilegível")
                continue
            destino.parent.mkdir(parents=True, exist_ok=True)
            gravar_atomico(destino, png)
            chegou = True
        except (requests.RequestException, OSError) as erro:
            # Só o tipo: a mensagem traz a URL.
            logging.info("PSN: capa indisponível (%s)", type(erro).__name__)
        finally:
            avancar()
    return chegou
