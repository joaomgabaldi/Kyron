# app_updater.py
#
# Copyright 2026 joaomgabaldi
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

"""Avisa quando saiu uma versão nova do Kyron e instala, se a pessoa quiser.

A cada abertura do app instalado, uma thread pergunta ao GitHub a última release; se a tag for mais nova que ``shared.VERSION``, a principal mostra as notas com "Agora não"/"Atualizar". No "Atualizar", o instalador é baixado para uma pasta de nome aleatório em ``%TEMP%\\Cartridges-update``, conferido pelo SHA256 do GitHub (de novo logo antes de abrir) e aberto em modo silencioso; o app fecha e o instalador o reabre. Com um jogo ou os saves em andamento, nada disso acontece até terminarem. Nas boas-vindas da primeira abertura não há pergunta: ``atualizar_sozinho`` baixa e instala antes da configuração. Não confundir com ``updates_checker`` (atualizações dos jogos).
"""

import hashlib
import html
import logging
import os
import re
import shutil
import sys
import tempfile
import threading
import time
import weakref
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO, Callable, Optional

import requests
from PySide6.QtCore import Property, QCoreApplication, QObject, QTimer, Signal, Slot

from kyron import idioma, shared
from kyron.saves import backup_de_saves
from kyron.utils.download import INTERVALO_DO_PROGRESSO, get_capped
from kyron.utils.format_playtime import format_size
from kyron.utils.gravar_atomico import apagar_insistindo, trocar_insistindo
from kyron.utils.thread_principal import na_thread_principal

RELEASES_URL = "https://api.github.com/repos/joaomgabaldi/kyron/releases/latest"

# Só a janela de progresso, sem perguntas nem reiniciar o Windows. O [Run] do Cartridges.iss.in não tem skipifsilent e reabre o app no fim. Falhas depois de o app fechar só aparecem no log do Inno, em %TEMP%\Setup Log AAAA-MM-DD #NNN.txt.
# /FORCECLOSEAPPLICATIONS: em modo silencioso, um processo que não fecha com educação faz o instalador desistir e desfazer tudo. Risco: encerra também o app se o fechamento não acabou (`session_fita.fechar()` leva até 8 s; a chave órfã das fitas é desfeita na reabertura).
INSTALLER_ARGUMENTS = "/SILENT /SUPPRESSMSGBOXES /NORESTART /LOG /FORCECLOSEAPPLICATIONS"

# Teto do download quando a release não informa o tamanho do anexo: só impede um corpo sem fim de encher o disco.
MAX_INSTALLER_BYTES = 512 * 1024 * 1024

# A pasta instalada tem cerca de quatro vezes o tamanho do instalador; a quinta é folga para os temporários dele.
VEZES_O_INSTALADOR = 5

ASK_RETRY_SECONDS = 60

# De quanto em quanto o instalador já baixado confere se o jogo ou os saves terminaram.
INTERVALO_DA_ESPERA = 5

# Quanto as boas-vindas esperam pela resposta do GitHub antes de liberar os botões.
PRAZO_DA_BUSCA = 5

_NORMAL = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")
_DATA = re.compile(r"^\d{4}\.\d{2}\.\d{2}$")
_BOLD_RE = re.compile(r"\*\*(.+?)\*\*")
_CODE_RE = re.compile(r"`([^`]+)`")


@dataclass(frozen=True)
class Release:
    """O que interessa de ``releases/latest``."""

    version: str
    notes: str
    url: str
    size: int
    # Hex minúsculo; "" sem digest do anexo.
    sha256: str


def parse_release(data: dict) -> Optional[Release]:
    """Lê a resposta da API; None quando a release não tem instalador."""
    installer = next(
        (
            asset
            for asset in data.get("assets") or []
            if str(asset.get("name", "")).lower().endswith(".exe")
        ),
        None,
    )
    if installer is None or not installer.get("browser_download_url"):
        return None

    digest = str(installer.get("digest") or "")
    return Release(
        version=str(data.get("tag_name") or "").removeprefix("v"),
        notes=str(data.get("body") or ""),
        url=str(installer["browser_download_url"]),
        size=int(installer.get("size") or 0),
        sha256=digest.removeprefix("sha256:").lower()
        if digest.startswith("sha256:")
        else "",
    )


def is_newer(version: str, current: str) -> bool:
    """``X.Y.Z`` compara por número; ``AAAA.MM.DD`` (as versões antigas) é sempre
    mais velha que ``X.Y.Z``; outro formato nunca é mais novo."""
    # A data também casa com _NORMAL, por isso é testada antes.
    if _DATA.fullmatch(version) or _DATA.fullmatch(current):
        return bool(_DATA.fullmatch(version) and _DATA.fullmatch(current) and version > current)
    if (nova := _NORMAL.fullmatch(version)) and (atual := _NORMAL.fullmatch(current)):
        return tuple(map(int, nova.groups())) > tuple(map(int, atual.groups()))
    return False


def notes_to_markup(notes: str) -> str:
    """Converte o Markdown das notas da release para o ``Text.RichText`` do Qt (só ``## título``, ``**negrito**``, crases e ``- ``). A seção ``## Instalação`` é cortada: manda baixar da página do GitHub, o que no app não faz sentido. Notas em duas línguas (inglês, ``---``, português) mostram só a do app."""
    # shortcut: negrito e crase cruzados ("`a **b` c**") geram tags mal aninhadas que o Qt engole; trocar por um parser se as notas deixarem de ser escritas à mão.
    lines: list[str] = []
    skipping = False
    notes = notes.replace("\r\n", "\n")
    if "\n---\n" in notes:
        ingles, portugues = notes.split("\n---\n", 1)
        notes = ingles if idioma.atual() == "en" else portugues
    for raw in notes.split("\n"):
        if raw.startswith("## "):
            title = raw[3:].strip()
            skipping = title in ("Instalação", "Installation")
            if not skipping:
                lines.append(f"<b>{html.escape(title, quote=False)}</b>")
            continue
        if skipping:
            continue

        # Escapa antes de trocar: `**` e crase não mudam no escape, e `<` ou `&` do texto não viram tag.
        line = html.escape(raw, quote=False)
        line = _BOLD_RE.sub(r"<b>\1</b>", line)
        line = _CODE_RE.sub(r"<tt>\1</tt>", line)
        if line.startswith("- "):
            line = "• " + line[2:]
        lines.append(line)
    return "\n".join(lines).strip().replace("\n", "<br>")


def installed_root() -> Optional[Path]:
    """Pasta da instalação, ou None quando o app roda do código-fonte.

    O app instalado roda de ``{app}\\bin\\Kyron.exe`` e o Inno Setup deixa o ``unins000.exe`` em ``{app}``;
    do código-fonte não há desinstalador, e o app nunca tenta se atualizar. A cópia de desenvolvimento também
    nunca se atualiza: a versão final não pode ser instalada por cima dela.
    """
    if shared.canal() != "final":
        return None
    root = Path(sys.executable).resolve().parent.parent
    return root if (root / "unins000.exe").is_file() else None


def download_dir() -> Path:
    return Path(tempfile.gettempdir()) / "Cartridges-update"


class SemEspaco(Exception):
    """O disco não comporta o instalador ou a pasta nova: a instalação apagaria a versão atual e pararia no meio."""

    def __init__(self, necessario: int, disco: str) -> None:
        super().__init__(f"a atualização precisa de {necessario} bytes livres em {disco}")
        self.necessario = necessario
        self.disco = disco


def _conferir_espaco(release: Release) -> None:
    """Levanta ``SemEspaco`` se o instalador não couber no disco temporário ou a pasta nova, no da instalação."""
    tamanho = release.size or MAX_INSTALLER_BYTES
    necessario = {download_dir().anchor.upper(): tamanho}
    if (raiz := installed_root()) is not None:
        disco = raiz.anchor.upper()
        necessario[disco] = necessario.get(disco, 0) + tamanho * VEZES_O_INSTALADOR
    for disco, quanto in necessario.items():
        if shutil.disk_usage(disco).free < quanto:
            raise SemEspaco(quanto, disco.rstrip("\\"))


def _travar_conferido(caminho: Path, sha256: str) -> BinaryIO:
    """O instalador aberto sem que outro programa possa gravá-lo, trocá-lo ou apagá-lo, com o SHA256 refeito a partir
    desse mesmo arquivo. Fica aberto até o app sair. Levanta ``OSError`` ou ``ValueError`` (não é mais o conferido)."""
    import _winapi  # noqa: PLC0415 (só ele e o ctypes dão o modo de compartilhamento; o `open` deixa gravar)
    import msvcrt  # noqa: PLC0415

    so_leitura = 1  # FILE_SHARE_READ
    handle = _winapi.CreateFile(str(caminho), _winapi.GENERIC_READ, so_leitura, 0, _winapi.OPEN_EXISTING, 0, 0)
    arquivo = open(msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY), "rb")  # noqa: SIM115, PTH123
    if not sha256 or hashlib.file_digest(arquivo, "sha256").hexdigest() != sha256:
        arquivo.close()
        raise ValueError("o instalador mudou depois de conferido")
    return arquivo


def _abrir_instalador(caminho: Path) -> None:
    """Abre o instalador sem esperar por ele (o ponto que os testes trocam). Levanta ``OSError``.

    ShellExecute: o Inno Setup pede o UAC depois de começar, com o app já fechado. As barras são trocadas porque um caminho pode vir com "/".
    """
    os.startfile(str(caminho).replace("/", "\\"), arguments=INSTALLER_ARGUMENTS)


def _buscar_release() -> Optional[Release]:
    """Pergunta ao GitHub qual é a última release. Levanta ``RequestException`` (rede/HTTP) ou ``ValueError`` (não é JSON)."""
    response = get_capped(
        RELEASES_URL,
        timeout=10,
        headers={"Accept": "application/vnd.github+json"},
    )
    response.raise_for_status()
    return parse_release(response.json())


class DownloadCancelled(Exception):
    """A pessoa apertou Cancelar, ou o app fechou, no meio do download."""


def download_installer(
    release: Release,
    target: Path,
    progress: Callable[[float], None],
    cancelled: threading.Event,
) -> None:
    """Baixa o instalador para ``target``, conferindo o SHA256.

    Grava em ``target.<thread>.part`` e só renomeia com o hash batendo: um ``target`` existente é sempre inteiro e conferido. Em qualquer falha (Cancelar incluído) o ``.part`` é apagado e a exceção sobe: ``DownloadCancelled``, ``ValueError`` (sem hash ou hash errado) ou ``RequestException``. ``progress`` (0 a 1; negativo sem tamanho conhecido) é chamado desta thread, no máximo a cada ``INTERVALO_DO_PROGRESSO``.
    """
    # Sem hash não há como saber se o .exe é o publicado, e ele roda como administrador: recusa antes de baixar.
    if not release.sha256:
        raise ValueError("a release não informa o SHA256 do instalador")

    target.parent.mkdir(parents=True, exist_ok=True)
    # Um `.part` por thread: dois downloads do mesmo instalador não se pisam.
    part = target.with_name(f"{target.name}.{threading.get_ident()}.part")
    hasher = hashlib.sha256()
    received = 0
    # Passar do tamanho do anexo publicado já é outro arquivo; não adianta baixar o resto para o hash recusar.
    limit = release.size or MAX_INSTALLER_BYTES
    try:
        with requests.get(
            release.url,
            timeout=10,
            stream=True,
        ) as response:
            response.raise_for_status()
            declarado = response.headers.get("Content-Length") or ""
            total = release.size or (int(declarado) if declarado.isdecimal() else 0)
            if not total:
                progress(-1.0)
            ultima: Optional[float] = None
            with part.open("wb") as file:
                for chunk in response.iter_content(chunk_size=1 << 16):
                    if cancelled.is_set():
                        raise DownloadCancelled
                    file.write(chunk)
                    hasher.update(chunk)
                    received += len(chunk)
                    if received > limit:
                        raise ValueError("o instalador passou do tamanho esperado")
                    agora = time.monotonic()
                    if total and (ultima is None or agora - ultima >= INTERVALO_DO_PROGRESSO):
                        ultima = agora
                        progress(min(received / total, 1.0))

        if hasher.hexdigest() != release.sha256:
            raise ValueError("o SHA256 do instalador baixado não confere")
        if total:
            progress(1.0)
        trocar_insistindo(part, target)
    except BaseException:
        # O `with` já fechou o arquivo; senão o Windows não deixaria apagar.
        apagar_insistindo(part)
        raise


class AppUpdater(QObject):
    """Checagem na abertura, pergunta, download e troca pelo instalador.

    O QML (``DialogoDaAtualizacao``) lê ``pergunta``, ``baixando``, ``esperando``, ``progresso`` e ``semTamanho`` e responde por ``responder``/``cancelar``;
    o botão das Preferências chama ``buscarAgora``. O que toca a tela roda na thread principal.
    """

    alterado = Signal()

    def __init__(self, parent: QObject | None = None, avisar: Optional[Callable[[str], None]] = None) -> None:
        super().__init__(parent)
        # Quem mostra a falha do download; sem ele, a fila de avisos do app.
        self._avisar = avisar
        # Ligado pelo Cancelar ou pelo fechamento: o download para no próximo pedaço e um resultado tardio é descartado.
        self._cancel = threading.Event()
        self._stopped = False
        # A pergunta (ou o download dela) está na tela: nenhuma outra abre.
        self._perguntando = False
        # Uma busca do botão no caminho.
        self._buscando = False
        self._release: Optional[Release] = None
        self._pergunta: dict = {}
        self._baixando = False
        self._progresso = 0.0
        # Baixado e conferido, à espera do fim do jogo ou dos saves.
        self._esperando = False
        # O instalador aberto por `_travar_conferido`, até o processo sair.
        self._travado: Optional[BinaryIO] = None

    @Property("QVariantMap", notify=alterado)
    def pergunta(self) -> dict:
        return self._pergunta

    @Property(bool, notify=alterado)
    def baixando(self) -> bool:
        return self._baixando

    @Property(float, notify=alterado)
    def progresso(self) -> float:
        return max(0.0, self._progresso)

    @Property(bool, notify=alterado)
    def semTamanho(self) -> bool:  # noqa: N802
        return self._progresso < 0

    @Property(bool, notify=alterado)
    def esperando(self) -> bool:
        return self._esperando

    @Property(bool, notify=alterado)
    def buscando(self) -> bool:
        return self._buscando

    @Property(str, constant=True)
    def versao(self) -> str:
        return shared.VERSION

    def start(self) -> None:
        if installed_root() is None:
            return
        threading.Thread(target=self._check_thread, daemon=True).start()

    def stop(self) -> None:
        self._stopped = True
        self._cancel.set()

    def buscar_agora(self, responder: Callable[[Optional[str]], None]) -> None:
        """Checagem pedida pelo botão das Preferências: toda resposta chega à pessoa (versão nova vira a pergunta e
        ``responder(None)``; o resto vira ``responder(texto)``). Sempre na thread principal, uma vez."""
        if installed_root() is None:
            responder(_("A busca de atualizações só funciona no aplicativo instalado."))
            return
        if self._buscando:
            responder(_("A busca de atualizações já está em andamento."))
            return
        self._definir_busca(True)

        def work() -> None:
            try:
                release = _buscar_release()
            except Exception as error:  # pylint: disable=broad-exception-caught
                logging.info("Busca de versão nova falhou: %s", error)
                na_thread_principal(
                    self._responder_busca,
                    responder,
                    _("Não foi possível buscar atualizações. Verifique a conexão com a internet."),
                )
                return
            if release is None or not is_newer(release.version, shared.VERSION):
                na_thread_principal(
                    self._responder_busca,
                    responder,
                    _("O Kyron já está na versão mais recente."),
                )
                return
            na_thread_principal(self._perguntar_agora, release, responder)

        threading.Thread(target=work, daemon=True).start()

    def atualizar_sozinho(self) -> None:
        """As boas-vindas: busca por até ``PRAZO_DA_BUSCA`` segundos e, com versão nova, baixa e instala sem perguntar. Só a falha do download avisa."""
        if installed_root() is None:
            return
        self._definir_busca(True)
        # Ligado pelo prazo ou pela resposta, o que vier primeiro; o outro é descartado.
        encerrada = threading.Event()
        eu = weakref.ref(self)

        def encerrar(release: Optional[Release]) -> None:
            updater = eu()
            if updater is None or updater._stopped or encerrada.is_set():  # noqa: SLF001
                return
            encerrada.set()
            if release is None:
                updater._definir_busca(False)  # noqa: SLF001
                return
            # Sem emitir aqui: o `_download` emite já com `baixando`, e os botões não piscam entre um e outro.
            updater._buscando = False  # noqa: SLF001
            updater._download(release)  # noqa: SLF001

        def work() -> None:
            release = None
            try:
                release = _buscar_release()
            except Exception as error:  # pylint: disable=broad-exception-caught
                logging.info("Busca de versão nova nas boas-vindas falhou: %s", error)
            if release is not None and not is_newer(release.version, shared.VERSION):
                release = None
            na_thread_principal(encerrar, release)

        QTimer.singleShot(PRAZO_DA_BUSCA * 1000, lambda: encerrar(None))
        threading.Thread(target=work, daemon=True).start()

    @Slot()
    def buscarAgora(self) -> None:  # noqa: N802
        """O botão das Preferências: a resposta vira um aviso na fila do app."""

        def responder(texto: Optional[str]) -> None:
            if texto is not None and shared.aplicativo is not None:
                shared.aplicativo.avisos.adicionar(texto)

        self.buscar_agora(responder)

    @Slot(bool)
    def responder(self, atualizar: bool) -> None:
        release = self._release
        if not self._pergunta or release is None:
            return
        self._pergunta = {}
        self._release = None
        if atualizar and not self._ocupado():
            self._download(release)
            return
        self._perguntando = False
        self.alterado.emit()
        if atualizar:
            # Um jogo abriu com a pergunta na tela (a conferência dos .ini termina sozinha): ela volta quando ele acabar.
            self._dizer(self._texto_ocupado(release))
            self._ask(release)

    @Slot()
    def cancelar(self) -> None:
        self._cancel.set()
        self._encerrar()

    def _encerrar(self) -> None:
        self._perguntando = False
        self._baixando = False
        self._esperando = False
        self.alterado.emit()

    def _dizer(self, mensagem: str) -> None:
        if self._avisar is not None:
            self._avisar(mensagem)
        elif shared.aplicativo is not None:
            shared.aplicativo.avisos.adicionar(mensagem)

    def _check_thread(self) -> None:
        # O instalador da atualização anterior sai aqui; em uso (app recém-reaberto), sai na próxima.
        shutil.rmtree(download_dir(), ignore_errors=True)

        try:
            release = _buscar_release()
        except (requests.RequestException, ValueError) as error:
            # Sem rede não é erro: a pergunta fica para a próxima abertura.
            logging.info("Checagem de versão nova falhou: %s", error)
            return
        except Exception:  # pylint: disable=broad-exception-caught
            logging.warning("Erro inesperado na checagem de versão nova", exc_info=True)
            return

        if release is None:
            logging.info("A última release não tem instalador .exe")
            return
        if not is_newer(release.version, shared.VERSION):
            return
        logging.info("Versão nova disponível: %s", release.version)
        na_thread_principal(self._ask, release)

    def _definir_busca(self, buscando: bool) -> None:
        self._buscando = buscando
        self.alterado.emit()

    def _ask(self, release: Release) -> None:
        if self._stopped or shared.aplicativo is None or self._perguntando:
            return

        if self._ocupado():
            eu = weakref.ref(self)
            QTimer.singleShot(
                ASK_RETRY_SECONDS * 1000, lambda: (u := eu()) and u._ask(release)  # noqa: SLF001
            )
            return

        self._release = release
        self._pergunta = {"versao": release.version, "notas": notes_to_markup(release.notes)}
        self._perguntando = True
        self.alterado.emit()

    @staticmethod
    def _ocupado() -> bool:
        """Com um jogo aberto ou abrindo, o "Atualizar" fecharia o app no meio da sessão, e o app reaberto não volta a rastrear o jogo.
        Vale também para o backup ou a restauração dos saves."""
        # evita import circular
        from kyron.jogo import Jogo
        from kyron.process_session import ProcessSession
        from kyron.session_window import SessionWindow

        return (
            SessionWindow.active is not None
            or ProcessSession.active is not None
            or bool(Jogo.abrindo)
            or backup_de_saves.em_andamento()
        )

    def _responder_busca(
        self, responder: Callable[[Optional[str]], None], texto: Optional[str]
    ) -> None:
        self._definir_busca(False)
        responder(texto)

    def _perguntar_agora(
        self, release: Release, responder: Callable[[Optional[str]], None]
    ) -> None:
        self._definir_busca(False)
        # Pedida pelo botão, a pergunta não espera em silêncio: a pessoa precisa de uma resposta agora.
        if self._ocupado():
            responder(self._texto_ocupado(release))
            return
        self._ask(release)
        responder(None)

    @staticmethod
    def _texto_ocupado(release: Release) -> str:
        return _(
            "Versão {} disponível. Conclua o jogo, o backup ou a restauração "
            "dos saves em andamento para atualizar."
        ).format(release.version)

    def _download(self, release: Release) -> None:
        # Evento novo por download: um Cancelar anterior não o para, e o resultado de um download antigo é descartado.
        self._cancel = cancel = threading.Event()
        self._baixando = True
        self._esperando = False
        self._progresso = 0.0
        self.alterado.emit()

        def progress(fraction: float) -> None:
            na_thread_principal(self._atualizar_progresso, fraction, cancel)

        def work() -> None:
            pasta: Optional[Path] = None
            try:
                _conferir_espaco(release)
                download_dir().mkdir(parents=True, exist_ok=True)
                # Nome aleatório e criação exclusiva: o caminho do .exe não é previsível.
                pasta = Path(tempfile.mkdtemp(dir=download_dir()))
                target = pasta / f"Kyron-{release.version}.exe"
                download_installer(release, target, progress, cancel)
            except Exception as error:  # pylint: disable=broad-exception-caught
                if pasta is not None:
                    shutil.rmtree(pasta, ignore_errors=True)
                if isinstance(error, DownloadCancelled):
                    return
                logging.warning("Download da atualização falhou: %s", error)
                mensagem = (
                    _("Não há espaço livre suficiente para a atualização. São necessários {} livres em {}.").format(
                        format_size(error.necessario), error.disco
                    )
                    if isinstance(error, SemEspaco)
                    else _("Não foi possível baixar a atualização")
                )
                na_thread_principal(self._falhar, mensagem, cancel)
                return
            na_thread_principal(self._finish, target, cancel, release.sha256)

        threading.Thread(target=work, daemon=True).start()

    def _atualizar_progresso(self, fraction: float, cancel: threading.Event) -> None:
        if cancel is self._cancel and not cancel.is_set() and self._baixando and not self._stopped:
            self._progresso = fraction
            self.alterado.emit()

    def _vencido(self, cancel: threading.Event) -> bool:
        """Cancelar de última hora, app fechando ou download mais novo: o resultado chegou tarde."""
        return self._stopped or cancel is not self._cancel or cancel.is_set()

    def _falhar(self, mensagem: str, cancel: threading.Event) -> None:
        if not self._vencido(cancel):
            self._encerrar()
            self._dizer(mensagem)

    def _finish(self, target: Path, cancel: threading.Event, sha256: str) -> None:
        if self._vencido(cancel):
            return

        if self._ocupado():
            # Um jogo abriu (ou os saves começaram) durante o download: o instalador fica guardado, com o Cancelar à mão.
            if not self._esperando:
                self._esperando = True
                self.alterado.emit()
            eu = weakref.ref(self)
            QTimer.singleShot(
                INTERVALO_DA_ESPERA * 1000,
                lambda: (u := eu()) and u._finish(target, cancel, sha256),  # noqa: SLF001
            )
            return

        try:
            self._travado = _travar_conferido(target, sha256)
            _abrir_instalador(target)
        except (OSError, ValueError) as error:
            if self._travado is not None:
                self._travado.close()
                self._travado = None
            logging.warning("Não foi possível abrir o instalador: %s", error)
            self._falhar(_("Não foi possível abrir o instalador"), cancel)
            return
        # O instalador precisa do app fechado para trocar os arquivos (o [Run] do .iss o reabre); um segundo resultado não sai de novo.
        self._stopped = True
        QCoreApplication.quit()
