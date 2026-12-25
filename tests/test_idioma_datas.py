# test_idioma_datas.py
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""Datas, horas e nomes de dia e mês nos dois idiomas."""

from datetime import datetime

import pytest

from kyron import idioma
from kyron.utils import relative_date as rd


@pytest.fixture(params=["pt-BR", "en"])
def lingua(request, monkeypatch):
    monkeypatch.setattr(idioma, "_atual", request.param)
    return request.param


def _par(lingua, pt, en):
    return pt if lingua == "pt-BR" else en


def test_data_curta(lingua):
    assert idioma.data_curta(datetime(2026, 11, 29)) == _par(lingua, "29/11/2026", "11/29/2026")
    assert idioma.data_curta(datetime(2026, 3, 5)) == _par(lingua, "05/03/2026", "03/05/2026")


def test_hora(lingua):
    assert idioma.hora(datetime(2026, 11, 29, 15, 45)) == _par(lingua, "15:45", "3:45 PM")
    assert idioma.hora(datetime(2026, 11, 29, 0, 5)) == _par(lingua, "00:05", "12:05 AM")


def test_nome_do_dia_e_do_mes(lingua):
    assert idioma.nome_do_dia(0) == _par(lingua, "segunda-feira", "Monday")
    assert idioma.nome_do_dia(6) == _par(lingua, "domingo", "Sunday")
    assert idioma.nome_do_mes(3) == _par(lingua, "março", "March")
    assert idioma.nome_do_mes(12) == _par(lingua, "dezembro", "December")


def test_nomes_curtos_do_dia_e_do_mes(lingua):
    assert idioma.nome_curto_do_dia(0) == _par(lingua, "seg.", "Mon")
    assert idioma.nome_curto_do_dia(6) == _par(lingua, "dom.", "Sun")
    assert idioma.nome_curto_do_mes(12) == _par(lingua, "dez.", "Dec")


def test_semana_comeca_na_segunda_em_portugues_e_no_domingo_em_ingles(lingua):
    assert idioma.primeiro_dia_da_semana() == _par(lingua, 1, 7)


def test_relative_date_de_meses_atras_e_o_nome_do_mes(lingua, monkeypatch):
    class Congelado(datetime):
        @classmethod
        def today(cls):
            return datetime(2026, 11, 29, 12, 0)

    monkeypatch.setattr(rd, "datetime", Congelado)
    assert rd.relative_date(int(datetime(2026, 9, 19, 12, 0).timestamp())) == _par(lingua, "setembro", "September")


def test_numero_com_casa_decimal_segue_o_idioma(lingua):
    from kyron.utils.format_playtime import format_playtime, format_size  # noqa: PLC0415

    assert format_playtime(5400) == _par(lingua, "1,5 horas", "1.5 horas")
    assert format_size(int(87.4 * 1024**3)) == _par(lingua, "87,4 GB", "87.4 GB")


def test_numeros_grandes_sem_separador_de_milhar(lingua):
    from kyron.utils.format_playtime import format_playtime, format_size  # noqa: PLC0415

    assert idioma.decimal(1234.5) == _par(lingua, "1234,5", "1234.5")
    assert format_playtime(int(1234.5 * 3600)) == _par(lingua, "1234,5 horas", "1234.5 horas")
    assert format_size(int(1000.5 * 1024**3)) == _par(lingua, "1000,5 GB", "1000.5 GB")
