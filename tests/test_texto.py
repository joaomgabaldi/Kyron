"""A comparação de textos sem acento e sem caixa."""

import pytest

from kyron.utils.texto import sem_acento_nem_caixa


@pytest.mark.parametrize(
    "texto, esperado",
    [
        ("Pokémon", "pokemon"),
        ("AÇÃO", "acao"),
        ("Straße", "strasse"),
        ("İstanbul", "istanbul"),
        ("Ⅶ", "vii"),
        ("ℋades", "hades"),  # a forma compatível é maiúscula
        ("", ""),
    ],
)
def test_sem_acento_nem_caixa(texto, esperado):
    assert sem_acento_nem_caixa(texto) == esperado


def test_alfabetos_nao_latinos_ficam():
    assert sem_acento_nem_caixa("ペルソナ5") != sem_acento_nem_caixa("ドラゴン5")
    assert sem_acento_nem_caixa("Ведьмак") == "ведьмак"
