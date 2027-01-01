"""Os saneadores compartilhados pelas APIs das lojas."""

import time

import pytest

from kyron.conquistas.saneamento import chave_valida, ler_com_teto, limpo, no_log, numero_finito, url_https, vence_em


@pytest.mark.parametrize("valor", [0, 1, -1, 4.5, 100, 10**300])
def test_numero_finito_aceita_numeros(valor):
    assert numero_finito(valor) is True


@pytest.mark.parametrize(
    "valor",
    [True, False, None, "4", [], {}, float("nan"), float("inf"), float("-inf"), 10**400, -(10**400)],
    ids=["True", "False", "None", "texto", "lista", "dict", "nan", "inf", "-inf", "enorme", "-enorme"],
)
def test_numero_finito_recusa_o_resto_sem_levantar(valor):
    assert numero_finito(valor) is False


@pytest.mark.parametrize(
    ("bruto", "esperado"),
    [
        ("Um\nDois\t Três", "Um Dois Três"),
        ("Jog\u202eador\x07\u200b", "Jogador"),
        ("Nome\ud800ruim", "Nome?ruim"),
        ("x" * 5000, "x" * 300),
        (None, ""),
        (5, ""),
    ],
)
def test_limpo(bruto, esperado):
    assert limpo(bruto) == esperado


@pytest.mark.parametrize("nome", ["", "  ", "\ud800", "x" * 301, None, 5])
def test_chave_invalida(nome):
    assert not chave_valida(nome)


@pytest.mark.parametrize(
    "url", ["http://x/a.png", "https://x/a b", "https://x/\u202ea", "https://x/\ud800", "https://x/" + "a" * 2048, None]
)
def test_url_recusada(url):
    assert url_https(url) == ""


def test_no_log_fica_numa_linha_curta():
    assert no_log("x\nlinha falsa" + "y" * 5000) == ("x?linha?falsa" + "y" * 5000)[:120]


@pytest.mark.parametrize("estranho", [float("inf"), float("nan"), "x", None, 10**400, 0, -5])
def test_validade_estranha_vira_a_padrao(estranho):
    assert 3590 < vence_em(estranho) - time.time() <= 3600
    assert 80 < vence_em(estranho, 90) - time.time() <= 90


def test_validade_em_texto():
    assert 14390 < vence_em("14399") - time.time() <= 14399


def test_ler_com_teto(tmp_path):
    arquivo = tmp_path / "a"
    arquivo.write_bytes(b"12345")
    assert ler_com_teto(arquivo, 5) == b"12345"
    with pytest.raises(ValueError):
        ler_com_teto(arquivo, 4)
