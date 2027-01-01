# limpeza_de_cache.py
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""O teto das pastas de imagens que o app baixa de novo se faltarem."""

import hashlib
import logging
import time
from collections.abc import Container
from pathlib import Path

from kyron import shared

TETO = 100 * 1024 * 1024
# O que chegou há pouco fica: pode ser de um jogo que entrou, ou de um download que corre, enquanto a limpeza lia a lista.
RECENTE = 24 * 60 * 60


def podar_imagens(ids: set[str]) -> None:
    """Os ícones das conquistas e as capas da PSN, na abertura. ``ids``: os jogos da store, removidos inclusive."""
    # Aqui dentro: os dois lados importam metade do app.
    from kyron.conquistas import catalogo, fontes, historico  # noqa: PLC0415
    from kyron.playstation import capas, dados  # noqa: PLC0415

    icones = set()
    for game_id in ids:
        if (fonte := fontes.Fonte.de_texto(historico.fonte(game_id))) is None:
            continue
        if (guardado := catalogo.em_cache(fontes.chave_do_catalogo(fonte))) is not None:
            icones.update(origem for info in guardado.conquistas for origem in (info.icone, info.icone_cinza))
    # O nome com que `icones` guarda cada um.
    podar(shared.conquistas_cache_dir / "icones", {hashlib.sha1(origem.encode("utf-8")).hexdigest() for origem in icones})

    # Uma leitura só: sem ela não se sabe o que está em uso, e nada sai.
    if (guardados := dados.guardados()) is not None:
        podar(capas.pasta(), {*ids, *(capas.nome(titulo["imagem"]) for titulo in guardados["titulos"].values())})


def podar(pasta: Path, em_uso: Container[str], teto: int = TETO) -> None:
    """Apaga os arquivos mais antigos de ``pasta`` até ela caber em ``teto``, e todo ``.tmp`` abandonado.

    ``em_uso`` são os nomes sem extensão do que a biblioteca ainda mostra: esses e os recentes ficam, mesmo que o teto não seja alcançado.
    Roda numa thread; um arquivo preso fica para a próxima.
    """
    arquivos, total, limite = [], 0, time.time() - RECENTE
    for arquivo in list(pasta.glob("*")):
        try:
            if not arquivo.is_file():
                continue
            dados = arquivo.stat()
            if arquivo.suffix == ".tmp":
                if dados.st_mtime < limite:
                    arquivo.unlink()
                continue
        except OSError:
            continue
        total += dados.st_size
        if arquivo.stem not in em_uso and dados.st_mtime < limite:
            arquivos.append((dados.st_mtime, dados.st_size, arquivo))
    for _quando, tamanho, arquivo in sorted(arquivos, key=lambda item: item[0]):
        if total <= teto:
            return
        try:
            arquivo.unlink()
            total -= tamanho
        except OSError as erro:
            logging.debug("Cache %s não apagado: %s", arquivo.name, erro)
