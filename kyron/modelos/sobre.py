# sobre.py
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""O diálogo Sobre: as páginas e os textos. As funções puras leem os logs e a metainfo; `Sobre` é o estado do
`DialogoSobre.qml` e as ações dele. Só a leitura dos logs sai da thread principal."""

import logging
import lzma
import threading
import xml.etree.ElementTree as ET
from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import Property, QObject, QUrl, Signal, Slot
from PySide6.QtGui import QGuiApplication

from kyron import idioma, shared
from kyron.modelos.avisos import FilaDeAvisos
from kyron.utils.gravar_atomico import gravar_atomico
from kyron.utils.open_uri import abrir_url
from kyron.utils.thread_principal import na_thread_principal

METAINFO = Path(__file__).resolve().parent.parent.parent / "data" / f"{shared.APP_ID}.metainfo.xml.in"
ICONE = Path(__file__).resolve().parent.parent.parent / "data" / "icons" / "hicolor" / "scalable" / "apps" / f"{shared.APP_ID}.svg"

TITULOS = {
    "principal": _("Sobre"),
    "novidades": _("Novidades"),
    "legal": _("Aviso legal"),
    "problemas": _("Solução de problemas"),
    "depuracao": _("Informações de depuração"),
}
DESENVOLVEDOR = "joaomgabaldi"
# A GPLv3 (seção 5d) pede o aviso de copyright na interface, por isso os autores do projeto original ficam aqui.
COPYRIGHT = "© 2022-2024 kramo\n© 2023 Geoffrey Coulaud\n© 2026 joaomgabaldi"
URL_DA_LICENCA = "https://www.gnu.org/licenses/gpl-3.0.html"
ABOUT_LICENSE = _(
    "Este aplicativo é fornecido sem nenhuma garantia. Veja a "
    '<a href="{}">Licença Pública '
    "Geral GNU, versão 3 ou posterior</a> para mais detalhes."
).format(URL_DA_LICENCA)
TEXTO_DE_SUPORTE = _("As informações de depuração abaixo ajudam a diagnosticar problemas. Inclua-as ao solicitar suporte.")
NOME_DO_LOG = "cartridges.log"


def informacoes_de_depuracao(arquivos: list[Path]) -> str:
    """Os logs um depois do outro, com uma linha entre eles. Um log ilegível não pode custar o diálogo: os `.xz`
    de sessões anteriores podem estar truncados por uma queda, e a rotação preserva de propósito um byte rasgado."""
    texto = ""
    for indice, caminho in enumerate(arquivos):
        if indice > 0:
            texto += "─" * 37 + "\n"
        try:
            with (
                lzma.open(caminho, "rt", encoding="utf-8", errors="replace")
                if caminho.name.endswith(".xz")
                else open(caminho, "r", encoding="utf-8", errors="replace")  # noqa: PTH123
            ) as log:
                texto += log.read()
        except (OSError, EOFError, lzma.LZMAError):
            texto += f"[{caminho.name}: ilegível]\n"
    return texto


def _texto(elemento: ET.Element) -> str:
    return " ".join("".join(elemento.itertext()).split())


def _raiz(metainfo: Path) -> ET.Element | None:
    try:
        return ET.parse(metainfo).getroot()  # noqa: S314 (o arquivo é do próprio app)
    except (OSError, ET.ParseError):
        logging.warning("Sobre: a metainfo %s não pôde ser lida", metainfo)
        return None


_LANG = "{http://www.w3.org/XML/1998/namespace}lang"


def novidades_da_versao(metainfo: Path, versao: str, idioma_ativo: str | None = None) -> list[dict]:
    """Os parágrafos (`p`) e os itens (`li`) da `<release version=versao>`, no idioma do app; vazio se ela não
    existe. Em português, ou sem a `description` no idioma, vale a sem `xml:lang`."""
    raiz = _raiz(metainfo)
    if raiz is None:
        return []
    idioma_ativo = idioma_ativo or idioma.atual()
    for release in raiz.findall("releases/release"):
        if release.get("version") != versao:
            continue
        itens: list[dict] = []
        descricoes = {d.get(_LANG): d for d in release.findall("description")}
        descricao = descricoes.get(idioma_ativo, descricoes.get(None))
        for filho in () if descricao is None else descricao:
            if filho.tag == "p":
                itens.append({"tipo": "p", "texto": _texto(filho)})
            elif filho.tag in ("ul", "ol"):
                itens.extend({"tipo": "li", "texto": _texto(li)} for li in filho.findall("li"))
        return itens
    return []


def _area_de_transferencia() -> object:
    """O ponto que os testes trocam: nenhum teste escreve na área de transferência de verdade."""
    return QGuiApplication.clipboard()


class Sobre(QObject):
    alterado = Signal()

    def __init__(self, avisos: FilaDeAvisos | None, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._avisos = avisos
        self._aberto = False
        self._pagina = "principal"
        self._versao = shared.VERSION
        self._novidades: list[dict] = []
        self._depuracao = ""
        # Cada leitura dos logs tem um número: a que chega depois de sair da página é descartada.
        self._leitura = 0

    @Property(bool, notify=alterado)
    def aberto(self) -> bool:
        return self._aberto

    @Property(str, notify=alterado)
    def pagina(self) -> str:
        return self._pagina

    @Property(str, notify=alterado)
    def versao(self) -> str:
        return self._versao

    @Property("QVariantList", notify=alterado)
    def novidades(self) -> list:
        return self._novidades

    @Property(bool, notify=alterado)
    def temNovidades(self) -> bool:  # noqa: N802
        return bool(self._novidades)

    @Property(str, notify=alterado)
    def depuracao(self) -> str:
        return self._depuracao

    @Property("QVariantMap", constant=True)
    def titulos(self) -> dict:
        return TITULOS

    @Property(str, constant=True)
    def desenvolvedor(self) -> str:
        return DESENVOLVEDOR

    @Property(str, constant=True)
    def copyright(self) -> str:
        return COPYRIGHT

    @Property(str, constant=True)
    def licenca(self) -> str:
        return ABOUT_LICENSE

    @Property(str, constant=True)
    def urlDaLicenca(self) -> str:  # noqa: N802
        return URL_DA_LICENCA

    @Property(str, constant=True)
    def textoDeSuporte(self) -> str:  # noqa: N802
        return TEXTO_DE_SUPORTE

    @Property(str, constant=True)
    def nomeDoLog(self) -> str:  # noqa: N802
        return NOME_DO_LOG

    @Property(QUrl, constant=True)
    def icone(self) -> QUrl:
        return QUrl.fromLocalFile(str(ICONE))

    @Slot()
    def abrir(self) -> None:
        """Sempre pela página principal; a versão e as novidades dela são relidas a cada abertura."""
        self._versao = shared.VERSION
        self._novidades = novidades_da_versao(METAINFO, self._versao)
        self._pagina = "principal"
        self._soltar_logs()
        self._aberto = True
        self.alterado.emit()

    @Slot()
    def fechar(self) -> None:
        if self._aberto:
            self._aberto = False
            self._soltar_logs()
            self.alterado.emit()

    @Slot(str)
    def irPara(self, pagina: str) -> None:  # noqa: N802
        if pagina not in TITULOS:
            return
        self._soltar_logs()
        # Os logs são lidos ao abrir a página, não a cada abertura do diálogo, e fora da tela (podem ter dezenas de megabytes).
        if pagina == "depuracao":
            threading.Thread(
                target=self._ler_logs, args=(self._leitura, list(shared.log_files)), daemon=True
            ).start()
        self._pagina = pagina
        self.alterado.emit()

    def _soltar_logs(self) -> None:
        self._leitura += 1
        self._depuracao = ""

    def _ler_logs(self, leitura: int, arquivos: list[Path]) -> None:
        na_thread_principal(self._entregar_logs, leitura, informacoes_de_depuracao(arquivos))

    def _entregar_logs(self, leitura: int, texto: str) -> None:
        if leitura == self._leitura:
            self._depuracao = texto
            self.alterado.emit()

    def _com_os_logs(self, entregar: Callable[[str], None]) -> None:
        """Numa thread, entrega o texto da tela; clicado antes de a leitura terminar, lê os logs em vez de entregar um texto vazio."""
        texto, arquivos = self._depuracao, list(shared.log_files)
        threading.Thread(target=lambda: entregar(texto or informacoes_de_depuracao(arquivos)), daemon=True).start()

    @Slot()
    def voltar(self) -> None:
        """Uma página para trás: o log volta à "Solução de problemas"; as demais, à principal."""
        self.irPara("problemas" if self._pagina == "depuracao" else "principal")

    @Slot()
    def copiar(self) -> None:
        self._com_os_logs(lambda texto: na_thread_principal(self._copiar_texto, texto))

    def _copiar_texto(self, texto: str) -> None:
        _area_de_transferencia().setText(texto)
        self._avisar_copia()

    @Slot()
    def copiarVersao(self) -> None:  # noqa: N802
        """O botão da versão: copia o número e avisa."""
        self._copiar_texto(self._versao)

    def _avisar_copia(self) -> None:
        if self._avisos is not None:
            self._avisos.adicionar(_("Copiado para a área de transferência"))

    @Slot(QUrl)
    def salvar(self, url: QUrl) -> None:
        """Grava o texto de depuração no arquivo escolhido; sem escolha (diálogo cancelado), nada."""
        if url.isEmpty():
            return
        destino = Path(url.toLocalFile())

        def gravar(texto: str) -> None:
            try:
                gravar_atomico(destino, texto)
            except OSError:
                logging.exception("Sobre: não foi possível salvar %s", destino)
                na_thread_principal(self._avisar_que_nao_salvou)

        self._com_os_logs(gravar)

    def _avisar_que_nao_salvou(self) -> None:
        if self._avisos is not None:
            self._avisos.adicionar(_("Não foi possível salvar o arquivo"))

    @Slot(str)
    def abrirLicenca(self, url: str) -> None:  # noqa: N802
        """O texto da licença é StyledText: só o endereço da GPL que ele mesmo traz é aberto."""
        if url == URL_DA_LICENCA:
            abrir_url(url)
