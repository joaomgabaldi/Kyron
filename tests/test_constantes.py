"""As constantes que vários módulos repetiam."""

from datetime import datetime

import pytest

from kyron import jogo
from kyron.utils.constantes import ANIMATED_SUFFIXES, INSTANTE_MAXIMO, SUFIXOS_DE_CAPA


def test_sufixos_de_capa_sao_os_que_o_jogo_procura():
    assert ANIMATED_SUFFIXES == jogo.ANIMATED_SUFFIXES
    assert set(SUFIXOS_DE_CAPA) == {*jogo.ANIMATED_SUFFIXES, ".tiff"}


def test_instante_maximo_ainda_e_convertido_pelo_windows():
    assert datetime.fromtimestamp(INSTANTE_MAXIMO).year in (2999, 3000)
    with pytest.raises((OSError, ValueError, OverflowError)):
        datetime.fromtimestamp(INSTANTE_MAXIMO + 400 * 86400)
