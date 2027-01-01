# texto.py
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""A comparação de textos do app: a busca, a ordem alfabética e os nomes de jogo passam todos por aqui."""

import unicodedata


def sem_acento_nem_caixa(texto: str) -> str:
    """O texto para comparar, ordenar ou procurar, nunca para mostrar: "Pokémon" e "POKEMON" dão "pokemon".

    Mantém a pontuação, os espaços e os alfabetos não latinos. Numa busca, tire antes os espaços das pontas (``strip``).
    """
    # A caixa por último: a decomposição pode trazer maiúsculas (ℋ → H).
    return "".join(c for c in unicodedata.normalize("NFKD", texto) if not unicodedata.combining(c)).casefold()
