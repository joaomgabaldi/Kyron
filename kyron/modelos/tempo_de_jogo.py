# tempo_de_jogo.py
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""O que a página "Tempo de jogo" mostra (`tempoDeJogo`): caminho, cartões, linhas, gráfico e hábitos, já em texto.

Ao abrir (e ao fim de cada sincronização da PSN), lê numa thread os jogos da store com tempo, o histórico de sessões
e os dados do PlayStation, e guarda os itens. Trocar visão, período ou caminho só refaz o cálculo
(`utils/tempo_de_jogo.py`) e os textos (`_refazer`, sempre no idioma atual), sem reler o disco. Mesclar e separar
gravam em `playstation/dados.py`.
"""

import dataclasses
import logging
import threading
import weakref
from collections import defaultdict
from datetime import date, datetime, timedelta
from functools import partial
from typing import Any, Callable

from PySide6.QtCore import Property, QObject, Signal, Slot

from kyron import idioma, shared
from kyron.playstation import capas, conta, dados, sincronizacao, versoes
from kyron.playstation.biblioteca import id_do_jogo
from kyron.jogo import STATUS_LABELS
from kyron.modelos.ordem import _url_da_capa
from kyron.utils import miniaturas, session_log
from kyron.utils.format_playtime import format_playtime
from kyron.utils.tempo_de_jogo import habitos as grade_de_habitos
from kyron.utils.tempo_de_jogo import (
    Item,
    JogoConsolidado,
    Periodo,
    agrupar,
    ano_de,
    consolidar,
    intervalo,
    montar_jogo,
)
from kyron.utils.texto import sem_acento_nem_caixa
from kyron.utils.thread_principal import na_thread_principal

_PERIODOS = ("semana", "mes", "ano", "tudo")
_ICONES = {
    "resumo": "view-reveal", "jogos": "input-gaming", "plataformas": "computer", "generos": "starred",
    "status": "object-select", "lancamento": "x-office-calendar", "desenvolvedoras": "applications-engineering",
    "habitos": "user-available",
}  # fmt: skip
_PLATAFORMAS = {"pc": "PC", "ps4": "PS4", "ps5": "PS5"}
# Nessas visões as linhas do primeiro nível já são os jogos.
_SO_JOGOS = ("resumo", "jogos")
# As linhas da lista de "Mesclar versões" são criadas todas de uma vez.
_MAXIMO_DE_CANDIDATOS = 50

_PADRAO: dict[str, Any] = {
    "visoes": [], "visao": "resumo", "periodo": "mes", "rotuloDoPeriodo": "", "podeAvancar": False, "caminho": [],
    "cartoes": [], "linhas": [], "notaSemData": "", "grafico": [], "habitos": {}, "detalhe": {},
    "avisoDosDados": "", "contaConectada": False, "temPlaystation": False, "carregando": False,
}  # fmt: skip


def _hoje() -> date:
    return date.today()


def _iniciar(alvo: Callable[[], None]) -> None:
    threading.Thread(target=alvo, name="tempo-de-jogo", daemon=True).start()


def _capa_do_pc(jogo: Any) -> str:
    caminho = jogo.get_cover_path()
    return miniaturas.url(jogo.game_id, caminho) or _url_da_capa(caminho)


def _ler(store: Any) -> tuple[list[Item], dict[str, str]]:
    """Os itens do PC (inclusive removidos e bloqueados) e do PlayStation, e as mesclas."""
    por_jogo: dict[str, list[tuple[int, int]]] = defaultdict(list)
    for sessao in session_log.load():
        por_jogo[sessao["game_id"]].append((sessao["end"], sessao["seconds"]))
    itens, na_biblioteca = [], {}
    # As sessões de um jogo que não existe mais ficam de fora: só se procuram as dos jogos da store.
    for jogo in store:
        if jogo.do_playstation:
            na_biblioteca[jogo.game_id] = jogo
            continue
        sessoes = sorted(por_jogo.get(jogo.game_id, []))
        itens.append(
            Item(
                chave=f"pc:{jogo.game_id}", nome=jogo.name, plataforma="pc", total=max(0, jogo.playtime), sessoes=sessoes,
                vezes=None, genero=jogo.genre, desenvolvedora=jogo.developer, ano=ano_de(jogo.release_date),
                status=jogo.status or "", primeira=None, ultima=None, game_id=jogo.game_id,
                imagem=_capa_do_pc(jogo) if jogo.playtime > 0 or sessoes else "", na_biblioteca=versoes.na_biblioteca(jogo),
            )
        )  # fmt: skip
    # Daqui em diante `imagem` é a URL local da capa, nunca a da Sony.
    do_playstation = []
    for item in dados.itens():
        campos = {"imagem": capas.url(item.imagem)}
        if (jogo := na_biblioteca.get(id_do_jogo(item.chave.rsplit(":", 1)[1]))) is not None:
            campos |= {
                "nome": jogo.name or item.nome, "nome_original": item.nome,  # o editado no app e o da Sony
                "genero": jogo.genre, "desenvolvedora": jogo.developer, "ano": ano_de(jogo.release_date), "status": jogo.status or "",
            }  # fmt: skip
        do_playstation.append(dataclasses.replace(item, **campos))
    return itens + do_playstation, dados.mesclas()


def _consolidar(itens: list[Item], mesclas: dict[str, str]) -> list[JogoConsolidado]:
    # Os do PC sem tempo não aparecem, mas contam na junção: é com um deles que a versão do PlayStation pode estar na grade.
    jogos = []
    for inteiro in consolidar(itens, mesclas):
        partes = [item for item in inteiro.itens if item.plataforma != "pc" or item.total > 0 or item.sessoes]
        if not partes:
            continue
        jogos.append(jogo := montar_jogo(partes))
        if all(item.plataforma != "pc" for item in partes):
            jogo.sem_tempo = next((item for item in inteiro.itens if item.plataforma == "pc" and item.na_biblioteca), None)
        # Jogo mesclado com o PC: gênero, desenvolvedora e ano são só os do PC, mesmo vazios.
        if any(item.plataforma == "pc" for item in jogo.itens):
            jogo.itens = [
                item if item.plataforma == "pc" else dataclasses.replace(item, genero=None, desenvolvedora=None, ano=None)
                for item in jogo.itens
            ]
    return jogos


def _titulos_das_visoes() -> dict[str, str]:
    return {
        "resumo": _("Resumo"), "jogos": _("Jogos"), "plataformas": _("Plataformas"), "generos": _("Gêneros"),
        "status": _("Status"), "lancamento": _("Ano de lançamento"), "desenvolvedoras": _("Desenvolvedoras"),
        "habitos": _("Hábitos"),
    }  # fmt: skip


def _nome_do_grupo(visao: str, chave: str) -> str:
    if visao == "plataformas":
        return _PLATAFORMAS.get(chave, chave)
    if visao == "status":
        return STATUS_LABELS.get(chave) or _("Sem informação")
    if not chave:
        return _("Sem gênero") if visao == "generos" else _("Sem informação")
    return chave


def _capa(itens: list[Item]) -> str:
    """A capa do jogo: a do PC e, na falta dela, a do PlayStation."""
    return next((i.imagem for i in sorted(itens, key=lambda i: i.plataforma != "pc") if i.imagem), "")


def aviso_dos_dados() -> str:
    return {
        "danificado": _(
            "Os dados do PlayStation estavam danificados e serão obtidos novamente. As versões mescladas manualmente precisam "
            "ser mescladas de novo."
        ),
        "versao": _(
            "Os dados do PlayStation foram gravados por uma versão mais recente do Kyron. Atualize o aplicativo para voltar a "
            "registrar o tempo de jogo do PlayStation."
        ),
        "preso": _("Não foi possível ler os dados do PlayStation. Abra esta página novamente em alguns instantes."),
    }.get(dados.situacao(), "")


def _numero(valor: int) -> str:
    return idioma.qlocale().toString(valor)


def _data(instante: int | None) -> str:
    return idioma.data_curta(datetime.fromtimestamp(instante)) if instante else ""


def _prop(tipo: Any, nome: str, notify: Any) -> Property:
    return Property(tipo, lambda self: self._v[nome], notify=notify)


class TempoDeJogo(QObject):
    mudou = Signal()
    # Só quando as linhas de fato mudam: a lista recriada a cada aviso (a sincronização avisa duas vezes) tiraria o foco dela.
    linhasMudaram = Signal()

    _p = partial(_prop, notify=mudou)
    visoes = _p("QVariantList", "visoes")
    visao = _p(str, "visao")
    periodo = _p(str, "periodo")
    rotuloDoPeriodo = _p(str, "rotuloDoPeriodo")  # noqa: N815
    podeAvancar = _p(bool, "podeAvancar")  # noqa: N815
    caminho = _p("QVariantList", "caminho")
    cartoes = _p("QVariantList", "cartoes")
    linhas = _prop("QVariantList", "linhas", linhasMudaram)
    notaSemData = _p(str, "notaSemData")  # noqa: N815
    grafico = _p("QVariantList", "grafico")
    habitos = _p("QVariantMap", "habitos")
    detalhe = _p("QVariantMap", "detalhe")
    avisoDosDados = _p(str, "avisoDosDados")  # noqa: N815
    contaConectada = _p(bool, "contaConectada")  # noqa: N815
    temPlaystation = _p(bool, "temPlaystation")  # noqa: N815
    carregando = _p(bool, "carregando")
    del _p

    def __init__(self, store: Any, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._store = store
        self._v: dict[str, Any] = dict(_PADRAO)
        self._itens: list[Item] = []
        self._mesclas: dict[str, str] = {}
        self._jogos: list[JogoConsolidado] = []
        self._deslocamento = 0
        # Chaves do caminho abaixo da visão: o grupo (nas visões com grupos) e um item do jogo aberto.
        self._pilha: list[str] = []
        # Aberto pela página de um jogo do PlayStation: o id dele, até o detalhe abrir, e o que a tela mostrava antes.
        self._pedido = ""
        self._antes: tuple[str, str, int, list[str]] | None = None
        self._aberto = False
        self._abertura = 0
        self._geracao = 0
        self._ouvintes: list[Callable[[], None]] = []

    # --- abrir, ler e ouvir ---

    @Slot(result=int)
    def abrir(self) -> int:
        """Abre para uma página e devolve o número dela, que o `fechar` pede de volta. Os dados são um só: a página nova toma o
        lugar da que ainda não fechou."""
        self.fechar()
        return self._abrir()

    def _abrir(self) -> int:
        self._aberto = True
        self._abertura += 1
        fraco = weakref.ref(self)
        self._ouvintes = [
            sincronizacao.ao_terminar(lambda: (m := fraco()) is not None and m._sincronizou()),
            conta.ao_mudar(lambda: (m := fraco()) is not None and m._refazer()),
        ]
        sincronizacao.talvez()
        self._v["carregando"] = True
        self._refazer()  # Com os dados da última abertura, até a leitura chegar.
        self._recarregar()
        return self._abertura

    @Slot(str, result=int)
    def abrirNoJogo(self, game_id: str) -> int:  # noqa: N802
        """Abre no detalhe de um jogo do PlayStation, em todo o período, como o total da página dele. Ao fechar, a visão, o
        período e o nível voltam ao que eram."""
        self.fechar()
        self._antes = (self._v["visao"], self._v["periodo"], self._deslocamento, self._pilha)
        self._v["visao"], self._v["periodo"], self._deslocamento, self._pilha = "jogos", "tudo", 0, []
        self._pedido = game_id
        self._ir_ao_pedido()
        return self._abrir()

    def _ir_ao_pedido(self) -> None:
        for item in self._itens if self._pedido else ():
            if item.plataforma != "pc" and id_do_jogo(item.chave.rsplit(":", 1)[1]) == self._pedido:
                self._pilha, self._pedido = [item.chave], ""
                return

    @Slot(int)
    def fechar(self, abertura: int = 0) -> None:
        """``abertura``: o número da página que fecha; se outra já tomou o lugar dela, nada. Sem ele, fecha a que houver."""
        if abertura and abertura != self._abertura:
            return
        self._pedido = ""
        if self._antes is not None:
            self._v["visao"], self._v["periodo"], self._deslocamento, self._pilha = self._antes
            self._antes = None
        self._aberto = False
        self._geracao += 1
        for remover in self._ouvintes:
            remover()
        self._ouvintes = []

    @Slot()
    def recarregar(self) -> None:
        """Relê os números com a página aberta (uma sessão foi excluída no histórico)."""
        if self._aberto:
            self._recarregar()

    def _recarregar(self) -> None:
        self._geracao += 1
        geracao, fraco, store = self._geracao, weakref.ref(self), self._store

        def ler() -> None:
            try:
                lido = _ler(store)
            except Exception:  # noqa: BLE001
                # A página fica com o que já mostrava, sem o indicador de carregando.
                logging.exception("Não foi possível ler o tempo de jogo")
                na_thread_principal(_entregar, fraco, geracao, None)
                return
            na_thread_principal(_entregar, fraco, geracao, lido)

        _iniciar(ler)

    def _receber(self, geracao: int, lido: tuple[list[Item], dict[str, str]] | None) -> None:
        if geracao != self._geracao or not self._aberto:
            return
        self._v["carregando"] = False
        if lido is not None:
            self._itens, self._mesclas = lido
            self._jogos = _consolidar(self._itens, self._mesclas)
            self._ir_ao_pedido()
        self._refazer()

    def _sincronizou(self) -> None:
        self._refazer()
        self.recarregar()

    # --- navegação ---

    @Slot(str)
    def escolherVisao(self, visao: str) -> None:  # noqa: N802
        if visao in _ICONES:
            self._v["visao"], self._pilha = visao, []
            self._refazer()

    @Slot(str)
    def escolherPeriodo(self, periodo: str) -> None:  # noqa: N802
        if periodo in _PERIODOS:
            self._v["periodo"], self._deslocamento = periodo, 0
            self._refazer()

    @Slot(int)
    def deslocar(self, passos: int) -> None:
        if self._v["periodo"] != "tudo":
            self._deslocamento = min(0, self._deslocamento + passos)
            self._refazer()

    @Slot(str)
    def entrar(self, chave: str) -> None:
        if any(linha["chave"] == chave for linha in self._v["linhas"]):
            self._pilha.append(chave)
            self._refazer()

    @Slot()
    def voltar(self) -> None:
        if self._pilha:
            self._pilha.pop()
            self._refazer()

    # --- mesclar e separar ---

    @Slot(str, str)
    def mesclar(self, item: str, com: str) -> None:
        """Nada muda na tela antes de a escolha estar gravada."""
        versoes.mesclar(self._partes(item), com, partial(_gravou, weakref.ref(self), _("Não foi possível mesclar as versões. Tente novamente.")))

    @Slot(str, str, result=str)
    def conflitoDaMescla(self, item: str, com: str) -> str:  # noqa: N802
        """De quem são o status, a nota e a anotação que valeriam, se a mescla trocasse algum preenchido; senão ``""``."""
        jogo = versoes.vencedor_da_mescla(self._partes(item), com)
        return f"{jogo.name} ({_PLATAFORMAS[versoes.plataforma_de(jogo)]})" if jogo is not None else ""

    def _partes(self, chave: str) -> list[str]:
        jogo = self._jogo_de(chave)
        return [parte.chave for parte in jogo.itens] if jogo is not None else [chave]

    @Slot(str)
    def separar(self, item: str) -> None:
        """Separa todas as versões do jogo de ``item``."""
        versoes.separar(self._partes(item), partial(_gravou, weakref.ref(self), _("Não foi possível separar as versões. Tente novamente.")))

    def _remesclar(self) -> None:
        self._mesclas = versoes.mesclas()
        self._jogos = _consolidar(self._itens, self._mesclas)
        self._refazer()
        # Uma leitura começada antes traria as mesclas antigas: ela é descartada e outra começa.
        self.recarregar()

    @Slot(str, result="QVariantMap")
    def candidatos(self, busca: str) -> dict[str, Any]:
        """Os outros jogos (do PC e do PlayStation) cujo nome contém ``busca``, para "Mesclar versões", e se há mais deles."""
        atual = self._jogo_de(self._pilha[-1]) if self._v["detalhe"] else None
        procurado = sem_acento_nem_caixa(busca.strip())
        achados = [
            {"chave": jogo.chave, "nome": jogo.nome, "plataforma": self._rotulo_das_plataformas(jogo.itens)}
            for jogo in sorted(self._jogos, key=lambda jogo: sem_acento_nem_caixa(jogo.nome))
            if jogo is not atual and procurado in sem_acento_nem_caixa(jogo.nome)
        ]
        return {"jogos": achados[:_MAXIMO_DE_CANDIDATOS], "haMais": len(achados) > _MAXIMO_DE_CANDIDATOS}

    def _jogo_de(self, chave: str) -> JogoConsolidado | None:
        return next((jogo for jogo in self._jogos if any(item.chave == chave for item in jogo.itens)), None)

    def _tem_playstation(self) -> bool:
        return any(item.plataforma != "pc" for item in self._itens)

    # --- textos ---

    @staticmethod
    def _rotulo_das_plataformas(itens: list[Item]) -> str:
        """"PC · PS5" quando há PlayStation; só o PC não leva rótulo."""
        plataformas = sorted({item.plataforma for item in itens}, key=list(_PLATAFORMAS).index)
        return " · ".join(_PLATAFORMAS[p] for p in plataformas) if plataformas != ["pc"] else ""

    def _refazer(self) -> None:
        """Refaz tudo o que a tela mostra a partir dos itens guardados, no idioma atual."""
        visao, periodo = self._v["visao"], self._v["periodo"]
        hoje = _hoje()
        primeiro_dia = idioma.primeiro_dia_da_semana()
        faixa = intervalo(Periodo(periodo, self._deslocamento), hoje, primeiro_dia)
        titulos = _titulos_das_visoes()
        v: dict[str, Any] = {
            "visoes": [{"id": id_, "titulo": titulos[id_], "icone": _ICONES[id_]} for id_ in _ICONES],
            "rotuloDoPeriodo": self._rotulo_do_periodo(periodo, faixa),
            "podeAvancar": periodo != "tudo" and self._deslocamento < 0,
            "caminho": [titulos[visao]], "cartoes": [], "linhas": [], "notaSemData": "", "grafico": [], "habitos": {},
            "detalhe": {}, "avisoDosDados": aviso_dos_dados(), "contaConectada": conta.conectada(), "temPlaystation": self._tem_playstation(),
        }  # fmt: skip
        if visao == "habitos":
            self._pilha = []
            v["habitos"] = self._habitos(faixa, primeiro_dia)
        else:
            self._nivel(v, visao, faixa)
        linhas_mudaram = v["linhas"] != self._v["linhas"]
        self._v.update(v)
        self.mudou.emit()
        if linhas_mudaram:
            self.linhasMudaram.emit()

    def _nivel(self, v: dict[str, Any], visao: str, faixa: tuple[int, int] | None) -> None:
        """Caminho, cartões, linhas, gráfico e detalhe do nível em que a pilha está."""
        tudo = agrupar(self._jogos, "resumo", faixa)
        total_geral = tudo[0].segundos if tudo else 0
        grupos = tudo if visao in _SO_JOGOS else agrupar(self._jogos, visao, faixa)
        nivel_do_jogo = 1 if visao in _SO_JOGOS else 2
        pilha = self._pilha[:nivel_do_jogo]
        plataforma = None
        # (jogo, itens que contam) do nível; na raiz, tudo.
        escopo = [(jogo, jogo.itens) for jogo in (tudo[0].jogos if tudo else [])]
        if visao not in _SO_JOGOS and pilha:
            grupo = next((g for g in grupos if g.chave == pilha[0]), None)
            if grupo is None:
                pilha = []  # O grupo não tem tempo no período escolhido: volta à raiz.
            else:
                v["caminho"].append(_nome_do_grupo(visao, grupo.chave))
                plataforma = grupo.chave if visao == "plataformas" else None
                escopo = [(jogo, [i for i in jogo.itens if plataforma in (None, i.plataforma)]) for jogo in grupo.jogos]
        jogo_aberto = self._jogo_de(pilha[-1]) if len(pilha) == nivel_do_jogo else None
        if jogo_aberto is None and len(pilha) == nivel_do_jogo:
            pilha.pop()
        self._pilha = pilha

        if jogo_aberto is not None:
            itens = [i for i in jogo_aberto.itens if plataforma in (None, i.plataforma)]
            escopo = [(jogo_aberto, itens)]
            v["caminho"].append(jogo_aberto.nome)
            v["detalhe"] = self._detalhe(jogo_aberto, itens, faixa)
        elif visao in _SO_JOGOS or pilha:
            v["linhas"] = self._linhas_de_jogos(escopo, faixa)
        else:
            v["linhas"] = self._linhas_de_grupos(visao, grupos)

        self._cartoes(v, escopo, faixa, total_geral, dentro=bool(pilha), resumo=visao == "resumo" and not pilha)
        v["grafico"] = self._grafico(escopo, faixa)

    @staticmethod
    def _linhas_de_grupos(visao: str, grupos: list) -> list[dict[str, Any]]:
        maior = max((g.segundos for g in grupos), default=0) or 1
        return [
            {
                "chave": g.chave, "nome": _nome_do_grupo(visao, g.chave), "texto": format_playtime(g.segundos), "temDetalhe": True,
                "fracao": g.segundos / maior, "plataforma": "", "ehJogo": False, "ehPlaystation": visao == "plataformas" and g.chave != "pc",
                "capa": "", "fracaoPs": g.segundos / maior if visao == "plataformas" and g.chave != "pc" else 0.0,
            }  # fmt: skip
            for g in grupos
        ]

    def _linhas_de_jogos(self, escopo: list, faixa: tuple[int, int] | None) -> list[dict[str, Any]]:
        contados = [(sum(i.segundos_em(faixa) for i in itens), jogo, itens) for jogo, itens in escopo]
        contados = [linha for linha in contados if linha[0] > 0]
        maior = max((segundos for segundos, _j, _i in contados), default=0) or 1
        return [
            {
                "chave": jogo.chave, "nome": jogo.nome, "texto": format_playtime(segundos), "fracao": segundos / maior,
                "plataforma": self._rotulo_das_plataformas(itens), "ehJogo": True,
                # Um jogo só do PC vai direto ao histórico de sessões.
                "temDetalhe": len(itens) > 1 or itens[0].plataforma != "pc",
                "capa": _capa(itens) or _capa(jogo.itens),
                "ehPlaystation": all(i.plataforma != "pc" for i in itens),
                # A parte do PlayStation na barra (o jogo mesclado tem a barra dividida).
                "fracaoPs": sum(i.segundos_em(faixa) for i in itens if i.plataforma != "pc") / maior,
            }  # fmt: skip
            for segundos, jogo, itens in contados
        ]

    def _cartoes(self, v: dict, escopo: list, faixa: tuple[int, int] | None, total_geral: int, dentro: bool, resumo: bool) -> None:
        itens = [i for _jogo, partes in escopo for i in partes]
        segundos = sum(i.segundos_em(faixa) for i in itens)
        sem_data = sum(i.sem_data for i in itens) if faixa is None else 0
        cartoes = [{"valor": format_playtime(segundos), "rotulo": _("Tempo de jogo"), "asterisco": sem_data > 0}]
        if sem_data > 0:
            v["notaSemData"] = _(
                "* Inclui {} de tempo sem data conhecida; esse tempo não aparece nos outros períodos."
            ).format(format_playtime(sem_data))
        local = idioma.qlocale()
        if dentro and total_geral > 0:
            cartoes.append({"valor": f"{_numero(round(100 * segundos / total_geral))}{local.percent()}", "rotulo": _("do total"), "asterisco": False})
        if not v["detalhe"]:
            jogos = sum(1 for _jogo, partes in escopo if sum(i.segundos_em(faixa) for i in partes) > 0)
            cartoes.append({"valor": _numero(jogos), "rotulo": ngettext("jogo", "jogos", jogos), "asterisco": False})
        # Só as sessões do PC: a sessão do PlayStation é a soma entre duas sincronizações, não uma sessão de verdade.
        do_pc = [s for i in itens if i.plataforma == "pc" for _fim, s in i.sessoes_em(faixa)]
        if do_pc:
            rotulo = _("Média por sessão no PC") if any(i.plataforma != "pc" for i in itens) else _("Média por sessão")
            cartoes.append({"valor": format_playtime(sum(do_pc) // len(do_pc)), "rotulo": rotulo, "asterisco": False})
        if resumo and segundos > 0:
            por_plataforma: dict[str, int] = defaultdict(int)
            for i in itens:
                por_plataforma[i.plataforma] += i.segundos_em(faixa)
            mais = max(por_plataforma, key=lambda p: por_plataforma[p])
            cartoes.append({"valor": _PLATAFORMAS[mais], "rotulo": _("Plataforma mais jogada"), "asterisco": False})
            cartoes.append({"valor": v["linhas"][0]["nome"], "rotulo": _("Jogo mais jogado"), "asterisco": False})
        v["cartoes"] = cartoes

    @staticmethod
    def _detalhe(jogo: JogoConsolidado, itens: list[Item], faixa: tuple[int, int] | None) -> dict[str, Any]:
        do_pc = [i for i in itens if i.plataforma == "pc"]
        do_ps = [
            {"end": fim, "seconds": segundos, "plataforma": i.plataforma} for i in itens if i.plataforma != "pc" for fim, segundos in i.sessoes
        ]

        def rotulo(item: Item) -> str:
            nome = _PLATAFORMAS[item.plataforma]
            return f"{nome} · {item.nome}" if item.plataforma == "pc" and len(do_pc) > 1 else nome

        # O do PC nunca jogado também abre o histórico, se as versões do PlayStation têm o que mostrar nele.
        com_historico = do_pc or ([jogo.sem_tempo] if jogo.sem_tempo is not None and do_ps else [])
        return {
            "chave": jogo.chave,
            "nome": jogo.nome,
            # O histórico de um jogo do PC soma as versões do PlayStation à vista neste nível.
            "historicos": [{"gameId": i.game_id, "nome": i.nome, "playstation": do_ps} for i in com_historico],
            "plataformas": [{"rotulo": rotulo(i), "texto": format_playtime(i.segundos_em(faixa))} for i in itens],
            # Tudo da PSN, de todo o período: média por sessão = tempo total ÷ vezes aberto.
            "playstation": [
                {
                    "chave": i.chave, "plataforma": _PLATAFORMAS[i.plataforma], "primeira": _data(i.primeira),
                    "ultima": _data(i.ultima), "vezes": _numero(i.vezes or 0), "total": format_playtime(i.total),
                    "media": format_playtime(i.total // i.vezes) if i.vezes else "", "capa": i.imagem,
                }  # fmt: skip
                for i in itens
                if i.plataforma != "pc"
            ],
            "podeSeparar": len(jogo.itens) > 1,
        }

    def _rotulo_do_periodo(self, periodo: str, faixa: tuple[int, int] | None) -> str:
        if faixa is None:
            return _("Todo o período")
        inicio = date.fromtimestamp(faixa[0])
        if periodo == "ano":
            return str(inicio.year)
        if periodo == "mes":
            return _("{0} de {1}").format(idioma.nome_do_mes(inicio.month), inicio.year)
        # shortcut: a semana não diz o ano, mudar se voltar a anos anteriores confundir.
        fim = inicio + timedelta(days=6)
        if inicio.month == fim.month:
            return _("Semana de {0} a {1} de {2}").format(inicio.day, fim.day, idioma.nome_do_mes(inicio.month))
        return _("Semana de {0} de {1} a {2} de {3}").format(
            inicio.day, idioma.nome_do_mes(inicio.month), fim.day, idioma.nome_do_mes(fim.month)
        )

    def _grafico(self, escopo: list, faixa: tuple[int, int] | None) -> list[dict[str, Any]]:
        """Horas do período por dia (semana, mês), mês (ano) ou ano (todo o período), separadas em PC e PlayStation."""
        sessoes = [(fim, s, i.plataforma == "pc") for _jogo, itens in escopo for i in itens for fim, s in i.sessoes_em(faixa)]
        periodo = self._v["periodo"]
        if faixa is None:
            if not sessoes:
                return []
            primeiro_ano = min(date.fromtimestamp(fim).year for fim, _s, _pc in sessoes)
            chaves = list(range(primeiro_ano, _hoje().year + 1))
            rotulos = [str(ano) for ano in chaves]
            chave_de = lambda dia: dia.year  # noqa: E731
        elif periodo == "ano":
            chaves = list(range(1, 13))
            rotulos = [idioma.nome_curto_do_mes(mes) for mes in chaves]
            chave_de = lambda dia: dia.month  # noqa: E731
        else:
            inicio, fim = date.fromtimestamp(faixa[0]), date.fromtimestamp(faixa[1])
            chaves = [inicio + timedelta(days=n) for n in range((fim - inicio).days)]
            if periodo == "semana":
                rotulos = [idioma.nome_curto_do_dia(dia.weekday()) for dia in chaves]
            else:
                rotulos = [str(dia.day) for dia in chaves]
            chave_de = lambda dia: dia  # noqa: E731
        barras = {chave: [0, 0] for chave in chaves}
        for fim, segundos, eh_pc in sessoes:
            if (barra := barras.get(chave_de(date.fromtimestamp(fim)))) is not None:
                barra[0 if eh_pc else 1] += segundos
        return [
            {"rotulo": rotulo, "pc": pc, "ps": ps, "texto": format_playtime(pc + ps)}
            for rotulo, (pc, ps) in zip(rotulos, barras.values(), strict=True)
        ]

    def _habitos(self, faixa: tuple[int, int] | None, primeiro_dia: int) -> dict[str, Any]:
        grade = grade_de_habitos(self._jogos, faixa, primeiro_dia)
        maior = max(max(linha) for linha in grade) or 1
        return {
            "dias": [idioma.nome_do_dia((primeiro_dia - 1 + d) % 7) for d in range(7)],
            "horas": [idioma.hora(datetime(2000, 1, 1, h)) for h in range(24)],
            "celulas": [
                {"dia": d, "hora": h, "fracao": s / maior, "texto": format_playtime(s)}
                for d, linha in enumerate(grade)
                for h, s in enumerate(linha)
            ],
            "nota": _("Os jogos do PlayStation não entram nesta visão, pois o PlayStation não informa os horários.")
            if self._tem_playstation()
            else "",
        }


def _gravou(fraco: "weakref.ref[TempoDeJogo]", falha: str, gravou: bool) -> None:
    """O fim de uma mescla ou separação; a página pode ter fechado."""
    if not gravou:
        shared.aplicativo.avisos.adicionar(falha)
    elif (modelo := fraco()) is not None:
        modelo._remesclar()  # noqa: SLF001


def _entregar(fraco: "weakref.ref[TempoDeJogo]", geracao: int, lido: tuple[list[Item], dict[str, str]] | None) -> None:
    if (modelo := fraco()) is not None:
        modelo._receber(geracao, lido)  # noqa: SLF001
