# apoio_playstation.py
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""Uma biblioteca com jogos do PC e do PlayStation, ligada como no `app.py`, para os testes de vários arquivos."""

from collections import deque
from contextlib import contextmanager

from kyron import shared
from kyron.jogo import Jogo
from kyron.modelos.biblioteca import FiltroDaPagina, FiltrosDaBiblioteca, ModeloDaBiblioteca
from kyron.playstation import biblioteca, dados, versoes
from kyron.playstation.api import Titulo
from kyron.store.managers.exibicao_manager import ExibicaoManager
from kyron.store.managers.file_manager import FileManager
from kyron.store.store import Store
from tests.apoio_edicao import girar

_CONTA = "111"
_PS5, _PS4 = "PPSA01234_00", "CUSA01234_00"
_ID5, _ID4 = f"playstation_{_PS5}", f"playstation_{_PS4}"
Papel = ModeloDaBiblioteca.Papel


def _titulo(title_id=_PS5, nome="ELDEN RING™", plataforma="ps5", segundos=3600, ultima=1_700_000_000):
    return Titulo(title_id, nome, plataforma, "", 1, 1_650_000_000, ultima, segundos)


class _App:
    """A store, o modelo da grade e as duas páginas, ligados como no `app.py`."""

    def __init__(self):
        self.modelo = ModeloDaBiblioteca()
        self.filtros = FiltrosDaBiblioteca(self.modelo)
        self.todos = FiltroDaPagina(self.modelo, self.filtros, "biblioteca")
        self.zerados = FiltroDaPagina(self.modelo, self.filtros, "zerados")
        self.store = Store()
        self.store.add_manager(FileManager())
        self.store.add_manager(ExibicaoManager(self.modelo))
        self.modelo.ligar_store(self.store)

    def sincronizar(self, *titulos, conta=_CONTA):
        assert dados.registrar(conta, list(titulos), 1_700_000_000)
        biblioteca.importar(list(titulos))
        versoes.recalcular()
        girar(0.03)

    def pc(self, numero=1, nome="Elden Ring", **campos):
        campos = {"added": 1000 + numero, **campos}
        novo = Jogo({"game_id": f"shortcuts_{numero}", "source": "shortcuts", "name": nome, "executable": "x", **campos})
        self.store.add_game(novo, {})
        girar(0.03)
        return novo

    def ps(self, id_=_ID5):
        return self.store.get(id_)

    def cartoes(self, pagina=None):
        """[(id, plataformas)] da página, na ordem da grade."""
        pagina = pagina or self.todos
        return [
            (pagina.data(pagina.index(i, 0), Papel.JogoId), tuple(pagina.data(pagina.index(i, 0), Papel.Plataformas)))
            for i in range(pagina.rowCount())
        ]


@contextmanager
def app_do_playstation(monkeypatch):
    monkeypatch.setattr(biblioteca, "_fila", deque())
    monkeypatch.setattr(biblioteca, "_atual", None)
    monkeypatch.setattr(biblioteca, "_andamento", None)
    novo = _App()
    monkeypatch.setattr(shared, "store", novo.store, raising=False)
    yield novo
    if biblioteca._andamento is not None:  # noqa: SLF001
        biblioteca._andamento[0].terminar()  # noqa: SLF001
    girar(0.05)
