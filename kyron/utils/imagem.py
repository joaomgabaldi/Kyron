# imagem.py
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""Abrir imagens que não foram feitas pelo app: o arquivo pequeno de uma imagem enorme encheria a memória ao ser lido."""

from collections.abc import Iterator
from contextlib import contextmanager
from io import BytesIO
from pathlib import Path
from typing import BinaryIO

from PIL import Image

# 8192 x 8192: cerca de 260 MB em RGBA, o mesmo teto que o Qt impõe ao `QImageReader`.
MAX_PIXELS = 8192 * 8192


class ImagemInvalida(ValueError):
    """O conteúdo não é uma imagem legível, está cortado ou é grande demais."""


@contextmanager
def abrir_imagem(origem: Path | BinaryIO) -> Iterator[Image.Image]:
    """`Image.open` com teto de dimensões, lido do cabeçalho. Levanta ``Image.DecompressionBombError`` acima dele."""
    with Image.open(origem) as imagem:
        if imagem.width * imagem.height > MAX_PIXELS:
            raise Image.DecompressionBombError(f"{imagem.width}x{imagem.height}")
        yield imagem


def conferir(conteudo: bytes) -> tuple[int, int]:
    """O tamanho da imagem baixada, lida inteira: uma página de erro ou um download cortado levanta :class:`ImagemInvalida`."""
    try:
        with abrir_imagem(BytesIO(conteudo)) as imagem:
            imagem.load()
            return imagem.size
    except Exception as erro:  # noqa: BLE001  (o Pillow reclama de cada defeito de um jeito)
        raise ImagemInvalida(str(erro)) from erro
