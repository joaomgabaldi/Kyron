# jogo.py
#
# Copyright 2022-2023 kramo
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program.  If not, see <http://www.gnu.org/licenses/>.
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""O jogo da biblioteca; emite também nas threads do importador (conectar com `na_thread_principal` ou conexão enfileirada)."""

import logging
import os
import threading
import weakref
from contextlib import contextmanager
from pathlib import Path
from time import time
from typing import Any, Callable, Iterator, Optional

from PySide6.QtCore import QObject, Signal

from kyron import shared
from kyron.process_session import ProcessSession, sinais_do_jogo
from kyron.rastreador import ESPERA
from kyron.session_window import SessionWindow
from kyron.utils.constantes import ANIMATED_SUFFIXES, INSTANTE_MAXIMO, SUFIXOS_DE_CAPA  # noqa: F401  (o primeiro é reexportado)
from kyron.utils.run_executable import run_executable
from kyron.utils.thread_principal import na_thread_principal

# Os nomes da pasta de capas (em minúsculas, como o Windows os compara), listados uma vez, só na thread que abriu `capas_do_disco`.
_indice = threading.local()


@contextmanager
def capas_do_disco() -> Iterator[None]:
    """Na carga, ``get_cover_path`` consulta uma listagem única de ``covers_dir``, não um ``is_file`` por sufixo e jogo.

    Vale só nesta thread e só dentro do ``with``: uma capa gravada depois da listagem não aparece até ele fechar.
    """
    try:
        with os.scandir(shared.covers_dir) as entradas:
            nomes = {entrada.name.casefold() for entrada in entradas}
    except OSError:
        nomes = set()
    anterior = getattr(_indice, "nomes", None)
    _indice.nomes = nomes
    try:
        yield
    finally:
        _indice.nomes = anterior


# Tudo o que vai ao JSON do jogo, e a lista do que `update_values` aceita: uma chave arbitrária seria gravada por setattr sobre qualquer coisa da instância.
PERSISTED_ATTRS = (
    "added",
    "executable",
    "game_id",
    "source",
    "last_played",
    "playtime",
    "status",
    "rating",
    "notes",
    "name",
    "developer",
    "publisher",
    "release_date",
    "metacritic",
    "steam_review",
    "genre",
    "controller_support",
    "gamepad_recommended",
    "description",
    "steam_checked",
    "steam_appid",
    "hltb_id",
    "hltb_main",
    "hltb_main_extra",
    "hltb_completionist",
    "hltb_chapters",
    "removed",
    "blacklisted",
    "version",
    "install_size",
    "install_size_ts",
    "shortcut_mtime",
    "shortcut_path",
    "run_as_admin",
    "track_process",
    "process_executable",
    "track_updates",
    "update_available_ts",
    "update_dismissed_ts",
    "update_url",
    "conquistas",
    "ludusavi_nome",
    "saves_local_desconhecido_avisado",
    "backup_dos_saves_desligado",
    "comando_a_conferir",
    "inis",
    "idioma_proprio",
    "nome_proprio",
    "appid_manual",
    "capa_manual",
    "idiomas_steam",
    "aviso_dos_inis_ligado",
    "steam_idioma",
    "plataforma",
    "marcas",
    "antes_da_mescla",
    "ausente",
    "removido_em",
    "zerado_removido",
    "excluido",
    "incorporado",
    "preterido",
)

# O que o "Excluir" deixa no registro de um jogo do PlayStation (`Store.excluir`).
FICAM_NO_EXCLUIDO = ("game_id", "source", "name", "executable", "plataforma", "added", "version")

# O que as versões de um mesmo jogo (PC e PlayStation) têm em comum.
ANOTADOS = ("status", "rating", "notes")

_KNOWN_KEYS = frozenset(PERSISTED_ATTRS)

# Os status possíveis, na ordem de leitura. Fonte única do menu, do seletor da edição e do rótulo dos detalhes.
STATUS_LABELS = {
    "backlog": _("Quero jogar"),
    "playing": _("Jogando"),
    "beaten": _("Zerado"),
    "dropped": _("Abandonado"),
}


def _marcas_validas(marcas: Any) -> Optional[dict[str, list]]:
    """As marcas de um registro lido; uma data absurda faria um lado vencer sempre."""
    if not isinstance(marcas, dict):
        return None
    return {
        campo: marca
        for campo, marca in marcas.items()
        if campo in ANOTADOS
        and isinstance(marca, list)
        and len(marca) == 2
        and isinstance(marca[0], str)
        and marca[0]
        and type(marca[1]) in (int, float)
        and 0 <= marca[1] < INSTANTE_MAXIMO
    } or None


def _antes_da_mescla_valido(lido: Any) -> Optional[dict[str, Any]]:
    """O que um registro lido guarda de antes de uma mescla; incompleto ou fora do formato, nada: "Separar versões" deixa as cópias."""
    if not isinstance(lido, dict) or not isinstance(lido.get("id"), str) or not lido["id"] or type(lido.get("versoes")) is not int:
        return None
    for campo in ANOTADOS:
        entrada = lido.get(campo)
        if not isinstance(entrada, list) or len(entrada) != 3:
            return None
        valor, antes, depois = entrada
        if type(valor) is not type(getattr(Jogo, campo)) or (campo == "rating" and not 0 <= valor <= 5):
            return None
        if _marcas_validas({campo: depois}) is None or (antes is not None and _marcas_validas({campo: antes}) is None):
            return None
    return {chave: lido[chave] for chave in ("id", "versoes", *ANOTADOS)}


def status_label(status: str) -> str:
    """O rótulo de um status guardado, ou "" para sem status. Tolerante de propósito: um valor desconhecido (arquivo editado à mão) vira "sem status" em vez de derrubar a tela."""
    return STATUS_LABELS.get(status or "", "")


# pylint: disable=too-many-instance-attributes
class Jogo(QObject):
    atualizado = Signal()
    salvar = Signal()
    # (texto já com o nome, ação de desfazer ou "").
    aviso = Signal(str, str)
    # Leva a função que, chamada depois do "Iniciar" da pessoa, desmarca o comando e lança o jogo.
    confirmar_comando = Signal(object)
    sair_da_frente = Signal()
    # A conferência dos .ini não achou os arquivos e vai procurá-los: (jogar agora, cancelar). `inis_procurados` diz que acabou.
    procurando_inis = Signal(object, object)
    inis_procurados = Signal()

    loading: int = 0
    # Uma conferência dos .ini em andamento; e o uso único que deixa o relançamento dela passar sem conferir de novo.
    _conferindo: bool = False
    _procurando: bool = False  # a busca começou e o diálogo foi pedido
    _launch_iniciou: bool = False  # o `launch` mais recente foi o que começou a conferência
    _inis_conferidos: bool = False
    # Os jogos com o Jogar já clicado e a conferência dos .ini em curso: abrem depois, e o Big Picture não entra por cima deles.
    abrindo: "weakref.WeakSet[Jogo]" = weakref.WeakSet()
    # O `game_id` do último jogo em que se pediu para jogar.
    ultimo_pedido = ""
    _rodada: Any = None  # ({"decidido"}, jogar, cancelar) da decisão mais recente

    # Com default, ao contrário dos de identidade: um arquivo antigo sem este campo levantava AttributeError no FileManager e o jogo deixava de ser gravado.
    added: int = 0
    executable: str
    game_id: str
    source: str
    last_played: int = 0
    playtime: int = 0
    # Onde o jogo está na sua vida: escolhido à mão, nunca deduzido do tempo de jogo. "" é "sem status".
    status: str = ""
    # Nota pessoal de 1 a 5; 0 é "sem nota", e por isso a ordenação manda os sem nota para o fim.
    rating: int = 0
    # Onde você parou: texto livre, com as quebras de linha que tiver. Não é a `description` (a da Steam).
    notes: str = ""
    name: str
    developer: Optional[str] = None
    publisher: Optional[str] = None
    release_date: Optional[str] = None
    metacritic: Optional[int] = None
    steam_review: Optional[str] = None
    # Já pronto para exibição: vem das tags de usuário da Steam, sem significado estável para derivar de novo.
    genre: Optional[str] = None
    # "full" ou "partial". None é que a Steam não diz, não "sem suporte a controle" (ver SteamAPIHelper.parse_controller_support).
    controller_support: Optional[str] = None
    # "Gamepad Recommended" da Steam: mais forte que suporte total, "feito para jogar com controle".
    gamepad_recommended: bool = False
    description: Optional[str] = None
    # STEAM_METADATA_VERSION da última busca, ou 0 se o jogo é anterior à marca; o "só o que falta" lê isto, pois campos vazios podem ser legítimos.
    steam_checked: int = 0
    # O idioma do app na última busca da Steam ("pt-BR" ou "en"); "" é "pt-BR": tudo o que existe antes do campo veio em português.
    steam_idioma: str = ""
    # AppID da Steam de onde vêm os metadados; reusado nas atualizações (resolver pelo nome repetiria uma busca cujo primeiro resultado costuma ser o jogo errado).
    steam_appid: Optional[str] = None
    # Estimativas do HowLongToBeat em segundos. None é "ainda não buscado ou ninguém enviou", por isso sem default 0.
    hltb_id: Optional[int] = None
    hltb_main: Optional[int] = None
    hltb_main_extra: Optional[int] = None
    hltb_completionist: Optional[int] = None
    # Jogos vendidos como um produto mas catalogados no HowLongToBeat por capítulo: os três campos acima ficam vazios e aqui vai uma entrada por capítulo.
    hltb_chapters: Optional[list[dict]] = None
    # Tamanho da instalação em bytes e quando foi medido. Zero é "não sei" (inclusive em jogo aberto por URL de loja); a ordenação por tamanho manda os zeros para o fim.
    install_size: int = 0
    install_size_ts: int = 0
    removed: bool = False
    blacklisted: bool = False
    version: int = 0
    # Data de modificação do atalho de origem; mantida nos jogos removidos para um atalho ainda presente não readicionar um jogo excluído (salvo se mais novo).
    shortcut_mtime: int = 0
    shortcut_path: str = ""  # original .lnk/.url path, used for elevated launch
    run_as_admin: bool = False  # launch this game elevated (UAC) on Windows
    # Acompanha o tempo de jogo pelo processo do próprio jogo; só para executáveis observáveis (não Steam/Epic/UWP, que passam por um launcher).
    track_process: bool = False
    process_executable: str = ""  # exe name to watch, e.g. "game.exe"
    # Opcional por jogo: acompanha o feed de repacks atrás de um patch mais novo. Desligado por padrão (custa uma requisição de rede).
    track_updates: bool = False
    # Os .ini de emulador já ligaram o aviso uma vez: daí em diante, a escolha é do usuário.
    aviso_dos_inis_ligado: bool = False
    # pubDate (epoch, em s) do post mais novo em que o jogo foi achado e que está anunciado. 0 é "sem aviso".
    update_available_ts: int = 0
    # pubDate (epoch, em s) do último patch dispensado. Um resumo futuro só reabre o aviso se for mais novo.
    update_dismissed_ts: int = 0
    # Página de repack do patch anunciado, aberta quando o usuário age sobre o aviso; "" se não há aviso ou o resumo não trouxe link.
    update_url: str = ""
    # Acompanhar as conquistas deste jogo. Ligado por padrão; desligar não apaga o que já foi guardado.
    conquistas: bool = True
    # O nome do jogo no Ludusavi (o do manifesto, ou o do próprio jogo); "" até o primeiro backup resolvê-lo.
    ludusavi_nome: str = ""
    # O usuário já foi avisado de que o local dos saves é desconhecido (sem appID e fora do manifesto): as próximas sessões só vão para o log.
    saves_local_desconhecido_avisado: bool = False
    # O usuário escolheu "Nenhum" no Jogo no Ludusavi: o appID não religa o backup sozinho; só uma escolha explícita nas opções avançadas.
    backup_dos_saves_desligado: bool = False
    # Veio de um backup restaurado: o comando pode ter sido escrito por outra pessoa e roda num shell (ou como administrador); o primeiro lançamento o mostra e só segue com a confirmação.
    comando_a_conferir: bool = False
    # Caminhos dos .ini de emulador de Steam do jogo; None é "nunca procurado", [] é "procurado e não há".
    inis: Optional[list[str]] = None
    # Idioma e nome do jogador só deste jogo; "" segue o padrão do Kyron.
    idioma_proprio: str = ""
    nome_proprio: str = ""
    # O AppID foi escrito à mão: a leitura dos .ini não o troca mais.
    appid_manual: bool = False
    # A capa em `covers_dir` foi escolhida pela pessoa: nenhuma busca a troca.
    capa_manual: bool = False
    # Idiomas que a Steam lista para o AppID; None é "ainda não consultado".
    idiomas_steam: Optional[list[str]] = None
    # "ps5" ou "ps4", como a PSN informou; "" nos jogos do PC.
    plataforma: str = ""
    # Por campo de `ANOTADOS`, [origem, instante da última mudança], a partir da primeira junção com outra versão. A mesma
    # origem em dois registros diz que o valor já foi um só: vale o mais novo (`playstation/versoes.py`). Mora no registro
    # para ir com ele numa troca de id e num backup. Trocado, nunca alterado no lugar.
    marcas: Optional[dict[str, list]] = None
    # Desde uma mescla feita à mão, para "Separar versões" devolver: {"id": a mescla, "versoes": quantas são, campo: [valor
    # de antes, marca de antes ou None, marca com que ficou]}. A marca atual diferente da última diz que o campo foi editado.
    antes_da_mescla: Optional[dict[str, Any]] = None
    # Os três abaixo só valem com `removed`, e um registro anterior a eles conta como removido pela pessoa.
    # Saiu porque o atalho não foi encontrado: volta sozinho quando ele reaparecer.
    ausente: bool = False
    # Quando saiu (epoch, em s); 0 é "não se sabe".
    removido_em: int = 0
    # Estava em Jogos Zerados quando a pessoa clicou em Remover: saiu de lá, e "Restaurar jogo" o devolve para lá.
    zerado_removido: bool = False
    # Num conflito de dados, a pessoa ficou com o outro registro: este espera em "Jogos removidos" e só ela o traz de volta.
    preterido: bool = False
    # O "Excluir" de um jogo do PlayStation: o registro vazio só impede a sincronização de trazê-lo de volta.
    excluido: bool = False
    # [id, `added`] do registro cujos dados já estão neste e que ainda falta apagar (`utils/troca_de_id.py`).
    incorporado: Optional[list] = None

    def __del__(self) -> None:
        # Última referência solta numa thread: a principal destrói o jogo. Aqui, o `disconnect` da destruição seguraria o mutex de sinais do Qt esperando o GIL, e a principal, com o GIL, esperaria esse mutex (deadlock).
        if threading.current_thread() is not threading.main_thread():
            try:
                na_thread_principal(lambda _jogo: None, self)
            except RuntimeError:  # sem a ponte não há app: nada espera o mutex
                pass

    def __init__(self, data: dict[str, Any], parent: Optional[QObject] = None) -> None:
        super().__init__(parent)

        self.version = shared.SPEC_VERSION

        self.update_values(data)
        self._carimbados = {campo: getattr(self, campo) for campo in ANOTADOS}
        self.base_source = self.source.split("_")[0]

    @property
    def do_playstation(self) -> bool:
        """Veio da conta da PSN: é organizado aqui, e só abre no console."""
        return self.base_source == "playstation"

    @property
    def pode_abrir(self) -> bool:
        return bool(getattr(self, "executable", ""))

    @property
    def has_update(self) -> bool:
        """Há um patch a mostrar na página de detalhes: o jogo aderiu e um resumo mais novo que o dispensado está anunciado."""
        return self.track_updates and self.update_available_ts > 0

    @property
    def zerado(self) -> bool:
        """Está na página Jogos Zerados: desinstalado e marcado como Zerado, sem ter sido removido de lá."""
        fora = self.zerado_removido or self.preterido
        return self.removed and not self.blacklisted and self.status == "beaten" and not fora

    @property
    def em_removidos(self) -> bool:
        """Está em "Jogos removidos": fora da biblioteca e de Jogos Zerados, com os dados guardados."""
        return self.removed and not self.blacklisted and not self.zerado and not self._esvaziado

    @property
    def _esvaziado(self) -> bool:
        if not self.do_playstation:
            return False
        # Os excluídos antes do campo `excluido` não têm data nem dado nenhum além do que o "Excluir" deixa.
        return self.excluido or (
            not self.removido_em
            and all(
                getattr(self, campo) == getattr(Jogo, campo)
                for campo in PERSISTED_ATTRS
                if campo != "removed" and campo not in FICAM_NO_EXCLUIDO
            )
        )

    def marcar_removido(self, ausente: bool = False) -> None:
        """Tira da biblioteca ou de Jogos Zerados sem apagar nada. Quem chama salva e atualiza depois."""
        self.zerado_removido = self.zerado
        self.removed, self.ausente, self.removido_em = True, ausente, int(time())

    def restaurar(self) -> None:
        """Devolve ao lugar de onde saiu: Jogos Zerados ou a biblioteca. Quem chama salva e atualiza depois."""
        if not (self.zerado_removido and self.status == "beaten"):
            self.removed = False
        self.zerado_removido = self.ausente = self.preterido = False
        self.removido_em = 0

    def definir_status(self, status: str) -> None:
        """Troca o status; caminho único (o botão da tela e a edição). Quem chama salva e atualiza depois.

        Tirar a marca de um zerado decide para onde ele vai: com o atalho de volta na pasta (reinstalado), volta à
        biblioteca com os dados inteiros; sem ele (ou sem executável, que a carga descartaria), vai para "Jogos removidos".
        O do PlayStation não se instala aqui: volta sempre.
        """
        era_zerado = self.zerado
        self.status = status
        self.zerado_removido = False
        self.excluido = self.excluido and not status
        if (
            era_zerado
            and not self.zerado
            and (
                self.do_playstation
                or (self.executable and self.shortcut_path and Path(self.shortcut_path).is_file())
            )
        ):
            self.removed = False

    def dismiss_update(self) -> None:
        """Confirma o patch anunciado: lembra-o (``update_dismissed_ts``), zera o anunciado e esconde o aviso. Gravado na hora."""
        self.update_dismissed_ts = max(
            self.update_dismissed_ts, self.update_available_ts
        )
        self.update_available_ts = 0
        self.update_url = ""
        self.save()
        self.update()

    @property
    def stars(self) -> int:
        """``rating`` limitado a 0–5, tolerando arquivo editado à mão ("rating": 9 ou "ótimo" vira 5 ou 0)."""
        try:
            return max(0, min(5, int(self.rating)))
        except (TypeError, ValueError):
            return 0

    @property
    def hltb_times(self) -> tuple[Optional[int], Optional[int], Optional[int]]:
        """As três estimativas na ordem de exibição: principal, com extras, 100%."""
        return (self.hltb_main, self.hltb_main_extra, self.hltb_completionist)

    @property
    def has_hltb_times(self) -> bool:
        """O HowLongToBeat já respondeu para este jogo? Um jogo em capítulos conta como respondido mesmo com os três campos vazios."""
        return any(self.hltb_times) or bool(self.hltb_chapters)

    def update_values(self, data: dict[str, Any]) -> None:
        for key, value in data.items():
            if key not in _KNOWN_KEYS:
                logging.debug("Ignoring unknown field %s in a game record", key)
                continue
            setattr(self, key, value)
        # Registro editado à mão: valor de tipo errado volta ao padrão em vez de derrubar quem o usa.
        for chave in ("inis", "idiomas_steam"):
            valor = getattr(self, chave)
            if not isinstance(valor, list) or not all(isinstance(i, str) for i in valor):
                setattr(self, chave, None)
        if "marcas" in data:  # só o registro lido as traz; os metadados chegam noutra thread
            self.marcas = _marcas_validas(self.marcas)
        if "antes_da_mescla" in data:
            self.antes_da_mescla = _antes_da_mescla_valido(self.antes_da_mescla)
        if "incorporado" in data and not (
            isinstance(par := self.incorporado, list)
            and len(par) == 2
            and isinstance(par[0], str)
            and type(par[1]) in (int, float)
        ):
            self.incorporado = None
        for chave in ("idioma_proprio", "nome_proprio"):
            if not isinstance(getattr(self, chave), str):
                setattr(self, chave, "")

    def update(self) -> None:
        self.atualizado.emit()

    def carimbar(self) -> None:
        """Data o que mudou em status, nota e anotação desde a última vez, se o campo já foi de outra versão também."""
        for campo in ANOTADOS:
            valor = getattr(self, campo)
            if valor == self._carimbados[campo]:
                continue
            self._carimbados[campo] = valor
            if self.marcas and (marca := self.marcas.get(campo)):
                # Sempre à frente da anterior, mesmo com o relógio atrasado.
                self.marcas = {**self.marcas, campo: [marca[0], max(time(), marca[1] + 0.001)]}

    def receber(self, campo: str, valor: Any, marca: Optional[list]) -> None:
        """Copia um campo de outro registro com a data de lá: não é uma mudança feita neste."""
        setattr(self, campo, valor)
        self._carimbados[campo] = valor
        if marca is not None:
            self.marcas = {**(self.marcas or {}), campo: marca}

    def save(self) -> None:
        self.carimbar()  # antes do sinal: quem grava serializa noutra thread
        self.salvar.emit()

    def _avisar(self, title: str, action: str = "") -> None:
        """``title`` é um modelo em que {} é o nome do jogo."""
        self.aviso.emit(title.format(self.name), action)

    @property
    def comando_visivel(self) -> str:
        """O comando como o diálogo de conferência o mostra: invisíveis (quebra de linha, U+202E que inverte o texto) aparecem como código."""
        return "".join(
            c if c.isprintable() else f"<U+{ord(c):04X}>" for c in self.executable
        )

    def _conferir_comando(self, lancar: Callable[[], Any]) -> None:
        def confirmar() -> None:
            self.comando_a_conferir = False
            self.save()
            lancar()

        self.confirmar_comando.emit(confirmar)

    @property
    def conferindo_inis(self) -> bool:
        """A conferência que o último `launch` começou está no caminho rápido: o jogo abre em instantes, sem o diálogo."""
        return self._launch_iniciou and self._conferindo and not self._procurando

    @property
    def inis_conferidos(self) -> bool:
        """Verdadeiro só durante o relançamento que vem da conferência (quem relança depois de uma animação o repassa ao `launch`)."""
        return self._inis_conferidos

    def _nova_rodada(self, ao_confirmar: Optional[Callable[[], Any]]) -> None:
        """Uma decisão sobre a mesma busca: só a rodada mais recente lança quando ela termina."""
        ref = weakref.ref(self)  # quem guarda as respostas (a ponte) não prende o jogo
        rodada = {"decidido": False, "cancelado": False}

        def jogar() -> None:
            if rodada["decidido"] or (j := ref()) is None:
                return
            rodada["decidido"] = True
            j._inis_conferidos = True
            try:
                (ao_confirmar or j.launch)()
            finally:
                j._inis_conferidos = False

        def cancelar() -> None:
            rodada["decidido"] = rodada["cancelado"] = True

        self._rodada = (rodada, jogar, cancelar)

    def _mostrar_preparo(self) -> None:
        self._procurando = True
        _rodada, jogar, cancelar = self._rodada
        self.procurando_inis.emit(jogar, cancelar)

    def _fim_da_conferencia(self, falhou: bool = False) -> None:
        self._conferindo = self._procurando = False
        Jogo.abrindo.discard(self)
        self.inis_procurados.emit()
        # Excluído ou removido durante a busca: não abre um jogo que já saiu da biblioteca.
        if self.removed or (shared.store is not None and shared.store.get(self.game_id) is not self):
            return
        # Outro jogo foi aberto depois do clique neste: vale o último pedido, e abrir este encerraria a sessão do outro.
        if Jogo.ultimo_pedido != self.game_id and (SessionWindow.active or ProcessSession.active) is not None:
            logging.info("%s não abre: outro jogo começou durante a conferência", self.name)
            return
        self._rodada[1]()
        if falhou and not self._rodada[0]["cancelado"]:  # jogo que não abriu não leva aviso
            self._avisar(_("Não foi possível aplicar o idioma e o nome do jogador em {}."))

    def _conferir_inis(self, ao_confirmar: Optional[Callable[[], Any]]) -> None:
        """Aplica o idioma e o nome numa thread (toca o disco) e relança na principal; nunca impede o jogo de abrir."""
        from kyron.emuladores import aplicacao, busca, varredura  # noqa: PLC0415

        self._conferindo, self._procurando = True, False
        Jogo.abrindo.add(self)
        self._launch_iniciou = True
        self._nova_rodada(ao_confirmar)

        def conferir() -> None:
            resultado = None
            try:
                resultado = aplicacao.aplicar_no_jogo(self)
                if resultado == aplicacao.FALTANDO and busca.raiz_do_jogo(self.executable, []) is not None:
                    na_thread_principal(self._mostrar_preparo)
                    # Adota o AppID como a varredura; só grava o jogo se ele ainda está na biblioteca.
                    resultado = varredura.procurar_jogo(self, buscar_idiomas=False)  # o play não espera a Steam
            except Exception:  # noqa: BLE001
                logging.exception("Falha ao conferir os .ini de %s", self.name)
            na_thread_principal(self._fim_da_conferencia, resultado == aplicacao.FALHOU)

        threading.Thread(target=conferir, name="conferencia-dos-inis", daemon=True).start()

    def launch(
        self, ao_confirmar: Optional[Callable[[], Any]] = None, inis_conferidos: bool = False, em_tela_cheia: bool = False
    ) -> bool:
        """``ao_confirmar``: como relançar depois da confirmação do comando ou da conferência dos .ini; sem ele, este mesmo ``launch``.

        ``inis_conferidos``: relançamento de uma conferência que passou por uma animação (Big Picture) e já não vê a marca.

        ``em_tela_cheia``: lançado do Big Picture; sem monitor para onde ir, a janela não sai da frente.
        """
        if not self.pode_abrir:
            return False
        # Dentro da função: o `backup_de_saves` importa o `Jogo`.
        from kyron.emuladores import aplicacao, busca  # noqa: PLC0415
        from kyron.saves import backup_de_saves  # noqa: PLC0415

        # No clique, antes de qualquer espera (conferência dos .ini, confirmação): o jogo pode abrir só depois de a tela trocar.
        if shared.sessao is not None:
            shared.sessao.cancelar_entrada_do_big_picture()
        Jogo.ultimo_pedido = self.game_id
        conferidos, self._inis_conferidos = inis_conferidos or self._inis_conferidos, False
        self._launch_iniciou = False  # um launch ignorado não deixa quem o chamou esperando a conferência de outro
        # Antes do comando a conferir: o jogo não abre no meio da restauração dos saves dele.
        if backup_de_saves.restaurando(self):
            self._avisar(_("Aguarde o fim da restauração dos saves de {}."))
            return False
        if self.comando_a_conferir:
            self._conferir_comando(ao_confirmar or self.launch)
            return False
        if not conferidos:
            if self._conferindo:
                # Clique repetido: ignorado enquanto ninguém decidiu; depois de decidido, a mesma busca pede de novo.
                if self._rodada[0]["decidido"]:
                    self._nova_rodada(ao_confirmar)
                    self._mostrar_preparo()
                return False
            # Jogo de loja não tem .ini de emulador: abre direto, sem thread.
            if not busca.eh_de_loja(self.executable) and aplicacao.valores_para(self) != (None, None):
                self._conferir_inis(ao_confirmar)
                return False

        # Decidido antes de lançar: o que é acompanhável sai do próprio comando (processo, pacote ou pasta); sobra o jogo lançado por URI de loja.
        # "playtime-tracking" desliga tudo.
        tracking = shared.schema.get_boolean("playtime-tracking")
        followable = any(sinais_do_jogo(self))
        sessao = shared.sessao
        # Encerra (com registro) a sessão em andamento antes de tudo: dois rastreadores nunca contam ao mesmo tempo, e o fim dela devolve a
        # janela ao lugar de onde a sessão nova vai tirá-la.
        if SessionWindow.active is not None:
            SessionWindow.active.close()
        if ProcessSession.active is not None:
            ProcessSession.active.stop(record=True)

        # Sair da frente antes de o jogo existir: a janela muda de monitor com o jogo ainda por lançar. Só com sessão, que devolve a janela ao lugar de origem.
        moved = tracking and sessao is not None and sessao.move_to_session_monitor()

        # O rastreador desta abertura, para a falha que só se descobre depois (numa thread) não encerrar a sessão de outro jogo.
        rastreadores: list[Any] = []

        anterior, agora = self.last_played, int(time())

        def nao_abriu() -> None:
            if not all(rastreador.nao_abriu() for rastreador in rastreadores):
                return
            # O jogo não foi jogado agora. Sem rastreador (contagem desligada), só se a falha veio logo: depois, ele pode ter aberto.
            if self.last_played == agora and time() - agora < ESPERA:
                self.last_played = anterior
                self.save()
                self.update()

        try:
            run_executable(self.executable, self.run_as_admin, lambda: na_thread_principal(nao_abriu))
        except (OSError, ValueError):
            logging.exception("Não foi possível iniciar %s", self.name)
            if moved:
                sessao.devolver_janela()
            self._avisar(_("Não foi possível iniciar {}."))
            return False
        self.last_played = agora
        self.save()
        self.update()
        if sessao is not None:
            sessao.vibrar_abertura()

        if sessao is not None and tracking and followable:
            rastreadores.append(processo := ProcessSession(self))
            processo.start()
            if not moved and not em_tela_cheia:
                self.sair_da_frente.emit()
        elif sessao is not None and tracking:
            rastreadores.append(manual := SessionWindow(self))
            manual.present()
            if not moved and not em_tela_cheia:
                self.sair_da_frente.emit()
        elif not em_tela_cheia and shared.schema.get_boolean("minimize-after-launch"):
            self.sair_da_frente.emit()

        self._avisar(_("{} iniciado"))
        return True

    def remove_game(self) -> None:
        """O "Remover" da biblioteca e o de Jogos Zerados: o jogo fica guardado em "Jogos removidos"."""
        self.marcar_removido()
        self.save()
        # Quem mostra os detalhes deste jogo sai da página ao receber este sinal.
        self.update()

        from kyron.playstation import versoes  # noqa: PLC0415  (importa este módulo)

        if self.zerado and not versoes.encoberto(self):
            # Instalado e marcado como Zerado: remover manda para a página dos zerados, e o aviso diz para onde.
            self._avisar(_("{} movido para Jogos Zerados"), "remove")
        elif self.zerado_removido:
            # Sem "Desfazer": o da ponte põe o jogo na biblioteca, e o lugar deste é Jogos Zerados.
            self._avisar(_("{} removido"))
        else:
            self._avisar(_("{} removido"), "remove")

    def set_loading(self, state: int) -> None:
        antes = self.loading > 0
        self.loading += state
        if (self.loading > 0) != antes:
            self.update()

    # A capa recém-aplicada, até chegar ao disco; se não couber (arquivo preso), vale até fechar o app (`edicao.aplicar`).
    capa_da_sessao: Optional[Path] = None

    def get_cover_path(self) -> Optional[Path]:
        if self.capa_da_sessao is not None and self.capa_da_sessao.is_file():
            return self.capa_da_sessao
        nomes = getattr(_indice, "nomes", None)
        for suffix in SUFIXOS_DE_CAPA:
            cover_path = shared.covers_dir / f"{self.game_id}{suffix}"
            if cover_path.name.casefold() in nomes if nomes is not None else cover_path.is_file():
                return cover_path

        # Por último, fora de `covers_dir`: a escolhida à mão ou a do SteamGridDB, que moram lá, sempre a substituem.
        if self.do_playstation and self.capa_da_psn.is_file():
            return self.capa_da_psn
        return None

    @property
    def capa_da_psn(self) -> Path:
        """Onde fica a capa provisória de um jogo do PlayStation; uma sincronização a refaz."""
        return shared.app_dir / "cache" / "playstation" / f"{self.game_id}.tiff"
