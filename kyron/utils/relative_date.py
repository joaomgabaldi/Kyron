# relative_date.py
#
# Copyright 2022-2023 kramo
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

from datetime import datetime
from typing import Any

from kyron.idioma import nome_do_dia, nome_do_mes, primeiro_dia_da_semana
from kyron.utils.constantes import INSTANTE_MAXIMO

def relative_date(timestamp: int) -> Any:  # pylint: disable=too-many-return-statements
    today = datetime.today()
    # Fora do calendário, o `fromtimestamp` do Windows levanta: o registro é saneado na carga, mas a data pode vir de outro lugar.
    date = datetime.fromtimestamp(min(max(timestamp, 0), INSTANTE_MAXIMO - 1))
    # Dias de calendário, não períodos de 24 h; o futuro (relógio errado) vira 0 em vez de cair no dia da semana.
    days_no = max(0, (today.date() - date.date()).days)

    # Minúsculas: o valor sempre segue um rótulo com dois-pontos ("Jogado por último: hoje").
    if days_no == 0:
        return _("hoje")
    if days_no == 1:
        return _("ontem")
    # Quantos dias da semana já passaram, na mesma semana do Tempo de jogo.
    if days_no <= (day_of_week := (today.isoweekday() - primeiro_dia_da_semana()) % 7):
        return nome_do_dia(date.weekday())
    if days_no <= day_of_week + 7:
        return _("semana passada")
    # Mês e ano pelo calendário, não por 30 dias fixos (31/08 lido em 18/09 saía "este mês").
    months_no = (today.year - date.year) * 12 + today.month - date.month
    if months_no <= 0:
        return _("este mês")
    if months_no == 1:
        return _("mês passado")
    if date.year == today.year:
        return nome_do_mes(date.month)
    if date.year == today.year - 1:
        return _("ano passado")
    return str(date.year)


if __name__ == "__main__":
    assert nome_do_dia(0) == "segunda-feira" and nome_do_dia(6) == "domingo"
    assert nome_do_mes(1) == "janeiro" and nome_do_mes(12) == "dezembro"
    print("ok")
