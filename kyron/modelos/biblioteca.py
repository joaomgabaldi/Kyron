# biblioteca.py
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""Modelo da biblioteca: o que o QML enxerga de cada jogo, e as páginas que o filtram.

Um modelo-fonte (`ModeloDaBiblioteca`) guarda uma `Linha` por jogo, sem ordem própria; cada página (biblioteca, zerados) é um
`FiltroDaPagina` sobre ele, ordenado pelas regras de `ordem.py`. O QML só lê papéis, nunca um `Jogo`: o modelo guarda
fotografias, e o `Jogo` (que pode ter nascido numa thread do importador) só é tocado na thread principal.
"""

import weakref
from dataclasses import replace
from enum import IntEnum
from pathlib import Path
from typing import Any, Literal

from PySide6.QtCore import (
    Property,
    QAbstractListModel,
    QByteArray,
    QCoreApplication,
    QEvent,
    QModelIndex,
    QObject,
    QPersistentModelIndex,
    QSortFilterProxyModel,
    Qt,
    QTimer,
    QUrl,
    Signal,
    Slot,
)

from kyron import shared
from kyron.jogo import ANIMATED_SUFFIXES, STATUS_LABELS, Jogo, capas_do_disco
from kyron.modelos import ordem
from kyron.modelos.ordem import Linha
from kyron.playstation import versoes
from kyron.utils import copias_animadas, miniaturas, restauracao

# Como em `configuracoes.py`: `kyron` não tem `__init__`, a partir deste arquivo.
_PLACEHOLDER = Path(__file__).resolve().parent.parent.parent / "data" / "library_placeholder.svg"


def _pendente(game_id: str) -> bool:
    """Jogo restaurado cujo atalho não foi achado: só existe na janela de pendências."""
    return restauracao.e_pendente(game_id)


def _paginas_de(linha: Linha) -> tuple[str, ...]:
    return (*(() if linha.removido else ("biblioteca",)), *(("zerados",) if linha.zerado else ()))


class ModeloDaBiblioteca(QAbstractListModel):
    class Papel(IntEnum):
        JogoId = Qt.ItemDataRole.UserRole + 1
        Nome = Qt.ItemDataRole.UserRole + 2
        Capa = Qt.ItemDataRole.UserRole + 3
        Zerado = Qt.ItemDataRole.UserRole + 4
        Carregando = Qt.ItemDataRole.UserRole + 5
        CapaAnimada = Qt.ItemDataRole.UserRole + 6
        TemAtualizacao = Qt.ItemDataRole.UserRole + 7
        Miniatura = Qt.ItemDataRole.UserRole + 8
        Plataformas = Qt.ItemDataRole.UserRole + 9
        PodeAbrir = Qt.ItemDataRole.UserRole + 10

    # Papel -> campo da `Linha`, montado uma vez: `data` roda por papel e por célula visível.
    _CAMPO_DO_PAPEL = {
        Papel.JogoId: "jogo_id",
        Papel.Nome: "nome",
        Papel.Capa: "capa",
        Papel.Zerado: "zerado",
        Papel.Carregando: "carregando",
        Papel.CapaAnimada: "capa_animada",
        Papel.TemAtualizacao: "tem_atualizacao",
        Papel.Miniatura: "miniatura",
        Papel.Plataformas: "plataformas",
        Papel.PodeAbrir: "pode_abrir",
    }

    def __init__(self, parent: Any = None) -> None:
        super().__init__(parent)
        self._linhas: list[Linha] = []
        self._jogos: dict[str, Jogo] = {}
        self._contagem = {"biblioteca": 0, "zerados": 0}
        # A única plataforma marcada no filtro (como em `FiltrosDaBiblioteca.vista`): o cartão que junta versões mostra a dela.
        self.vista = ""
        # Só depois da limpeza da pasta das cópias (`ativar_copias`): ela apaga todo `.tmp`.
        self._copias_ativas = False
        # (jogo, capa) cuja cópia terminou sem sair (capa parada, ilegível, disco): não pede de novo.
        self._sem_copia: set[tuple[str, str]] = set()

    def roleNames(self) -> dict[int, QByteArray]:
        return {
            self.Papel.JogoId: QByteArray(b"jogoId"),
            self.Papel.Nome: QByteArray(b"nome"),
            self.Papel.Capa: QByteArray(b"capa"),
            self.Papel.Zerado: QByteArray(b"zerado"),
            self.Papel.Carregando: QByteArray(b"carregando"),
            self.Papel.CapaAnimada: QByteArray(b"capaAnimada"),
            self.Papel.TemAtualizacao: QByteArray(b"temAtualizacao"),
            self.Papel.Miniatura: QByteArray(b"miniatura"),
            self.Papel.Plataformas: QByteArray(b"plataformas"),
            self.Papel.PodeAbrir: QByteArray(b"podeAbrir"),
        }

    def rowCount(self, parent: QModelIndex | QPersistentModelIndex = QModelIndex()) -> int:  # noqa: B008
        return 0 if parent.isValid() else len(self._linhas)

    def data(self, index: QModelIndex | QPersistentModelIndex, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if not index.isValid() or not 0 <= index.row() < len(self._linhas):
            return None
        campo = self._CAMPO_DO_PAPEL.get(role)
        linha = self._linhas[index.row()]
        if self.vista:
            linha = ordem.na_vista(linha, self.vista)
        valor = None if campo is None else getattr(linha, campo)
        return list(valor) if isinstance(valor, tuple) else valor  # o QML não lê uma tupla como lista

    def linha(self, i: int) -> Linha:
        return self._linhas[i]

    def linhas(self) -> list[Linha]:
        return list(self._linhas)

    def contagem(self, pagina: str) -> int:
        return self._contagem[pagina]

    @Property(str, constant=True)
    def placeholder(self) -> str:
        return QUrl.fromLocalFile(str(_PLACEHOLDER)).toString()

    def _linha_de(self, jogo_id: str) -> int:
        # shortcut: varredura linear, O(n) por jogo; troca por um índice se a importação em massa pesar.
        return next((i for i, linha in enumerate(self._linhas) if linha.jogo_id == jogo_id), -1)

    def _contar(self, linha: Linha, delta: int) -> None:
        for pagina in _paginas_de(linha):
            self._contagem[pagina] += delta

    @Slot(str)
    def retirar(self, game_id: str) -> None:
        """Tira o jogo do modelo. Só na thread principal."""
        if (i := self._linha_de(game_id)) >= 0:
            self.beginRemoveRows(QModelIndex(), i, i)
            self._contar(self._linhas.pop(i), -1)
            self.endRemoveRows()
        self._jogos.pop(game_id, None)

    @Slot(str, str)
    def trocar_id(self, antigo: str, novo: str) -> None:  # noqa: ARG002
        """Um jogo adotado mudou de id: sai a linha do antigo; a do novo entra pelo `atualizar` normal."""
        self.saiu_da_store(antigo)

    @Slot(str)
    def saiu_da_store(self, game_id: str) -> None:
        self.retirar(game_id)
        versoes.pedir()  # sem o `atualizar` de um jogo que muda: o do PlayStation que ele representava volta à grade

    def ligar_store(self, store: Any) -> None:
        """Os dois sinais saem de threads do importador: a conexão enfileirada leva à principal."""
        store.jogo_excluido.connect(self.saiu_da_store, Qt.ConnectionType.QueuedConnection)
        store.capa_trocou_de_id.connect(self.trocar_id, Qt.ConnectionType.QueuedConnection)
        versoes.sinais.mudou.connect(self.versoes_mudaram)

    @Slot(object)
    def versoes_mudaram(self, ids: frozenset[str]) -> None:
        """Jogos que se juntaram, se separaram ou ganharam tempo no console."""
        for game_id in ids:
            if (jogo := shared.store.get(game_id)) is not None:
                self.atualizar(jogo)

    def avisar_da_vista(self) -> None:
        """A ``vista`` mudou: os cartões que juntam versões passam a mostrar outra."""
        for i, linha in enumerate(self._linhas):
            if linha.versoes:
                self.dataChanged.emit(self.index(i), self.index(i))

    def atualizar(self, jogo: Jogo) -> None:
        """Insere, atualiza ou tira o jogo do modelo. Só na thread principal. Ficam os jogos da biblioteca e os zerados;
        bloqueados, desinstalados comuns, pendentes de restauração e versões que outro cartão representa (ou representava) saem.
        """
        if (
            jogo.blacklisted
            or (jogo.removed and (not jogo.zerado or versoes.encoberto(jogo)))
            or _pendente(jogo.game_id)
            or versoes.representante(jogo.game_id) != jogo.game_id
        ):
            self.retirar(jogo.game_id)
            # O cartão que o representa pode estar com a capa dele.
            if (cartao := self._jogos.get(versoes.representante(jogo.game_id))) is not None and cartao is not jogo:
                self.atualizar(cartao)
            return
        nova = Linha.de(jogo)
        self._jogos[jogo.game_id] = jogo
        i = self._linha_de(jogo.game_id)
        # Jogo novo na lista (carga, volta do bloqueio): olha também a cópia grande, como o `ativar_copias`.
        if self._copias_ativas and (i < 0 or not nova.capa_animada) and (capa := self._capa_animada_sem_copia(nova)):
            copias_animadas.preparar([capa])
        # Sem aviso de volta: a miniatura pronta vale no próximo `atualizar` do jogo ou na próxima abertura (trocar a imagem de um cartão à vista o faria piscar).
        if self._copias_ativas and nova.capa and not nova.miniatura and (capa := versoes.capa_de(jogo))[1] is not None:
            miniaturas.preparar([capa])
        if i < 0:
            self.beginInsertRows(QModelIndex(), len(self._linhas), len(self._linhas))
            self._linhas.append(nova)
            self._contar(nova, 1)
            self.endInsertRows()
        elif self._linhas[i] != nova:
            self._contar(self._linhas[i], -1)
            self._linhas[i] = nova
            self._contar(nova, 1)
            self.dataChanged.emit(self.index(i), self.index(i))

    def ativar_copias(self) -> None:
        """Libera o pedido das cópias animadas (a pasta já foi limpa) e pede as que faltam. Só na principal."""
        self._copias_ativas = True
        copias_animadas.ao_terminar_copia = self.copia_terminou
        # Referência fraca: o gancho é global e o modelo pode morrer antes (nos testes, por exemplo).
        fraca = weakref.ref(self)
        copias_animadas.soltar_do_jogo = lambda game_id: (m := fraca()) and m.soltar_copia(game_id)
        # Na ordem da grade (a biblioteca e depois os zerados): as capas que a pessoa vê primeiro ficam prontas antes.
        modo = shared.state_schema.get_string("sort-mode")
        linhas = sorted(self._linhas, key=lambda linha: (linha.zerado, ordem.chave(linha, modo)))
        with capas_do_disco():
            capas = [capa for linha in linhas if (capa := self._capa_animada_sem_copia(linha))]
            sem_miniatura = [
                capa
                for linha in linhas
                if linha.capa and not linha.miniatura and (jogo := self._jogos.get(linha.jogo_id)) is not None
                and (capa := versoes.capa_de(jogo))[1] is not None
            ]
        if capas:
            copias_animadas.preparar(capas)
        if sem_miniatura:
            miniaturas.preparar(sem_miniatura)

    def _capa_animada_sem_copia(self, linha: Linha) -> tuple[str, Path] | None:
        """O dono e o arquivo da capa, se ela é animada (e não falhou antes); o ``preparar`` vê quais cópias faltam."""
        if (linha.jogo_id, linha.capa) in self._sem_copia:
            return None
        jogo = self._jogos.get(linha.jogo_id)
        dono, caminho = versoes.capa_de(jogo) if jogo is not None else ("", None)
        return (dono, caminho) if caminho is not None and caminho.suffix in ANIMATED_SUFFIXES else None

    def soltar_copia(self, game_id: str) -> None:
        """Esvazia a cópia animada do jogo na grade, e o ``AnimatedImage`` larga o arquivo. Só na principal."""
        # A capa pode ser a de uma versão que o cartão representa.
        if (i := self._linha_de(versoes.representante(game_id))) >= 0 and self._linhas[i].capa_animada:
            self._linhas[i] = replace(self._linhas[i], capa_animada="")
            self.dataChanged.emit(self.index(i), self.index(i), [self.Papel.CapaAnimada])
            # O ``AnimatedImage`` só larga o arquivo quando destrói o filme, num ``deleteLater``.
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def copia_terminou(self, game_id: str, resultado: str) -> None:
        """Uma cópia ficou pronta (ou não saiu): atualiza a linha. ``game_id`` é o do dono da capa. Só na thread principal."""
        cartao = versoes.representante(game_id)
        jogo = self._jogos.get(cartao)
        if jogo is None:
            return
        if resultado != "pronta" and versoes.capa_de(jogo)[0] == game_id and (i := self._linha_de(cartao)) >= 0:
            self._sem_copia.add((cartao, self._linhas[i].capa))
        self.atualizar(jogo)

    @Slot(str)
    def iniciar(self, jogoId: str) -> None:  # noqa: N803
        if (jogo := self._jogos.get(jogoId)) is not None:
            jogo.launch()

    @Slot(str)
    def remover(self, jogoId: str) -> None:  # noqa: N803
        """"Remover" do menu do jogo: o aviso com "Desfazer" sai do próprio `remove_game`."""
        jogo = self._jogos.get(jogoId)
        if jogo is None and shared.store is not None:
            jogo = shared.store.get(jogoId)  # a versão do PlayStation de um cartão que junta as duas
        if jogo is not None:
            jogo.remove_game()


class FiltrosDaBiblioteca(QObject):
    """Gênero, ano, status, plataforma e modo de ordenação: um só estado para as duas páginas, só da sessão."""

    STATUS = [{"rotulo": rotulo, "valor": valor} for valor, rotulo in STATUS_LABELS.items()]  # noqa: RUF012

    generoChanged = Signal()  # noqa: N815
    anoChanged = Signal()  # noqa: N815
    statusChanged = Signal()  # noqa: N815
    vistaChanged = Signal()  # noqa: N815
    modoChanged = Signal()  # noqa: N815
    opcoesChanged = Signal()  # noqa: N815

    def __init__(self, fonte: ModeloDaBiblioteca, parent: Any = None) -> None:
        super().__init__(parent)
        self._fonte = fonte
        self._genero = self._ano = self._status = self._vista = ""
        self._tem_playstation = False
        # Lido uma vez: a ordenação compara milhares de pares, e cada leitura vai ao registro.
        self._modo = shared.state_schema.get_string("sort-mode")
        self._generos: list[str] = []
        self._anos: list[str] = []
        self.recalcularOpcoes()
        for sinal in (fonte.rowsRemoved, fonte.modelReset, fonte.dataChanged):
            sinal.connect(self._conferir_vista)

    @Property(str, notify=generoChanged)
    def genero(self) -> str:
        return self._genero

    @genero.setter
    def genero(self, valor: str) -> None:
        if valor != self._genero:
            self._genero = valor
            self.generoChanged.emit()

    @Property(str, notify=anoChanged)
    def ano(self) -> str:
        return self._ano

    @ano.setter
    def ano(self, valor: str) -> None:
        if valor != self._ano:
            self._ano = valor
            self.anoChanged.emit()

    @Property(str, notify=statusChanged)
    def status(self) -> str:
        return self._status

    @status.setter
    def status(self, valor: str) -> None:
        if valor != self._status:
            self._status = valor
            self.statusChanged.emit()

    @Property(str, notify=vistaChanged)
    def vista(self) -> str:
        """A única plataforma marcada, `"pc"` ou `"ps"`; `""` com as duas."""
        return self._vista

    def _definir_vista(self, valor: str) -> None:
        if valor != self._vista:
            self._vista = self._fonte.vista = valor
            self.vistaChanged.emit()
            self._fonte.avisar_da_vista()  # depois: as páginas avisam a grade antes de as linhas mudarem

    def _ha_playstation(self) -> bool:
        return any(linha.plataformas != ("pc",) for linha in self._fonte.linhas())

    def _conferir_vista(self) -> None:
        """Saiu o último jogo do PlayStation com uma plataforma só marcada: sem a entrada no menu, o filtro ficaria preso."""
        if self._vista and not self._ha_playstation():
            QTimer.singleShot(0, self.recalcularOpcoes)  # depois: as páginas ainda estão tratando a mudança das linhas

    @Slot(str, bool)
    def marcarPlataforma(self, nome: str, ligada: bool) -> None:  # noqa: FBT001, N802
        """Marca ou desmarca `"pc"` ou `"ps"`; a última marcada não desmarca."""
        outra = {"pc": "ps", "ps": "pc"}.get(nome)
        if outra is None:
            return
        if ligada and self._vista == outra:
            self._definir_vista("")
        elif not ligada and not self._vista:
            self._definir_vista(outra)

    @Property(bool, notify=opcoesChanged)
    def temPlaystation(self) -> bool:  # noqa: N802
        return self._tem_playstation

    @Property(str, notify=modoChanged)
    def modo(self) -> str:
        return self._modo

    @modo.setter
    def modo(self, valor: str) -> None:
        if valor != self._modo:
            self._modo = valor
            shared.state_schema.set_string("sort-mode", valor)
            self.modoChanged.emit()

    @Property("QVariantList", notify=opcoesChanged)
    def generos(self) -> list[str]:
        return self._generos

    @Property("QVariantList", notify=opcoesChanged)
    def anos(self) -> list[str]:
        return self._anos

    @Property("QVariantList", constant=True)
    def opcoesDeStatus(self) -> list[dict[str, str]]:  # noqa: N802
        return self.STATUS

    @Slot()
    def limpar(self) -> None:
        self.genero = self.ano = self.status = ""
        self._definir_vista("")

    @Slot()
    def recalcularOpcoes(self) -> None:  # noqa: N802
        """Refeito ao abrir o menu, não a cada mudança: um import em andamento o mexeria sem ninguém olhar."""
        self._generos, self._anos = ordem.opcoes(self._fonte.linhas())
        self._tem_playstation = self._ha_playstation()
        # Um valor escolhido que saiu da biblioteca deixaria a grade vazia, apontando para uma opção que o menu nem oferece.
        if self._genero and self._genero not in self._generos:
            self.genero = ""
        if self._ano and self._ano not in self._anos:
            self.ano = ""
        if not self._tem_playstation:
            self._definir_vista("")
        self.opcoesChanged.emit()


class FiltroDaPagina(QSortFilterProxyModel):
    """Uma página (biblioteca ou zerados) sobre o modelo-fonte: ordem, filtros e busca."""

    buscaChanged = Signal()  # noqa: N815
    vaziaChanged = Signal()  # noqa: N815
    semResultadosChanged = Signal()  # noqa: N815
    filtrou = Signal()

    def __init__(
        self,
        fonte: ModeloDaBiblioteca,
        filtros: FiltrosDaBiblioteca,
        pagina: Literal["biblioteca", "zerados"],
        parent: Any = None,
    ) -> None:
        super().__init__(parent)
        self._fonte = fonte
        self._filtros = filtros
        self._pagina = pagina
        self._busca = ""
        self._vazia = True
        self._sem_resultados = False
        self.setSourceModel(fonte)
        self.setDynamicSortFilter(True)
        self.sort(0)
        filtros.generoChanged.connect(self._refiltrar)
        filtros.anoChanged.connect(self._refiltrar)
        filtros.statusChanged.connect(self._refiltrar)
        filtros.vistaChanged.connect(self._refiltrar)
        filtros.modoChanged.connect(self.invalidate)
        for sinal in (
            fonte.rowsInserted, fonte.rowsRemoved, fonte.modelReset, fonte.dataChanged,
            self.rowsInserted, self.rowsRemoved, self.modelReset, self.layoutChanged,
        ):  # fmt: skip
            sinal.connect(self._reavaliar)
        self._reavaliar()

    def _refiltrar(self) -> None:
        self.filtrou.emit()  # antes das linhas mudarem: a grade anima o que entra e sai
        self.beginFilterChange()  # invalidateFilter() está obsoleto desde o Qt 6.10
        self.endFilterChange()

    def _reavaliar(self) -> None:
        vazia = self._fonte.contagem(self._pagina) == 0
        sem_resultados = not vazia and self.rowCount() == 0
        if vazia != self._vazia:
            self._vazia = vazia
            self.vaziaChanged.emit()
        if sem_resultados != self._sem_resultados:
            self._sem_resultados = sem_resultados
            self.semResultadosChanged.emit()

    @Property(str, notify=buscaChanged)
    def busca(self) -> str:
        return self._busca

    @busca.setter
    def busca(self, valor: str) -> None:
        if valor != self._busca:
            self._busca = valor
            self._refiltrar()
            self.buscaChanged.emit()

    @Property(bool, notify=vaziaChanged)
    def vazia(self) -> bool:
        return self._vazia

    @Property(bool, notify=semResultadosChanged)
    def semResultados(self) -> bool:  # noqa: N802
        return self._sem_resultados

    @Property(str, constant=True)
    def placeholder(self) -> str:
        return self._fonte.placeholder

    @Slot(result=str)
    def primeiro(self) -> str:
        return self.data(self.index(0, 0), ModeloDaBiblioteca.Papel.JogoId) or ""

    @Slot(str, result=int)
    def indiceDe(self, jogoId: str) -> int:  # noqa: N802, N803
        """A linha do jogo nesta página, ou -1 (o foco volta a ele ao sair do Big Picture)."""
        achados = self.match(self.index(0, 0), ModeloDaBiblioteca.Papel.JogoId, jogoId, 1, Qt.MatchFlag.MatchExactly)
        return achados[0].row() if achados else -1

    @Slot(str)
    def iniciar(self, jogoId: str) -> None:  # noqa: N803
        self._fonte.iniciar(jogoId)

    @Slot(str)
    def remover(self, jogoId: str) -> None:  # noqa: N803
        self._fonte.remover(jogoId)

    def filterAcceptsRow(self, source_row: int, source_parent: QModelIndex | QPersistentModelIndex) -> bool:  # noqa: ARG002, N802
        linha = self._fonte.linha(source_row)
        if self._pagina == "zerados":
            if not linha.zerado:
                return False
            busca = ""  # a busca é só da biblioteca
        else:
            if linha.removido:
                return False
            busca = self._busca
        filtros = self._filtros
        return ordem.passa(linha, busca, filtros.genero, filtros.ano, filtros.status, filtros.vista)

    def lessThan(self, source_left: QModelIndex | QPersistentModelIndex, source_right: QModelIndex | QPersistentModelIndex) -> bool:  # noqa: N802
        modo, vista = self._filtros.modo, self._filtros.vista
        esquerda, direita = self._fonte.linha(source_left.row()), self._fonte.linha(source_right.row())
        return ordem.chave(esquerda, modo, vista) < ordem.chave(direita, modo, vista)
