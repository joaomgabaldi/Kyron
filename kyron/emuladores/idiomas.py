# idiomas.py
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

"""Idiomas aceitos pela Steam, com o nome que a loja em português usa."""

import functools
import re
from typing import Optional

from PySide6.QtCore import QCollator

from kyron import idioma

def N_(texto: str) -> str:
    """Só marca o texto para o extrator de traduções; a tradução é feita onde o nome é mostrado."""
    return texto


# Nomes em português (as chaves de busca de `do_appdetails`); "brazilian" primeiro (o idioma do app), depois por nome.
IDIOMAS: dict[str, str] = {
    "brazilian": N_("Português (Brasil)"),
    "german": N_("Alemão"),
    "arabic": N_("Árabe"),
    "bulgarian": N_("Búlgaro"),
    "schinese": N_("Chinês simplificado"),
    "tchinese": N_("Chinês tradicional"),
    "koreana": N_("Coreano"),
    "danish": N_("Dinamarquês"),
    "latam": N_("Espanhol (América Latina)"),
    "spanish": N_("Espanhol (Espanha)"),
    "finnish": N_("Finlandês"),
    "french": N_("Francês"),
    "greek": N_("Grego"),
    "dutch": N_("Holandês"),
    "hungarian": N_("Húngaro"),
    "indonesian": N_("Indonésio"),
    "english": N_("Inglês"),
    "italian": N_("Italiano"),
    "japanese": N_("Japonês"),
    "norwegian": N_("Norueguês"),
    "polish": N_("Polonês"),
    "portuguese": N_("Português (Portugal)"),
    "romanian": N_("Romeno"),
    "russian": N_("Russo"),
    "swedish": N_("Sueco"),
    "thai": N_("Tailandês"),
    "czech": N_("Tcheco"),
    "turkish": N_("Turco"),
    "ukrainian": N_("Ucraniano"),
    "vietnamese": N_("Vietnamita"),
}


def para_qml() -> list[dict[str, str]]:
    """As opções das telas: ``{codigo, nome}``; o idioma do app primeiro, o resto por ordem alfabética do nome traduzido."""
    do_app = "brazilian" if idioma.atual() == "pt-BR" else "english"
    comparar = QCollator(idioma.qlocale()).compare
    nomes = {codigo: _(nome) for codigo, nome in IDIOMAS.items()}
    resto = sorted((c for c in nomes if c != do_app), key=functools.cmp_to_key(lambda a, b: comparar(nomes[a], nomes[b])))
    return [{"codigo": c, "nome": nomes[c]} for c in (do_app, *resto)]


# Os nomes que a Steam devolve com `l=english`: tabela fixa, não derivada das traduções.
_NOMES_EM_INGLES = {
    "Portuguese - Brazil": "brazilian", "German": "german", "Arabic": "arabic", "Bulgarian": "bulgarian",
    "Simplified Chinese": "schinese", "Traditional Chinese": "tchinese", "Korean": "koreana", "Danish": "danish",
    "Spanish - Latin America": "latam", "Spanish - Spain": "spanish", "Finnish": "finnish", "French": "french",
    "Greek": "greek", "Dutch": "dutch", "Hungarian": "hungarian", "Indonesian": "indonesian", "English": "english",
    "Italian": "italian", "Japanese": "japanese", "Norwegian": "norwegian", "Polish": "polish",
    "Portuguese - Portugal": "portuguese", "Romanian": "romanian", "Russian": "russian", "Swedish": "swedish",
    "Thai": "thai", "Czech": "czech", "Turkish": "turkish", "Ukrainian": "ukrainian", "Vietnamese": "vietnamese",
}  # fmt: skip
_POR_NOME = {nome: codigo for codigo, nome in IDIOMAS.items()} | _NOMES_EM_INGLES


def do_appdetails(texto: str) -> Optional[list[str]]:
    """Os códigos dos idiomas em ``supported_languages`` (em português ou em inglês, conforme o ``l=`` pedido), na ordem; nomes desconhecidos são ignorados.

    ``None`` (desconhecido) quando há texto mas nenhum nome foi reconhecido: a loja mudou o formato, e uma lista vazia barraria todo idioma.
    """
    if not isinstance(texto, str):
        return []
    # A nota final ("*idiomas com suporte total de áudio") vem depois do último <br>.
    lista = re.split(r"<br\s*/?>", texto, maxsplit=1)[0]
    nomes = (re.sub(r"<[^>]*>", "", parte).strip(" *") for parte in lista.split(","))
    codigos = [_POR_NOME[nome] for nome in nomes if nome in _POR_NOME]
    return codigos if codigos or not texto.strip() else None
