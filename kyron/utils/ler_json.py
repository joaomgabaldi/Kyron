# ler_json.py
#
# Copyright 2026 joaomgabaldi
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""Arquivos do app lidos mesmo quando o ``replace`` de outra thread, ou o antivírus, cruza.

No Windows, abrir o arquivo no instante da troca dá ``PermissionError``; a leitura seguinte passa.

Quem chama separa três falhas, porque só a primeira quer dizer "vazio":

- ``FileNotFoundError``: não existe;
- outro ``OSError``: não foi possível ler agora. O conteúdo continua lá: não grave por cima nem o trate como vazio;
- ``ValueError`` ou ``RecursionError``: lido, mas estragado (não é UTF-8, não é JSON, ou é aninhado demais).
"""

import json
from pathlib import Path
from typing import Any

from kyron.utils.gravar_atomico import insistir


def ler_texto(caminho: Path) -> str:
    """O conteúdo em UTF-8. Levanta ``OSError`` ou ``ValueError``."""

    def ler() -> str:
        with caminho.open(encoding="utf-8") as arquivo:
            return arquivo.read()

    return insistir(ler)


def ler_json(caminho: Path) -> Any:
    """O JSON do arquivo. Levanta ``OSError``, ``ValueError`` ou ``RecursionError``."""
    return json.loads(ler_texto(caminho))
