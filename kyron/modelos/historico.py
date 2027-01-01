# historico.py
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""O que a tela do histórico de sessões mostra (`historico`): linhas, resumo e gráfico, já calculados.

As regras são as de `session_history.py`; aqui se junta o que o QML lê e se exclui uma sessão (descontando o tempo do total
do jogo). Aberto pelo "Tempo de jogo", soma as sessões do PlayStation que a página mostra. Relê o arquivo de sessões do PC a
cada mudança: a tela mostra o que está gravado. Só na thread principal.
"""

import weakref
from collections.abc import Sequence
from datetime import date, datetime
from functools import partial
from typing import Any

from PySide6.QtCore import Property, QObject, Signal, Slot

from kyron import idioma, shared
from kyron.modelos.ordem import _url_da_capa  # noqa: PLC2701
from kyron.session_history import (
    PAGINA,
    PERIODS,
    dia_mais_perto,
    format_session_date,
    geometria_do_grafico,
    period_range,
    resumo_dos_ultimos_dias,
    sem_lacunas_longas,
    tempo_ou_nenhuma,
)
from kyron.utils import game_logo, session_log
from kyron.utils.format_playtime import format_playtime

# O logo é a manchete da caixa inteira: bem maior que o da página de detalhes (72 de altura); a largura útil é a da caixa (1040) menos as margens de 24.
ALTURA_DO_LOGO = 120
LARGURA_DO_LOGO = 1040 - 2 * 24

_PADRAO: dict[str, Any] = {
    "aberto": False, "nome": "", "logo": "", "larguraDoLogo": 0, "resumo": "", "vazio": True, "sessoes": [],
    "haMais": False, "periodo": "month", "totalDoPeriodo": "", "grafico": {},
}  # fmt: skip


def _prop(tipo: Any, nome: str, notify: Any) -> Property:
    return Property(tipo, lambda self: self._v[nome], notify=notify)


class HistoricoDeSessoes(QObject):
    alterado = Signal()
    # Sinais próprios: trocar o período não refaz as linhas da tabela, e "Mostrar mais" não redesenha o gráfico.
    tabelaMudou = Signal()  # noqa: N815
    graficoMudou = Signal()  # noqa: N815
    sessaoExcluida = Signal()  # noqa: N815

    _p = partial(_prop, notify=alterado)
    _t = partial(_prop, notify=tabelaMudou)
    _g = partial(_prop, notify=graficoMudou)
    aberto = _p(bool, "aberto")
    nome = _p(str, "nome")
    logo = _p(str, "logo")
    larguraDoLogo = _p(int, "larguraDoLogo")  # noqa: N815
    resumo = _p(str, "resumo")
    vazio = _p(bool, "vazio")
    sessoes = _t("QVariantList", "sessoes")
    haMais = _t(bool, "haMais")  # noqa: N815
    periodo = _g(str, "periodo")
    totalDoPeriodo = _g(str, "totalDoPeriodo")  # noqa: N815
    grafico = _g("QVariantMap", "grafico")
    del _p, _t, _g

    def __init__(self, store: Any, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._store = store
        self._v: dict[str, Any] = dict(_PADRAO)
        # Só referência fraca: a tela não prende um jogo que a loja já soltou.
        self._jogo: weakref.ref | None = None
        self._do_playstation: list[dict[str, Any]] = []
        self._mostradas = PAGINA
        self._sessoes: list[dict[str, Any]] = []
        self._posicoes: list[int] = []
        self._dias: list[tuple[date, int]] = []

    @Slot(str)
    @Slot(str, "QVariantList")
    def abrir(self, game_id: str, do_playstation: Sequence[dict[str, Any]] = ()) -> None:
        """Mostra o histórico do jogo, no mês, somado às sessões ``do_playstation`` (as de `TempoDeJogo.detalhe`); ignora (sem
        mudar nada) um jogo que a loja não tem."""
        jogo = self._store.get(game_id)
        if jogo is None:
            return
        self._jogo = weakref.ref(jogo)
        # `so_o_dia`: o fim é o da sincronização; nem ele nem o começo são horários de jogo. O QML devolve os números como `double`.
        self._do_playstation = [
            {"end": int(s["end"]), "seconds": int(s["seconds"]), "plataforma": s["plataforma"], "so_o_dia": True} for s in do_playstation
        ]
        self._mostradas = PAGINA
        logo, largura = "", 0
        # Só o que já está em disco: a busca no SteamGridDB é da página de detalhes, de onde isto é aberto.
        if (caminho := game_logo.cached_logo_path(jogo)) and (carregado := game_logo.load_logo(caminho, LARGURA_DO_LOGO, ALTURA_DO_LOGO)):
            logo, largura = _url_da_capa(carregado[0]), carregado[1]
        self._v.update(aberto=True, nome=jogo.name, logo=logo, larguraDoLogo=largura, periodo="month")
        self._reler()

    @Slot()
    def fechar(self) -> None:
        # Só `aberto` muda: o cartão segue com o conteúdo durante a animação de saída (120 ms); o próximo `abrir` sobrescreve tudo.
        self._jogo = None
        self._v = {**self._v, "aberto": False}
        self.alterado.emit()

    def _avisar_tudo(self) -> None:
        self.alterado.emit()
        self.tabelaMudou.emit()
        self.graficoMudou.emit()

    def _mostrado(self) -> Any:
        return self._jogo() if self._jogo else None

    def _reler(self) -> None:
        """Relê o arquivo e refaz tudo o que a tela mostra: a exclusão mexe no resumo e no gráfico também."""
        jogo = self._mostrado()
        self._sessoes = session_log.load(jogo.game_id) if jogo is not None else []
        if jogo is not None and self._do_playstation:
            # Só com tempo do PlayStation as linhas dizem a plataforma.
            do_pc = [{**sessao, "plataforma": "pc"} for sessao in self._sessoes]
            self._sessoes = sorted(do_pc + self._do_playstation, key=lambda sessao: sessao["end"], reverse=True)
        if not self._sessoes:
            # Sem sessão não há o que listar nem desenhar: a frase do resumo explica o vazio.
            self._posicoes, self._dias = [], []
            self._v.update(
                resumo=_("Nenhuma sessão registrada."), vazio=True, sessoes=[], haMais=False, totalDoPeriodo="", grafico={}
            )
            self._avisar_tudo()
            return
        sete, trinta = resumo_dos_ultimos_dias(self._sessoes, date.today())
        resumo = _("Últimos 7 dias: {} · últimos 30 dias: {}").format(tempo_ou_nenhuma(sete), tempo_ou_nenhuma(trinta))
        self._v.update(resumo=resumo, vazio=False, **self._tabela(), **self._grafico())
        self._avisar_tudo()

    def _tabela(self) -> dict[str, Any]:
        return {
            "sessoes": [self._linha(s) for s in self._sessoes[: self._mostradas]],
            "haMais": len(self._sessoes) > self._mostradas,
        }

    @staticmethod
    def _linha(sessao: dict[str, Any]) -> dict[str, Any]:
        duracao = format_playtime(sessao["seconds"])
        so_o_dia = bool(sessao.get("so_o_dia"))
        subtitulo = duracao if so_o_dia else _("Terminou às {} · {}").format(idioma.hora(datetime.fromtimestamp(sessao["end"])), duracao)
        if plataforma := sessao.get("plataforma"):
            subtitulo = f"{plataforma.upper()} · {subtitulo}"
        return {
            "titulo": format_session_date(sessao["end"]),
            "subtitulo": subtitulo,
            "fim": sessao["end"],
            "segundos": sessao["seconds"],
            "duracao": duracao,
            "podeExcluir": not so_o_dia,  # o total do PlayStation é o da PSN
        }

    def _grafico(self) -> dict[str, Any]:
        """Os dias do período escolhido; as pausas longas só se cortam em "Todo o período"."""
        periodo = self._v["periodo"]
        primeiro, ultimo = period_range(self._sessoes, periodo, date.today())
        dias = session_log.daily_seconds(self._sessoes, primeiro, ultimo)
        quebras: frozenset[int] = frozenset()
        if periodo == "all":
            dias, quebras = sem_lacunas_longas(dias)
        geometria = geometria_do_grafico(dias, quebras)
        self._dias, self._posicoes = dias, geometria.get("posicoes", [])
        total = _("{} no período").format(tempo_ou_nenhuma(sum(segundos for _dia, segundos in dias)))
        return {"grafico": geometria, "totalDoPeriodo": total}

    @Slot()
    def mostrarMais(self) -> None:  # noqa: N802
        """Acrescenta a próxima página de sessões ao fim da tabela."""
        self._mostradas += PAGINA
        self._v.update(self._tabela())
        self.tabelaMudou.emit()

    @Slot(str)
    def definirPeriodo(self, periodo: str) -> None:  # noqa: N802
        if periodo not in PERIODS or periodo == self._v["periodo"] or self._mostrado() is None:
            return
        self._v["periodo"] = periodo
        if self._sessoes:
            self._v.update(self._grafico())
        self.graficoMudou.emit()

    @Slot("qint64", "qint64")
    def excluir(self, fim: int, segundos: int) -> None:
        """Apaga a sessão e desconta o tempo do total do jogo (a confirmação é da tela)."""
        jogo = self._mostrado()
        if jogo is None:
            return
        try:
            excluida = session_log.delete(jogo.game_id, fim, segundos)
        except OSError:
            shared.aplicativo.avisos.adicionar(_("Não foi possível excluir a sessão. Tente novamente."))
            return
        if not excluida:
            # A linha sumiu entre abrir a tela e confirmar (outra janela, arquivo editado à mão): nada a descontar.
            self._reler()
            return
        # Nunca abaixo de zero: um total menor que a sessão só vem de um registro editado à mão, e o certo é zerar.
        jogo.playtime = max(0, jogo.playtime - segundos)
        self._recuar_jogado_por_ultimo(jogo, fim)
        jogo.save()
        jogo.update()
        self._reler()
        self.sessaoExcluida.emit()

    @staticmethod
    def _recuar_jogado_por_ultimo(jogo: Any, fim: int) -> None:
        """Se a data era a da sessão excluída (a que terminou em ``fim``), passa a ser a do começo da mais nova que sobrou."""
        restantes = session_log.load(jogo.game_id)
        if jogo.last_played > fim or (restantes and restantes[0]["end"] >= fim):
            return
        if restantes:
            jogo.last_played = restantes[0]["end"] - restantes[0]["seconds"]
        elif not jogo.playtime:
            jogo.last_played = 0  # com tempo sem data, o jogo já foi jogado: a data fica

    @Slot(float, result=str)
    def dica(self, fracao: float) -> str:
        """"{data}: {tempo}" do dia mais perto de ``fracao`` (0 a 1 da largura do gráfico); "" sem gráfico."""
        if not self._dias:
            return ""
        dia, segundos = self._dias[dia_mais_perto(self._posicoes, fracao)]
        carimbo = int(datetime.combine(dia, datetime.min.time()).timestamp())
        return f"{format_session_date(carimbo)}: {tempo_ou_nenhuma(segundos)}"
