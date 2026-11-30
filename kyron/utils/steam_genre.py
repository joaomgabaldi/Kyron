# steam_genre.py
#
# Copyright 2026 joaomgabaldi
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program.  If not, see <http://www.gnu.org/licenses/>.
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""Escolhe um único gênero para mostrar de um jogo.

O campo `genres` do appdetails é vago demais ("Action" para Call of Duty, Doom e Hades); as tags dos usuários dizem
o que o jogo é, mas misturam gêneros com cenário, humor, estilo e número de jogadores. Por isso as tags passam pela
tabela abaixo (uma lista de permissão, não um ranking) e vence a primeira *listada* por voto; sem nenhuma, o `genres` é o recurso.
"""

from typing import Iterable, Optional

# Faltam de propósito as tags amplas ("Ação", "RPG", "Indie"...): duplicam o `genres` e, sendo as mais votadas, enterrariam a tag específica logo abaixo.
GENRE_TAGS = {
    # Tiro
    1663: _("Tiro em Primeira Pessoa (FPS)"),
    3814: _("Tiro em Terceira Pessoa"),
    5547: _("Tiro em Arena"),
    620519: _("Tiro de Heróis"),
    1199779: _("Tiro de Extração"),
    353880: _("Tiro com Saques"),
    4637: _("Shoot 'em up"),
    4885: _("Inferno de Balas"),
    176981: _("Battle Royale"),
    1774: _("Tiro"),
    # Ação
    4106: _("Ação / Aventura"),
    1646: _("Hack and Slash"),
    4158: _("Porradaria"),
    323922: _("Musou"),
    1743: _("Luta"),
    4736: _("Luta 2D"),
    6506: _("Luta 3D"),
    1687: _("Furtivo"),
    1773: _("Arcade"),
    # Plataforma
    5379: _("Plataforma 2D"),
    5395: _("Plataforma 3D"),
    3877: _("Plataforma de Precisão"),
    5537: _("Plataforma com Quebra-Cabeça"),
    1628: _("Metroidvania"),
    1625: _("Plataforma"),
    # RPG
    4231: _("RPG de Ação"),
    4434: _("JRPG"),
    4474: _("CRPG"),
    21725: _("RPG Tático"),
    17305: _("RPG de Estratégia"),
    10695: _("RPG de Grupos"),
    1754: _("MMORPG"),
    29482: _("Soulslike"),
    # Roguelike
    1716: _("Roguelike"),
    3959: _("Roguelite"),
    42804: _("Roguelike de Ação"),
    1091588: _("Montagem de Decks Roguelike"),
    1720: _("Explorador de Calabouços"),
    198631: _("Calabouço Misterioso"),
    # Estratégia e tática
    1676: _("Estratégia em Tempo Real (RTS)"),
    1741: _("Estratégia em Turnos"),
    4364: _("Grande Estratégia"),
    1670: _("4X"),
    14139: _("Tática por Turnos"),
    3813: _("Tática em Tempo Real"),
    1645: _("Defesa de Torres"),
    4684: _("Jogo de Guerra"),
    1718: _("MOBA"),
    # Simulação e gestão
    1100687: _("Simulador Automobilístico"),
    16598: _("Simulador Espacial"),
    87918: _("Simulador Rural"),
    220585: _("Simulador de Colônias"),
    9204: _("Simulador Imersivo"),
    5900: _("Simulador de Caminhada"),
    35079: _("Simulador de Emprego"),
    9551: _("Simulador de Encontros"),
    10235: _("Simulador de Vida Real"),
    255534: _("Automação"),
    4328: _("Construção de Cidades"),
    5300: _("Jogo de Divindade"),
    12472: _("Gerenciamento"),
    # Corrida e veículos
    4102: _("Corrida com Combate"),
    11104: _("Combate com Veículos"),
    4994: _("Combate Naval"),
    15045: _("Voo"),
    # Terror e sobrevivência
    3978: _("Terror de Sobrevivência"),
    1721: _("Terror Psicológico"),
    1667: _("Terror"),
    1100689: _("Sobrevivência em Mundo Aberto"),
    1662: _("Sobrevivência"),
    # Raciocínio
    1664: _("Quebra-Cabeça"),
    1665: _("Combinar 3"),
    1730: _("Sokoban"),
    769306: _("Fuja da Sala"),
    6129: _("Lógica"),
    # Cartas e tabuleiro
    9271: _("Jogo de Cartas"),
    32322: _("Montagem de Decks"),
    791774: _("Batalha com Cartas"),
    1084988: _("Batalha Automática"),
    1770: _("Jogo de Tabuleiro"),
    4184: _("Xadrez"),
    6835: _("Pôquer"),
    13070: _("Solitário"),
    745697: _("Dedução Social"),
    # Narrativa
    3799: _("Romance Visual"),
    11014: _("Ficção Interativa"),
    1698: _("Apontar e Clicar"),
    31275: _("Baseado em Texto"),
    # Outros
    1752: _("Ritmo"),
    916648: _("Coleção de Criaturas"),
    379975: _("Clicker"),
    560542: _("Incremental"),
    1036: _("Educativo"),
}

# Tags de mecânica que o jogo *contém* (GTA V é "Simulador Automobilístico"): só valem quando as outras se esgotam.
VAGUE_GENRE_TAGS = frozenset(
    {
        1774,  # Tiro
        1662,  # Sobrevivência
        1687,  # Furtivo
        1625,  # Plataforma
        12472,  # Gerenciamento
        1773,  # Arcade
        15045,  # Voo
        1100687,  # Simulador Automobilístico
        11104,  # Combate com Veículos
        4994,  # Combate Naval
        6129,  # Lógica
        31275,  # Baseado em Texto
    }
)

# O `genres` mapeado por id, não pela string da Steam: os ids não mudam com o idioma, e a API é inconsistente com maiúsculas.
GENRE_NAMES = {
    "1": _("Ação"),
    "2": _("Estratégia"),
    "3": _("RPG"),
    "4": _("Casual"),
    "9": _("Corrida"),
    "18": _("Esportes"),
    "23": _("Indie"),
    "25": _("Aventura"),
    "28": _("Simulação"),
    "29": _("Multijogador Massivo"),
    "37": _("Free to Play"),
    "54": _("Educativo"),
    "70": _("Acesso Antecipado"),
}

# Dizem como o jogo é vendido, não o que é; último recurso.
WEAK_GENRES = frozenset({"4", "23", "37", "70"})


def pick_genre(genre_ids: Iterable[str], tag_ids: Iterable[int]) -> Optional[str]:
    """O gênero a mostrar, ou None. ``tag_ids`` deve vir na ordem da Steam (votos decrescentes): a escolha depende disso."""
    tag_ids = list(tag_ids)
    for wanted_vague in (False, True):
        for tag_id in tag_ids:
            if (tag_id in VAGUE_GENRE_TAGS) is wanted_vague:
                if name := GENRE_TAGS.get(tag_id):
                    return name

    genre_ids = list(genre_ids)
    for wanted_weak in (False, True):
        for genre_id in genre_ids:
            if (genre_id in WEAK_GENRES) is wanted_weak:
                if name := GENRE_NAMES.get(genre_id):
                    return name
    return None
