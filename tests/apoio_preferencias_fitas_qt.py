# apoio_preferencias_fitas_qt.py
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""Ajudantes dos testes que antes viviam em `test_preferencias_fitas_qt.py` e eram importados por outros arquivos de teste.

Um teste nunca importa outro `test_*.py`: importar um arquivo de teste de outro roda a coleta de novo.
"""

import pytest

from kyron.utils import session_fita


def _com_fitas(*nomes):
    session_fita.gravar_fitas(
        [session_fita.Fita(nome, f"eb{i}", f"192.0.2.{10 + i}", "chave") for i, nome in enumerate(nomes or ("Centro",))]
    )


def _com_estado():
    """Todas as fitas configuradas com o estado de antes guardado: as únicas que o "Testar" acende sem consultar."""
    session_fita._gravar_estados({fita.id: {"ligada": False, "cor": ""} for fita in session_fita.fitas()})


@pytest.fixture
def previas(monkeypatch):
    """Cada `previa(cor, tetos)` pedida, sem acender nada."""
    pedidas = []
    monkeypatch.setattr(session_fita, "previa", lambda cor, tetos=None, *_a: pedidas.append((cor, tetos)))
    return pedidas
