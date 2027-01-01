# constantes.py
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""Valores que vários módulos usam. Não importa nada do app, para qualquer módulo poder importá-lo."""

ANIMATED_SUFFIXES = (".gif", ".webp", ".apng")

# Todo sufixo que a capa de um jogo pode ter em `covers_dir`, na ordem em que é procurada.
SUFIXOS_DE_CAPA = (*ANIMATED_SUFFIXES, ".tiff")

# Ano 3000, em segundos: um instante além disso é lixo, e o `fromtimestamp` do Windows recusa os de 3001 em diante.
INSTANTE_MAXIMO = 32503680000
