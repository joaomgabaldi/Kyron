# detalhes.py
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""O que a página de detalhes de um jogo mostra: textos prontos, logo e fundo desfocado.

As funções puras recebem o `Jogo` e devolvem o texto da linha, ou `""` quando ela some. `DetalhesDoJogo` é o modelo que o QML
lê (`detalhes`): segue um jogo por vez e busca o logo e o desfoque fora da thread principal.

Um jogo que existe no PC e no PlayStation tem uma página só: a capa, o logo e os textos são sempre os do principal (o do
cartão da grade), e o Iniciar, os tempos, o tamanho, os DLCs, a atualização e as conquistas são os da versão mostrada.
"""

import ctypes
import logging
import threading
import weakref
from functools import partial
from pathlib import Path
from typing import Any
from urllib.parse import quote, unquote

from PySide6.QtCore import Property, QCoreApplication, QEvent, QObject, Qt, Signal, Slot
from PySide6.QtGui import QGuiApplication, QImage
from PySide6.QtQuick import QQuickImageProvider

from kyron.emuladores import ini
from kyron.jogo import STATUS_LABELS, Jogo, status_label
from kyron.modelos.ordem import Linha, _url_da_capa, url_da_copia  # noqa: PLC2701
from kyron.playstation import versoes
from kyron.playstation.versoes import Versao
from kyron.utils import copias_animadas, desfoque, game_logo, session_log
from kyron.utils.format_playtime import format_playtime, format_size
from kyron.utils.hltb import format_hltb_time
from kyron.utils.open_uri import abrir_url
from kyron.utils.relative_date import relative_date
from kyron.utils.steam import exibir_data_de_lancamento, format_release_date
from kyron.utils.thread_principal import na_thread_principal

_COLUNAS_HLTB = (_("História"), _("Extras"), _("Completista"))
_CHAVES_HLTB = ("hltb_main", "hltb_main_extra", "hltb_completionist")
_RESERVA = desfoque.LUMINANCIA_RESERVA
# Sem capa, o fundo é o placeholder pequeno esticado, sem desfoque.
_FUNDO_SEM_CAPA = (Path(__file__).resolve().parent.parent.parent / "data" / "library_placeholder_small.svg").as_uri()
_PREFIXO_VIVO = "vivo-"  # o fundo do Big Picture, ao lado do desfoque da página
_BUSCAS = {
    "igdb": "https://www.igdb.com/search?type=1&q=",
    "sgdb": "https://www.steamgriddb.com/search/grids?term=",
    "pcgw": "https://www.pcgamingwiki.com/w/index.php?search=",
    "hltb": "https://howlongtobeat.com/?q=",
}


def data_de_lancamento(jogo: Jogo) -> str:
    data = exibir_data_de_lancamento(format_release_date(jogo.release_date))
    return _("Data de lançamento: {}").format(data) if data else ""


def nota(jogo: Jogo) -> str:
    """Cheias até a nota, vazias depois: cinco símbolos sempre, para comparar pelo desenho."""
    estrelas = jogo.stars
    return _("Minha nota: {}").format("★" * estrelas + "☆" * (5 - estrelas)) if estrelas else ""


def metacritic(jogo: Jogo) -> str:
    return _("Metacritic: {}").format(jogo.metacritic) if jogo.metacritic is not None else ""


def avaliacoes(jogo: Jogo) -> str:
    return _("Avaliações: {}").format(jogo.steam_review) if jogo.steam_review else ""


def controle(jogo: Jogo) -> str:
    """Só os dois estados que a Steam afirma: sem nenhum, a linha some em vez de dizer "sem suporte"."""
    return {
        "full": _("Compatibilidade total com controle"),
        "partial": _("Compatibilidade parcial com controle"),
    }.get(jogo.controller_support or "", "")


def adicionado(jogo: Jogo) -> str:
    return _("Adicionado: {}").format(relative_date(jogo.added))


def jogado_por_ultimo(*jogos: Jogo) -> str:
    ultima = versoes.tempo_e_ultima(*jogos)[1]
    data = relative_date(ultima) if ultima else _("nunca")
    return _("Jogado por último: {}").format(data)


def tempo_de_jogo(*jogos: Jogo) -> str:
    segundos = versoes.tempo_e_ultima(*jogos)[0]
    return _("Tempo de jogo: {}").format(format_playtime(segundos)) if segundos else ""


def tamanho(jogo: Jogo) -> str:
    """Some num zerado (a instalação não existe mais) e num jogo ainda não medido."""
    texto = "" if jogo.zerado else format_size(jogo.install_size)
    return _("Tamanho: {}").format(texto) if texto else ""


def rotulo_do_status(jogo: Jogo) -> str:
    return status_label(jogo.status) or _("Definir status")


def hltb(jogo: Jogo) -> dict:
    """O bloco do HowLongToBeat: um cartão de células, ou a tabela de capítulos (nunca os dois); sem nenhum dos dois, o bloco some.

    Cada célula vem com `separador`: a linha vertical à esquerda dela, que só existe quando há uma célula visível antes; ligá-lo
    à célula da direita faz um buraco no meio colapsar certo.
    """
    colunas = list(_COLUNAS_HLTB)
    if capitulos := (jogo.hltb_chapters or []):
        return {
            "colunas": colunas,
            "celulas": [],
            "capitulos": [
                {
                    "rotulo": _("Capítulo {}").format(capitulo.get("number") or numero),
                    "valores": [format_hltb_time(capitulo.get(chave)) for chave in _CHAVES_HLTB],
                }
                for numero, capitulo in enumerate(capitulos, start=1)
            ],
        }
    visiveis = [bool(segundos) for segundos in jogo.hltb_times]
    celulas = [
        {"rotulo": rotulo, "valor": format_hltb_time(segundos), "separador": any(visiveis[:i])}
        for i, (rotulo, segundos) in enumerate(zip(colunas, jogo.hltb_times))
        if visiveis[i]
    ]
    return {"colunas": colunas, "celulas": celulas, "capitulos": []}


def mostra_anotacao(jogo: Jogo) -> bool:
    """O botão da anotação: em "Jogando" ou com texto (senão o texto ficaria preso). Num zerado, só com texto."""
    texto = (jogo.notes or "").strip()
    if jogo.zerado:
        return bool(texto)
    return jogo.status == "playing" or bool(texto)


def dica_da_anotacao(jogo: Jogo) -> str:
    return _("Ver onde você parou neste jogo") if jogo.zerado else _("Anotar onde você parou neste jogo")


def opacidade_do_fundo(luminancia: float, alto_contraste: bool) -> float:
    return 0.3 if alto_contraste else 1 - luminancia


class _AltoContraste(ctypes.Structure):
    _fields_ = (("cbSize", ctypes.c_uint), ("dwFlags", ctypes.c_uint), ("padrao", ctypes.c_wchar_p))


def _alto_contraste() -> bool:
    """Se o Windows está em alto contraste (SPI_GETHIGHCONTRAST, bit HCF_HIGHCONTRASTON)."""
    estado = _AltoContraste(ctypes.sizeof(_AltoContraste), 0, None)
    try:
        if ctypes.windll.user32.SystemParametersInfoW(0x42, estado.cbSize, ctypes.byref(estado), 0):
            return bool(estado.dwFlags & 1)
    except (AttributeError, OSError):
        pass
    return False


def url_do_fundo_vivo(game_id: str, versao: int) -> str:
    return f"image://desfoque/{_PREFIXO_VIVO}{quote(game_id)}?v={versao}"


class ProvedorDeDesfoque(QQuickImageProvider):
    """Serve o PNG do desfoque do jogo mostrado em `image://desfoque/<id>?v=<n>` e o do Big Picture em `vivo-<id>`."""

    def __init__(self) -> None:
        super().__init__(QQuickImageProvider.ImageType.Image)
        self._lock = threading.Lock()
        self._png: dict[str, bytes] = {}

    def guardar(self, game_id: str, png: bytes, png_vivo: bytes) -> None:
        """Só o jogo mostrado precisa do seu desfoque: o anterior sai."""
        with self._lock:
            self._png = {game_id: png, _PREFIXO_VIVO + game_id: png_vivo}

    def requestImage(self, id: str, size: Any, requested_size: Any) -> QImage:  # noqa: A002, N802, ARG002
        with self._lock:
            png = self._png.get(unquote(id.split("?")[0]))
        return QImage.fromData(png, "PNG") if png else QImage()


_PADRAO: dict[str, Any] = {
    **dict.fromkeys(
        (
            "jogoId", "nome", "capa", "capaAnimada", "logo", "desenvolvedora", "publicadora",
            "dataDeLancamento", "nota", "metacritic", "avaliacoes", "genero", "controle", "descricao",
            "adicionado", "jogadoPorUltimo", "tempoDeJogo", "tamanho", "rotuloDoStatus", "status",
            "dicaDaAnotacao", "anotacao", "fundo", "fundoVivo", "versao",
        ),
        "",
    ),
    **dict.fromkeys(
        ("controleRecomendado", "zerado", "carregando", "temAtualizacao", "mostraAnotacao", "anotacaoEditavel", "temSessoes", "podeAbrir"),
        False,
    ),
    "larguraDoLogo": 0,
    "hltb": {},
    "dlcs": [],
    "versoes": [],
    "opacidadeDoFundo": 0.3,
}  # fmt: skip


def _prop(tipo: Any, nome: str, notify: Any) -> Property:
    return Property(tipo, lambda self: self._v[nome], notify=notify)


def _entregar(fraco: Any, nome: str, *args: Any) -> None:
    """Entrega na principal, se o modelo ainda existe."""
    if (modelo := fraco()) is not None:
        getattr(modelo, nome)(*args)


# As threads seguram o modelo só por referência fraca: um QObject sem pai finalizado na thread de trabalho (a última referência
# caindo ali) dá access violation; se o modelo morreu, o resultado é descartado.
def _buscar_logo(fraco: Any, jogo: Jogo) -> None:
    caminho = None
    try:
        caminho = game_logo.fetch_logo(jogo)
    except Exception:  # noqa: BLE001  # pylint: disable=broad-exception-caught
        # Sem a entrega abaixo o id ficaria na lista de buscas para sempre, e o jogo nunca mais teria logo.
        logging.warning("Erro inesperado ao buscar o logo de %s", jogo.name, exc_info=True)
    finally:
        na_thread_principal(_entregar, fraco, "_logo_chegou", jogo.game_id, caminho)


def _ler_dlcs(fraco: Any, game_id: str, inis: tuple[str, ...]) -> None:
    """Os nomes da seção [DLC] dos .ini do jogo, sem repetir o appID; lê a pasta do jogo (talvez um HD externo lento)."""
    nomes: list[str] = []
    try:
        vistos: set[str] = set()
        for caminho in inis:
            for appid, nome in ini.dlcs(Path(caminho)):
                if appid not in vistos:
                    vistos.add(appid)
                    nomes.append(nome)
    except Exception:  # noqa: BLE001  # pylint: disable=broad-exception-caught
        logging.warning("Erro inesperado ao ler os DLCs de %s", game_id, exc_info=True)
    finally:
        na_thread_principal(_entregar, fraco, "_dlcs_chegaram", game_id, inis, nomes)


def _calcular_fundo(fraco: Any, game_id: str, chave: str, caminho: Path) -> None:
    resultado = None
    try:
        resultado = desfoque.calcular(caminho)
    except Exception:  # noqa: BLE001  # pylint: disable=broad-exception-caught
        # Sem a entrega abaixo a chave ficaria marcada e o fundo parado até a capa mudar.
        logging.warning("Erro inesperado ao desfocar a capa de %s", game_id, exc_info=True)
    finally:
        na_thread_principal(_entregar, fraco, "_fundo_chegou", game_id, chave, resultado)


class DetalhesDoJogo(QObject):
    """O jogo da página de detalhes, em propriedades que o QML lê. Só na thread principal."""

    alterado = Signal()
    # Só quando as versões mudam: os botões recriados a cada `alterado` perderiam o foco.
    versoesMudaram = Signal()  # noqa: N815
    # O jogo mostrado foi excluído, removido ou saiu dos Jogos Zerados: a página deve fechar.
    sair = Signal()

    _p = partial(_prop, notify=alterado)
    jogoId = _p(str, "jogoId")  # noqa: N815
    nome = _p(str, "nome")
    capa = _p(str, "capa")
    capaAnimada = _p(str, "capaAnimada")  # noqa: N815
    logo = _p(str, "logo")
    larguraDoLogo = _p(int, "larguraDoLogo")  # noqa: N815
    desenvolvedora = _p(str, "desenvolvedora")
    publicadora = _p(str, "publicadora")
    dataDeLancamento = _p(str, "dataDeLancamento")  # noqa: N815
    nota = _p(str, "nota")
    metacritic = _p(str, "metacritic")
    avaliacoes = _p(str, "avaliacoes")
    genero = _p(str, "genero")
    controle = _p(str, "controle")
    controleRecomendado = _p(bool, "controleRecomendado")  # noqa: N815
    descricao = _p(str, "descricao")
    hltb = _p("QVariantMap", "hltb")
    dlcs = _p("QVariantList", "dlcs")
    adicionado = _p(str, "adicionado")
    jogadoPorUltimo = _p(str, "jogadoPorUltimo")  # noqa: N815
    tempoDeJogo = _p(str, "tempoDeJogo")  # noqa: N815
    tamanho = _p(str, "tamanho")
    rotuloDoStatus = _p(str, "rotuloDoStatus")  # noqa: N815
    status = _p(str, "status")  # vazio sem status: o dado da tela somente leitura, não o rótulo do botão
    zerado = _p(bool, "zerado")
    podeAbrir = _p(bool, "podeAbrir")  # noqa: N815
    carregando = _p(bool, "carregando")
    temAtualizacao = _p(bool, "temAtualizacao")  # noqa: N815
    mostraAnotacao = _p(bool, "mostraAnotacao")  # noqa: N815
    dicaDaAnotacao = _p(str, "dicaDaAnotacao")  # noqa: N815
    anotacao = _p(str, "anotacao")
    anotacaoEditavel = _p(bool, "anotacaoEditavel")  # noqa: N815
    temSessoes = _p(bool, "temSessoes")  # noqa: N815
    fundo = _p(str, "fundo")
    fundoVivo = _p(str, "fundoVivo")  # noqa: N815
    opacidadeDoFundo = _p(float, "opacidadeDoFundo")  # noqa: N815
    versao = _p(str, "versao")  # "pc", "ps5" ou "ps4"
    idDasConquistas = _p(str, "jogoId")  # noqa: N815  # o jogo cujas conquistas a página mostra: o da versão
    versoes = _prop("QVariantList", "versoes", versoesMudaram)  # os botões; vazia quando não aparecem
    del _p
    statusOpcoes = Property("QVariantList", lambda self: [[k, v] for k, v in STATUS_LABELS.items()], constant=True)  # noqa: N815

    def __init__(self, store: Any, parent: QObject | None = None, avisos: Any = None) -> None:
        super().__init__(parent)
        self._avisos = avisos  # a FilaDeAvisos, para o "excluído"
        self.provedor = ProvedorDeDesfoque()
        self._store = store
        self._v: dict[str, Any] = dict(_PADRAO)
        # Só referência fraca ao jogo: a página não pode prender um jogo que a store já soltou.
        self._jogo: weakref.ref | None = None
        self._removido = False
        # Os jogos da versão mostrada (a mesma plataforma pode ter mais de um título), e os que a página ouve.
        self._mostrados: list[str] = []
        self._ligados: list[weakref.ref] = []
        self._irmaos: list[str] = []  # as versões do jogo, a mostrada inclusive
        self._principal = ""  # de quem são a capa, o logo e os textos
        self._vista = ""  # como em `FiltrosDaBiblioteca.vista`, na abertura
        # O jogo que a página segue agora; "" depois de `sair`/`esquecer`: resultado atrasado é descartado.
        self._atual = ""
        self._luminancia = _RESERVA
        self._versao_do_fundo = 0
        self._chave_do_fundo = ""
        self._inis_dos_dlcs: tuple[str, ...] | None = None  # os .ini da última leitura dos DLCs
        self._buscas_de_logo: set[str] = set()
        # O `jogo_excluido` sai de threads do importador: a conexão enfileirada leva à principal.
        store.jogo_excluido.connect(self._excluido, Qt.ConnectionType.QueuedConnection)
        versoes.sinais.mudou.connect(self._versoes_mudaram)
        # Referência fraca: o gancho é global e o modelo pode morrer antes.
        fraca = weakref.ref(self)
        copias_animadas.soltar_da_pagina = lambda game_id: (m := fraca()) and m.soltar_copia(game_id)
        copias_animadas.ao_terminar_da_pagina = lambda game_id, resultado: (m := fraca()) and m.copia_pronta(game_id, resultado)
        # O alto contraste não tem sinal próprio no Qt 6.12; ligá-lo troca a paleta, e é por ela que reavaliamos.
        QGuiApplication.instance().paletteChanged.connect(self._tema_mudou)

    @property
    def loja(self) -> Any:
        """A loja de onde saem os jogos (outros modelos buscam o jogo por ela)."""
        return self._store

    @Slot(str, result=bool)
    def mostrar(self, game_id: str) -> bool:
        return self.mostrarNaVista(game_id, "")

    @Slot(str, str, result=bool)
    def mostrarNaVista(self, game_id: str, vista: str) -> bool:  # noqa: N802
        """Passa a seguir o jogo, na versão do PC ou na primeira que o filtro mostra (``vista`` como em
        `FiltrosDaBiblioteca.vista`); `False` (sem mudar nada) se ele não está na loja."""
        jogo = self._store.get(game_id)
        if jogo is None:
            return False
        self._desligar()
        self._vista = vista
        self._seguir(jogo, "")
        return True

    @Slot(str, result=bool)
    def mostraOJogo(self, game_id: str) -> bool:  # noqa: N802
        """Se a página segue este jogo, em qualquer versão."""
        return bool(self._atual) and game_id in (self._atual, *self._irmaos)

    @Slot(str)
    def escolherVersao(self, plataforma: str) -> None:  # noqa: N802
        """Troca de versão. A escolha vale só enquanto a página está aberta."""
        if (jogo := self._mostrado()) is not None:
            self._seguir(jogo, plataforma)

    def _partes(self, game_id: str) -> tuple[list[Versao], list[Versao]]:
        """As versões do jogo que estão na biblioteca e, delas, as que o filtro mostra."""
        # Os grupos se refazem no ciclo seguinte: uma versão que acabou de sair ainda está neles.
        todas = [p for p in versoes.do_jogo(game_id) if (j := self._store.get(p.game_id)) is not None and not j.removed]
        return todas, [p for p in todas if not self._vista or (p.plataforma == "pc") == (self._vista == "pc")]

    def _seguir(self, jogo: Jogo, plataforma: str) -> None:
        """Mostra a versão de ``plataforma`` do jogo; sem ela, a que já está na tela e, na falta das duas, a primeira."""
        todas, no_filtro = self._partes(jogo.game_id)
        partes = no_filtro or todas
        plataformas = list(dict.fromkeys(parte.plataforma for parte in partes))
        mostrados, principal = [jogo], jogo
        if plataformas:
            atual = self._v["versao"] if self._atual else ""
            plataforma = next((p for p in (plataforma, atual) if p in plataformas), plataformas[0])
            # Com dois títulos na mesma plataforma, o jogado por último responde pela versão.
            da_versao = sorted((p for p in partes if p.plataforma == plataforma), key=lambda p: p.ultima, reverse=True)
            mostrados = [self._store.get(parte.game_id) for parte in da_versao]
            principal = self._store.get(todas[0].game_id)
        jogo = mostrados[0]
        self._irmaos = [parte.game_id for parte in todas]
        self._ligar([jogo, *(self._store.get(id_) for id_ in self._irmaos)])
        if self._atual != jogo.game_id:
            self._removido = jogo.removed
        self._jogo = weakref.ref(jogo)
        self._atual = jogo.game_id
        self._mostrados = [mostrado.game_id for mostrado in mostrados]
        trocou, self._principal = self._principal != principal.game_id, principal.game_id
        botoes = [{"plataforma": p, "rotulo": p.upper()} for p in plataformas] if len(plataformas) > 1 else []
        self._atualizar(mostrados, principal, trocou, botoes)

    def _ligar(self, jogos: list[Jogo]) -> None:
        """Passa a ouvir o `atualizado` destes jogos, e só deles."""
        novos = list(dict.fromkeys(jogos))
        antigos = [jogo for ref in self._ligados if (jogo := ref()) is not None]
        if novos == antigos:
            return
        for jogo in antigos:
            try:
                jogo.atualizado.disconnect(self._ao_atualizar)
            except (RuntimeError, TypeError):
                pass
        self._ligados = [weakref.ref(jogo) for jogo in novos]
        for jogo in novos:
            # Conexão para o próprio QObject: o `atualizado` também sai de outras threads, e chega aqui na principal.
            jogo.atualizado.connect(self._ao_atualizar)

    def _desligar(self) -> None:
        self._ligar([])
        self._mostrados, self._irmaos = [], []
        self._jogo = None
        self._atual = ""
        # Um desfoque a caminho não pode travar o fundo se o mesmo jogo voltar a ser mostrado.
        self._chave_do_fundo = ""
        self._inis_dos_dlcs = None

    def soltar_copia(self, game_id: str) -> None:
        """Esvazia a cópia animada da página, e o ``AnimatedImage`` larga o arquivo. Só na principal."""
        # A capa pode ser a de outra versão.
        if game_id in (self._principal, *self._irmaos) and self._atual and self._v["capaAnimada"]:
            self._mesclar({"capaAnimada": ""})
            # O ``AnimatedImage`` só larga o arquivo quando destrói o filme, num ``deleteLater``.
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def copia_pronta(self, game_id: str, _resultado: str) -> None:
        """Uma cópia do jogo ficou pronta: a página toca a grande, sem esperar outra mudança. Só na principal."""
        # A capa pode ser a de outra versão.
        do_jogo = self._atual and game_id in (self._principal, *self._irmaos)
        if do_jogo and (jogo := self._store.get(self._principal)) is not None:
            caminho = versoes.capa_de(jogo)[1]
            # A linha só se refaz sem a cópia grande (o único caso em que a da grade serve).
            url = url_da_copia(caminho, 1) or Linha.de(jogo).capa_animada
            self._mesclar({"capaAnimada": url})

    @staticmethod
    def _copia_animada(caminho: Path | None, linha: Linha) -> str:
        """A cópia grande, ou a da grade enquanto a grande não existe."""
        return url_da_copia(caminho, 1) or linha.capa_animada

    @Slot()
    def esquecer(self) -> None:
        """A página fechou: para de seguir o jogo e descarta o que ainda estiver a caminho."""
        self._desligar()

    @Slot()
    def _ao_atualizar(self) -> None:
        jogo = self._jogo() if self._jogo else None
        if jogo is None:
            return
        removido, self._removido = self._removido, jogo.removed
        if self._store.get(self._atual) is None or (jogo.removed and (not removido or not jogo.zerado)):
            self._saiu()
            return
        self._seguir(jogo, "")

    def _saiu(self) -> None:
        """A versão mostrada saiu da biblioteca: a página passa a outra que o filtro mostre ou, sem ela, fecha."""
        # Pelas versões que a página conhecia: os grupos podem já ter sido refeitos sem a que saiu.
        for irmao in self._irmaos:
            no_filtro = [parte for parte in self._partes(irmao)[1] if parte.game_id != self._atual]
            if no_filtro:
                self._seguir(self._store.get(no_filtro[0].game_id), "")
                return
        self._desligar()  # a página fecha: sem repetir o `sair` nem buscar logo para quem ninguém vê
        self.sair.emit()

    @Slot(object)
    def _versoes_mudaram(self, ids: frozenset[str]) -> None:
        if self._atual in ids:
            self._ao_atualizar()  # que também vê se a versão mostrada saiu: este aviso pode vir antes do dela

    @Slot(str)
    def _excluido(self, game_id: str) -> None:
        if game_id == self._atual:
            self._saiu()

    def _atualizar(self, mostrados: list[Jogo], principal: Jogo, trocou: bool, botoes: list[dict[str, str]]) -> None:
        jogo = mostrados[0]
        linha = Linha.de(principal)
        no_pc = not jogo.do_playstation
        tempo = tempo_de_jogo(*mostrados)
        campos = {
            "nome": principal.name, "capa": linha.capa, "capaAnimada": self._copia_animada(versoes.capa_de(principal)[1], linha),
            "desenvolvedora": principal.developer or "", "publicadora": principal.publisher or "",
            "dataDeLancamento": data_de_lancamento(principal), "metacritic": metacritic(principal),
            "avaliacoes": avaliacoes(principal), "genero": principal.genre or "", "controle": controle(principal),
            "controleRecomendado": bool(principal.gamepad_recommended), "descricao": principal.description or "",
            "hltb": hltb(principal), "carregando": principal.loading > 0,
            "jogoId": jogo.game_id, "versao": versoes.plataforma_de(jogo), "versoes": botoes,
            "nota": nota(jogo), "adicionado": adicionado(jogo), "jogadoPorUltimo": jogado_por_ultimo(*mostrados),
            "tempoDeJogo": tempo, "tamanho": tamanho(jogo) if no_pc else "",
            "rotuloDoStatus": rotulo_do_status(jogo), "status": status_label(jogo.status), "zerado": jogo.zerado,
            "podeAbrir": no_pc and jogo.pode_abrir, "temAtualizacao": bool(no_pc and jogo.has_update and not jogo.zerado),
            "mostraAnotacao": mostra_anotacao(jogo), "dicaDaAnotacao": dica_da_anotacao(jogo),
            "anotacao": jogo.notes or "", "anotacaoEditavel": not jogo.zerado,
            # O total só abre a lista das sessões se elas existem (o tempo restaurado de um backup é um total sem sessões); lido só aqui, a cada mudança, e só de um jogo com tempo.
            "temSessoes": no_pc and bool(tempo) and bool(session_log.load(jogo.game_id)),
        }  # fmt: skip
        if trocou:
            campos.update(logo="", larguraDoLogo=0, fundo="", fundoVivo="", dlcs=[])
            self._luminancia = _RESERVA
            self._chave_do_fundo = ""
        campos.update(self._logo(principal))
        campos.update(self._fundo(principal, linha.capa))
        campos.update(self._dlcs(jogo))
        self._mesclar(campos)

    def _dlcs(self, jogo: Jogo) -> dict[str, Any]:
        """Relê os DLCs fora da principal quando a lista de .ini do jogo muda (a busca dos .ini pode achar outros)."""
        inis = tuple(jogo.inis or ()) if not jogo.do_playstation else ()
        if inis == self._inis_dos_dlcs:
            return {}
        self._inis_dos_dlcs = inis
        if not inis:
            return {"dlcs": []}
        threading.Thread(target=_ler_dlcs, args=(weakref.ref(self), jogo.game_id, inis), daemon=True).start()
        return {}

    def _dlcs_chegaram(self, game_id: str, inis: tuple[str, ...], nomes: list[str]) -> None:
        if game_id == self._atual and inis == self._inis_dos_dlcs:
            self._mesclar({"dlcs": nomes})

    def _mesclar(self, campos: dict[str, Any]) -> None:
        novo = {**self._v, **campos}
        novo["opacidadeDoFundo"] = opacidade_do_fundo(self._luminancia, _alto_contraste())
        if novo != self._v:
            versoes_mudaram = novo["versoes"] != self._v["versoes"]
            self._v = novo
            self.alterado.emit()
            if versoes_mudaram:
                self.versoesMudaram.emit()

    def _tema_mudou(self, *_args: Any) -> None:
        self._mesclar({})

    def _mostrado(self) -> Jogo | None:
        return self._jogo() if self._jogo else None

    @Slot()
    def jogar(self) -> None:
        # O botão some na tela de um zerado e na do PlayStation (que o `launch` recusa); isto cobre o que chega por outro caminho.
        if (jogo := self._mostrado()) is not None and not jogo.zerado:
            jogo.launch()

    @Slot()
    def remover(self) -> None:
        # Um zerado já saiu da biblioteca: o "Desfazer" o traria de volta desinstalado.
        if (jogo := self._mostrado()) is not None and not jogo.zerado:
            for mostrado in [m for id_ in self._mostrados if (m := self._store.get(id_)) is not None]:
                mostrado.remove_game()  # o `atualizado` dele passa a página à outra versão ou a fecha (`sair`)

    @Slot()
    def excluir(self) -> None:
        # De novo o `zerado`: a pergunta ficou na tela e o jogo pode ter mudado.
        if (jogo := self._mostrado()) is None or not jogo.zerado:
            return
        nome = jogo.name
        self._store.excluir(jogo)  # o `jogo_excluido` dela fecha a página (`sair`)
        if self._avisos is not None:
            self._avisos.adicionar(_("{} excluído").format(nome))

    @Slot(str)
    def definirStatus(self, valor: str) -> None:  # noqa: N802
        if (jogo := self._mostrado()) is None:
            return
        # O `atualizado` do `update` decide: zerado desinstalado e fora dos zerados fecha a página; zerado reinstalado volta à biblioteca e a página só troca de modo.
        jogo.definir_status(valor)
        jogo.save()
        jogo.update()

    @Slot(str)
    def buscarEm(self, site: str) -> None:  # noqa: N802
        if self._mostrado() is None or (jogo := self._store.get(self._principal)) is None:
            return
        if site == "hltb" and jogo.hltb_id:
            abrir_url(f"https://howlongtobeat.com/game/{jogo.hltb_id}")
        elif prefixo := _BUSCAS.get(site):
            abrir_url(prefixo + quote(jogo.name))

    @Slot(str)
    def gravarAnotacao(self, texto: str) -> None:  # noqa: N802
        jogo = self._mostrado()
        if jogo is None or jogo.zerado:
            return
        texto = texto.strip()
        if texto == (jogo.notes or ""):
            return
        jogo.notes = texto
        jogo.save()
        jogo.update()

    @Slot()
    def abrirAtualizacao(self) -> None:
        if (jogo := self._mostrado()) is not None and jogo.has_update and not jogo.zerado:
            # A URL vem de um feed de terceiros: o esquema é conferido em `abrir_url`.
            abrir_url(jogo.update_url)

    @Slot()
    def confirmarAtualizacao(self) -> None:
        if (jogo := self._mostrado()) is not None:
            jogo.dismiss_update()

    def _logo(self, jogo: Jogo) -> dict[str, Any]:
        """Os campos do logo em disco, se vale para o jogo; senão o título, e a busca em segundo plano."""
        caminho = game_logo.cached_logo_path(jogo)
        if caminho and (carregado := game_logo.load_logo(caminho)):
            return {"logo": _url_da_capa(carregado[0]), "larguraDoLogo": carregado[1]}
        if game_logo.logo_lookup_needed(jogo) and jogo.game_id not in self._buscas_de_logo:
            self._buscas_de_logo.add(jogo.game_id)
            threading.Thread(target=_buscar_logo, args=(weakref.ref(self), jogo), daemon=True).start()
        return {"logo": "", "larguraDoLogo": 0}

    def _logo_chegou(self, game_id: str, caminho: Path | None) -> None:
        self._buscas_de_logo.discard(game_id)
        # Julgado contra o jogo na tela, não contra um contador: voltar ao mesmo jogo com a busca de pé não pode descartar o resultado dela.
        if not caminho or not self._atual or game_id != self._principal:
            return
        if carregado := game_logo.load_logo(caminho):
            self._mesclar({"logo": _url_da_capa(carregado[0]), "larguraDoLogo": carregado[1]})

    def _fundo(self, jogo: Jogo, chave: str) -> dict[str, Any]:
        """Calcula o desfoque da capa fora da principal; a capa trocada com a página aberta o recalcula."""
        if chave and chave == self._chave_do_fundo:
            return {}
        self._chave_do_fundo = chave
        caminho = versoes.capa_de(jogo)[1]
        if caminho is None:
            self._luminancia = _RESERVA
            return {"fundo": _FUNDO_SEM_CAPA, "fundoVivo": _FUNDO_SEM_CAPA}
        threading.Thread(
            target=_calcular_fundo, args=(weakref.ref(self), jogo.game_id, chave, caminho), daemon=True
        ).start()
        return {}

    def _fundo_chegou(self, game_id: str, chave: str, resultado: desfoque.Desfoque | None) -> None:
        if not self._atual or game_id != self._principal or chave != self._chave_do_fundo:
            return
        if resultado is None:
            self._luminancia = _RESERVA
            self._mesclar({"fundo": _FUNDO_SEM_CAPA, "fundoVivo": _FUNDO_SEM_CAPA})
            return
        self.provedor.guardar(game_id, resultado.png, resultado.png_vivo)
        self._versao_do_fundo += 1
        self._luminancia = resultado.luminancia
        self._mesclar({
            "fundo": f"image://desfoque/{quote(game_id)}?v={self._versao_do_fundo}",
            "fundoVivo": url_do_fundo_vivo(game_id, self._versao_do_fundo),
        })
