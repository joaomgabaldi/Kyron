# session_wallpaper.py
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

"""Veste os outros monitores (todos menos o principal, onde o jogo roda) com a arte do jogo durante a sessão.

O principal é o único que começa na origem da área de trabalho, então ligar, desligar ou girar uma tela não pede configuração. A troca é por monitor: o ``SPI_SETDESKWALLPAPER`` pinta todos; só a ``IDesktopWallpaper`` (COM, por ctypes) fala de um.
O papel de parede de antes fica no GSettings, não em memória: o app morto no meio da sessão deixaria as telas vestidas, e o arranque seguinte desfaz (:func:`restaurar_orfaos`).
"""

import ctypes
import json
import logging
import math
import os
import re
import threading
import time
import winreg
from ctypes import POINTER, byref, c_uint, c_void_p, c_wchar_p, wintypes
from pathlib import Path
from typing import Any, NamedTuple, Optional, TYPE_CHECKING

from PIL import Image, ImageFilter, ImageOps

from kyron import shared
from kyron.utils import window_geometry
from kyron.utils.download import MAX_WALLPAPER_BYTES, download_bytes
from kyron.utils.gravar_atomico import apagar_insistindo, copiar_atomico, gravar_atomico
from kyron.utils.imagem import abrir_imagem, conferir
from kyron.utils.ler_json import ler_json
from kyron.utils.thread_principal import na_thread_principal
from kyron.utils.wallhaven import IMAGE_SUFFIXES, melhor_para

if TYPE_CHECKING:
    from kyron.jogo import Jogo

# O que a `enquadrar` usa no corte vertical: numa arte de jogo o que importa costuma estar na metade de cima (rosto, título).
CENTRO_VERTICAL = 0.4

# Onde a tela de escolha cai sem monitor-alvo ligado (ela precisa de uma proporção): deitado, o formato de quase toda arte e monitor.
PAISAGEM_PADRAO = (1920, 1080)

# Quanto vale a resposta "o site não tem papel de parede deste jogo".
VALIDADE_DA_FALTA = 7 * 24 * 60 * 60

# A busca confere se a pessoa não decidiu outra coisa e grava o que baixou num passo só em relação à decisão dela.
_trava = threading.Lock()

_COINIT_APARTMENTTHREADED = 0x2
_CLSID_DESKTOP_WALLPAPER = "{C2CF3110-460E-4FC1-B9D0-8A1C0C9CC4BD}"
_IID_IDESKTOP_WALLPAPER = "{B92B56A9-8B55-4E14-9A89-0199BBB6F93B}"
# INPROC | INPROC_HANDLER | LOCAL | REMOTE. Só INPROC_SERVER responde
# REGDB_E_CLASSNOTREG aqui, ainda que a classe esteja perfeitamente registrada.
_CLSCTX_ALL = 23
# DESKTOP_SLIDESHOW_STATE: uma apresentação de slides está configurada.
_DSS_SLIDESHOW = 0x2
# O Spotlight (Windows 11) não aparece no estado da IDesktopWallpaper (para ela é só uma imagem fixa): quem diz que está ligado é o registro, e qualquer das duas marcas basta.
_SPOTLIGHT = (
    (r"Software\Microsoft\Windows\CurrentVersion\DesktopSpotlight\Settings", "EnabledState", 1),
    (r"Software\Microsoft\Windows\CurrentVersion\Explorer\Wallpapers", "BackgroundType", 3),
)


def _spotlight_ligado() -> bool:
    for caminho, nome, ligado in _SPOTLIGHT:
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, caminho) as chave:
                if winreg.QueryValueEx(chave, nome)[0] == ligado:
                    return True
        except OSError:
            continue
    return False


class _GUID(ctypes.Structure):
    _fields_ = [
        ("d1", ctypes.c_ulong),
        ("d2", ctypes.c_ushort),
        ("d3", ctypes.c_ushort),
        ("d4", ctypes.c_ubyte * 8),
    ]


class Monitor(NamedTuple):
    """Um monitor ligado: o id que a COM entende, onde ele começa e o tamanho."""

    id: str
    x: int
    y: int
    largura: int
    altura: int

    @property
    def em_pe(self) -> bool:
        return self.altura > self.largura

    @property
    def principal(self) -> bool:
        # O canto do principal fica na origem da área de trabalho, só o dele: os outros começam onde o arranjo os pôs, até em negativo.
        return self.x == 0 and self.y == 0


class _AreaDeTrabalho:
    """A ``IDesktopWallpaper`` viva, com COM iniciado nesta thread. Use como gerenciador de contexto: o COM é por thread, e desfazê-lo fora da que o fez não desfaz nada."""

    def __init__(self) -> None:
        self._ole32 = ctypes.windll.ole32  # type: ignore
        self._hresult = -1
        self._ponteiro = c_void_p()

    def __enter__(self) -> "_AreaDeTrabalho":
        self._hresult = self._ole32.CoInitializeEx(None, _COINIT_APARTMENTTHREADED)
        clsid, iid = _GUID(), _GUID()
        self._ole32.CLSIDFromString(c_wchar_p(_CLSID_DESKTOP_WALLPAPER), byref(clsid))
        self._ole32.CLSIDFromString(c_wchar_p(_IID_IDESKTOP_WALLPAPER), byref(iid))
        if self._ole32.CoCreateInstance(
            byref(clsid), None, _CLSCTX_ALL, byref(iid), byref(self._ponteiro)
        ):
            self.__exit__(None, None, None)
            raise OSError("IDesktopWallpaper indisponível")

        tabela = ctypes.cast(self._ponteiro, POINTER(POINTER(c_void_p))).contents

        def metodo(indice: int, *argumentos: Any) -> Any:
            return ctypes.WINFUNCTYPE(ctypes.HRESULT, c_void_p, *argumentos)(
                tabela[indice]
            )

        # A ordem da vtable é a da interface, IUnknown nos três primeiros lugares. Errar um índice chama o método vizinho com estes argumentos, e não dá erro: lê memória errada.
        self._set = metodo(3, c_wchar_p, c_wchar_p)
        # As duas que devolvem texto recebem um ponteiro cru e não c_wchar_p: a string é da COM e volta a ela em `CoTaskMemFree`, e o c_wchar_p copia o texto e perde o endereço.
        self._get = metodo(4, c_wchar_p, POINTER(c_void_p))
        self._id_em = metodo(5, c_uint, POINTER(c_void_p))
        self._quantos = metodo(6, POINTER(c_uint))
        self._retangulo = metodo(7, c_wchar_p, POINTER(wintypes.RECT))
        self._estado = metodo(17, POINTER(wintypes.DWORD))
        return self

    def __exit__(self, *_args: Any) -> None:
        if self._ponteiro:
            ctypes.cast(
                ctypes.cast(self._ponteiro, POINTER(POINTER(c_void_p))).contents[2],
                ctypes.WINFUNCTYPE(ctypes.c_ulong, c_void_p),
            )(self._ponteiro)
            self._ponteiro = c_void_p()
        if self._hresult in (0, 1):  # S_OK / S_FALSE: o COM é nosso
            self._ole32.CoUninitialize()

    def _texto(self, ponteiro: c_void_p) -> str:
        if not ponteiro.value:
            return ""
        try:
            return ctypes.wstring_at(ponteiro.value)
        finally:
            self._ole32.CoTaskMemFree(ponteiro)

    def ligados(self) -> list[Monitor]:
        quantos = c_uint()
        if self._quantos(self._ponteiro, byref(quantos)):
            return []

        monitores = []
        for indice in range(quantos.value):
            bruto = c_void_p()
            try:
                self._id_em(self._ponteiro, indice, byref(bruto))
            except OSError:
                continue
            identificador = self._texto(bruto)
            retangulo = wintypes.RECT()
            try:
                self._retangulo(self._ponteiro, identificador, byref(retangulo))
            except OSError:
                # A lista inclui monitor que já esteve ligado e não está mais; esse não tem retângulo.
                continue
            largura = retangulo.right - retangulo.left
            altura = retangulo.bottom - retangulo.top
            if largura > 0 and altura > 0:
                monitores.append(
                    Monitor(identificador, retangulo.left, retangulo.top, largura, altura)
                )
        return monitores

    def papel(self, monitor: str) -> Optional[str]:
        """O papel de parede do monitor agora. Vazio se não mostra imagem (só a cor de fundo), ``None`` se a pergunta falhou: a primeira é um estado a devolver no fim, a segunda é não saber qual era, e o monitor não deve ser vestido."""
        atual = c_void_p()
        try:
            self._get(self._ponteiro, monitor, byref(atual))
        except OSError:
            return None
        return self._texto(atual)

    def em_apresentacao(self) -> bool:
        """True com uma apresentação de slides ou o Spotlight na área de trabalho: vestir por cima os troca por uma imagem fixa e devolver o caminho não os religa, então a sessão não mexe em nada."""
        if _spotlight_ligado():
            return True
        estado = wintypes.DWORD()
        try:
            self._estado(self._ponteiro, byref(estado))
        except OSError:
            return False
        return bool(estado.value & _DSS_SLIDESHOW)

    def vestir(self, monitor: str, caminho: str) -> bool:
        try:
            self._set(self._ponteiro, monitor, caminho)
        except OSError as erro:
            logging.warning("Não foi possível trocar o papel de parede: %s", erro)
            return False
        return True



def alvos(monitores: list[Monitor]) -> list[Monitor]:
    return [monitor for monitor in monitores if not monitor.principal]


class Formatos(NamedTuple):
    """O tamanho do maior monitor-alvo de cada orientação; None se não houver."""

    retrato: Optional[tuple[int, int]]
    paisagem: Optional[tuple[int, int]]

    @property
    def grade(self) -> tuple[int, int]:
        """O formato da tela de escolha: em pé só quando todos os alvos estão em pé; no arranjo misto é deitada (quase toda arte é, e o corte agressivo fica para o ajuste em pé)."""
        return self.paisagem or self.retrato or PAISAGEM_PADRAO

    @property
    def ratio(self) -> str:
        largura, altura = self.grade
        return "portrait" if altura > largura else "landscape"

    @property
    def minimo(self) -> tuple[int, int]:
        tamanhos = [tamanho for tamanho in (self.retrato, self.paisagem) if tamanho]
        if not tamanhos:
            return self.grade
        return (
            max(largura for largura, _altura in tamanhos),
            max(altura for _largura, altura in tamanhos),
        )


def formatos(monitores: list[Monitor]) -> Formatos:
    """Os formatos dos monitores-alvo entre ``monitores`` (a lista completa ou só os alvos: :func:`alvos` é filtro puro)."""

    def maior(orientacao: list[Monitor]) -> Optional[tuple[int, int]]:
        if not orientacao:
            return None
        monitor = max(orientacao, key=lambda item: item.largura * item.altura)
        return monitor.largura, monitor.altura

    alvo = alvos(monitores)
    return Formatos(
        maior([monitor for monitor in alvo if monitor.em_pe]),
        maior([monitor for monitor in alvo if not monitor.em_pe]),
    )


def formatos_ligados() -> Formatos:
    try:
        with _AreaDeTrabalho() as area:
            return formatos(area.ligados())
    except OSError:
        return Formatos(None, None)


# endregion
# region Enquadramento


def enquadrar(
    imagem: Image.Image, largura: int, altura: int, posicao: float = 0.5
) -> Image.Image:
    """Recorta ``imagem`` para ``largura`` x ``altura``, na faixa ``posicao``.

    A única regra de enquadramento: a miniatura de 432px da escolha e o original 4K do arquivo final passam por aqui, e como o ``ImageOps.fit`` trabalha em proporção,
    dão o MESMO quadro. ``posicao`` corre no eixo que sobra (0 = esquerda/topo, 1 = direita/pé), que :func:`eixo_do_corte` informa.
    """
    if eixo_do_corte(imagem.width, imagem.height, largura, altura):
        centro = (posicao, CENTRO_VERTICAL)
    else:
        centro = (0.5, posicao)
    return ImageOps.fit(imagem, (largura, altura), Image.LANCZOS, centering=centro)


def eixo_do_corte(
    origem_largura: int, origem_altura: int, largura: int, altura: int
) -> bool:
    if not origem_altura or not altura:
        return True
    # Empate devolve lateral: com as proporções iguais nada é cortado, e o eixo só decide o texto da dica (a arte larga, o caso comum).
    return (origem_largura / origem_altura) >= (largura / altura)


def corta(origem_largura: int, origem_altura: int, largura: int, altura: int) -> bool:
    """True quando enquadrar a origem no monitor remove alguma parte dela, com meio por cento de folga (a cópia reduzida arredonda um pixel: 1564x880 é a mesma arte 16:9 de 3840x2160)."""
    if not origem_altura or not altura:
        return False
    alvo = largura / altura
    return abs(origem_largura / origem_altura - alvo) > 0.005 * alvo


def da_capa(capa: Path, largura: int, altura: int) -> Image.Image:
    """A capa virando papel de parede: inteira, sobre ela mesma borrada. Só quando o wallhaven não tem nada: cortar 30% da largura de uma capa 2:3 apagaria metade do título, então o corte vai para o FUNDO, que já será borrado."""
    with abrir_imagem(capa) as arquivo:
        imagem = arquivo.convert("RGB")
        fundo = enquadrar(imagem, largura, altura).filter(ImageFilter.GaussianBlur(60))
        escala = min(largura / imagem.width, altura / imagem.height)
        frente = imagem.resize(
            (round(imagem.width * escala), round(imagem.height * escala)), Image.LANCZOS
        )
    fundo.paste(frente, ((largura - frente.width) // 2, (altura - frente.height) // 2))
    return fundo


# endregion
# region Escolha por jogo


class Posicoes(NamedTuple):
    """A faixa escolhida (0 a 1) para cada orientação de monitor: por orientação e não por monitor, pois dois em pé mostram o mesmo corte e o id muda quando o monitor troca de porta."""

    retrato: float = 0.5
    paisagem: float = 0.5

    def para(self, monitor: Monitor) -> float:
        return self.retrato if monitor.em_pe else self.paisagem


def _sidecar(game_id: str) -> Path:
    return shared.wallpapers_dir / f"{game_id}.json"


def _ler_escolha(game_id: str) -> Optional[dict[str, Any]]:
    """O arquivo da escolha. Levanta ``OSError`` se ele existe e não pôde ser lido agora: a decisão da pessoa não é conhecida."""
    try:
        dados = ler_json(_sidecar(game_id))
    except FileNotFoundError:
        return None
    except (ValueError, RecursionError) as erro:
        logging.warning("Escolha de papel de parede ilegível (%s): %s", _sidecar(game_id).name, erro)
        return None
    return dados if isinstance(dados, dict) else None


def _ler_sidecar(game_id: str) -> Optional[dict[str, Any]]:
    try:
        return _ler_escolha(game_id)
    except OSError as erro:
        logging.warning("Escolha de papel de parede não lida (%s): %s", _sidecar(game_id).name, erro)
        return None


def _faixa(valor: Any) -> float:
    """Uma posição de recorte lida do arquivo, entre 0 e 1; o que não é número vale o meio."""
    if isinstance(valor, bool) or not isinstance(valor, (int, float)) or not math.isfinite(valor):
        return 0.5
    return min(1.0, max(0.0, float(valor)))


def _posicoes(dados: Optional[dict[str, Any]]) -> Posicoes:
    if not dados:
        return Posicoes()
    return Posicoes(
        _faixa(dados.get("position_portrait")),
        _faixa(dados.get("position_landscape")),
    )


def _gravar_sidecar(
    game_id: str, name: str, arquivo: Optional[str], posicoes: Posicoes, travado: bool
) -> None:
    """Levanta ``OSError`` se não gravou."""
    dados = {
        "name": name,
        "file": arquivo,
        "position_portrait": posicoes.retrato,
        "position_landscape": posicoes.paisagem,
        "timestamp": int(time.time()),
        # Travado é escolha do usuário: a busca automática nunca mexe, nem quando o jogo é renomeado.
        "locked": travado,
    }
    # tmp + replace: um sidecar truncado se lê como "automático" e entregaria a escolha travada à busca.
    gravar_atomico(_sidecar(game_id), json.dumps(dados))


def _arquivo_do_sidecar(dados: Optional[dict[str, Any]]) -> Optional[Path]:
    nome = str((dados or {}).get("file") or "")
    # Só um nome solto: um caminho absoluto ou de rede vindo de um backup abriria arquivos fora da pasta.
    if not nome or Path(nome).name != nome:
        return None
    caminho = shared.wallpapers_dir / nome
    return caminho if caminho.is_file() else None


def escolha(game: "Jogo") -> str:
    """Como a parede deste jogo está decidida: ``auto``, ``manual`` ou ``none``. "Não trocar" é o sidecar travado SEM arquivo; travado com arquivo sumido é escolha perdida, e o jogo volta à busca automática."""
    dados = _ler_sidecar(game.game_id)
    if not dados or not dados.get("locked"):
        return "auto"
    if not dados.get("file"):
        return "none"
    return "manual" if _arquivo_do_sidecar(dados) else "auto"


def imagem_escolhida(game_id: str) -> Optional[Path]:
    return _arquivo_do_sidecar(_ler_sidecar(game_id))


def posicoes_escolhidas(game_id: str) -> Posicoes:
    """As posições de recorte gravadas para ``game_id``, ou o padrão (0.5, 0.5). Usado pela exportação do backup."""
    return _posicoes(_ler_sidecar(game_id))


def salvar_escolha(
    game_id: str, name: str, origem: Path, posicoes: Posicoes
) -> Optional[Path]:
    sufixo = origem.suffix.lower()
    if sufixo not in IMAGE_SUFFIXES:
        sufixo = ".jpg"

    destino = shared.wallpapers_dir / f"{game_id}{sufixo}"
    with _trava:
        try:
            copiar_atomico(origem, destino)
            _gravar_sidecar(game_id, name, destino.name, posicoes, travado=True)
        except OSError as erro:
            logging.warning("Não foi possível guardar a parede escolhida: %s", erro)
            return None
        _apagar_outras(game_id, destino.name)
    return destino


def nao_trocar(game_id: str, name: str) -> None:
    """Este jogo não mexe na parede. Travado, para a busca não o reencontrar. Levanta ``OSError`` se não gravou."""
    with _trava:
        _gravar_sidecar(game_id, name, None, Posicoes(), travado=True)
        _apagar_outras(game_id)


def redefinir(game_id: str) -> None:
    """Devolve o jogo à escolha automática."""
    with _trava:
        apagar_insistindo(_sidecar(game_id))
        _apagar_outras(game_id)


def _apagar_outras(game_id: str, manter: str = "") -> None:
    """As imagens que a escolha gravada já não nomeia: uma presa só ocupa espaço."""
    for sufixo in IMAGE_SUFFIXES:
        arquivo = shared.wallpapers_dir / f"{game_id}{sufixo}"
        if arquivo.name != manter:
            try:
                apagar_insistindo(arquivo)
            except OSError as erro:
                logging.warning("Papel de parede anterior não apagado (%s): %s", arquivo.name, erro)


def _guardada(game: "Jogo", dados: Optional[dict[str, Any]]) -> tuple[bool, Optional[tuple[Path, Posicoes]]]:
    """Se a parede deste jogo já está decidida em disco, e com que imagem; decidida sem imagem é "não trocar"."""
    arquivo = _arquivo_do_sidecar(dados)
    if dados and dados.get("locked"):
        if not dados.get("file"):
            return True, None
        # A escolha à mão que apontava para um arquivo que sumiu se perdeu: segue para a busca.
        return arquivo is not None, (arquivo, _posicoes(dados)) if arquivo else None
    # Uma busca automática que deu certo fica em disco: a sessão seguinte não toca a rede, e a parede aparece junto com o bloqueador.
    if arquivo and dados and dados.get("name") == game.name:
        return True, (arquivo, _posicoes(dados))
    return False, None


def _falta_recente(dados: Optional[dict[str, Any]], nome: str) -> bool:
    """O site já respondeu, há pouco, que não tem nada para este nome?"""
    if not dados or dados.get("locked") or dados.get("file") or dados.get("name") != nome:
        return False
    quando = dados.get("timestamp")
    return isinstance(quando, (int, float)) and 0 <= time.time() - quando < VALIDADE_DA_FALTA


def _buscar_e_guardar(game: "Jogo", largura: int, altura: int, formato: str) -> None:
    """Guarda a imagem que a busca achou, ou a falta, se a pessoa não decidiu nada enquanto isso. Levanta se não conseguiu."""
    conteudo, destino = b"", None
    if achado := melhor_para(game.name, largura, altura, formato):
        conteudo = download_bytes(str(achado["path"]), timeout=30, max_bytes=MAX_WALLPAPER_BYTES)
        # Antes de valer: uma página de erro ficaria como acerto para sempre.
        conferir(conteudo)
        sufixo = Path(str(achado["path"])).suffix.lower()
        destino = shared.wallpapers_dir / f"{game.game_id}{sufixo if sufixo in IMAGE_SUFFIXES else '.jpg'}"

    with _trava:
        if _guardada(game, _ler_escolha(game.game_id))[0]:
            return
        if destino is not None:
            gravar_atomico(destino, conteudo)
        nome = destino.name if destino is not None else ""
        _gravar_sidecar(game.game_id, game.name, nome or None, Posicoes(), travado=False)
        _apagar_outras(game.game_id, nome)


def _fonte(
    game: "Jogo", largura: int, altura: int, formato: str
) -> Optional[tuple[Path, Posicoes]]:
    """A imagem de partida deste jogo e a faixa dela, baixando se precisar. ``largura`` x ``altura`` é o mínimo dos cortes e ``formato`` é por onde a busca começa.

    ``None`` se o jogo está marcado para não trocar a parede ou se não sobrou nem busca nem capa. Levanta ``OSError`` se a
    escolha existe e não pôde ser lida: sem saber o que a pessoa decidiu, a parede não muda.
    """
    dados = _ler_escolha(game.game_id)
    decidida, fonte = _guardada(game, dados)
    if not decidida and not _falta_recente(dados, game.name):
        try:
            _buscar_e_guardar(game, largura, altura, formato)
        except Exception as erro:  # pylint: disable=broad-except
            # Não conseguir perguntar ou baixar não é "não há": a sessão seguinte tenta de novo.
            logging.info("Não foi possível baixar a parede do jogo: %s", erro)
        decidida, fonte = _guardada(game, _ler_escolha(game.game_id))
    if decidida:
        return fonte

    # Último degrau: a capa, que não é guardada como fonte (já está em `covers`, e uma cópia envelheceria quando a capa mudasse).
    capa = game.get_cover_path()
    return (capa, Posicoes()) if capa else None


# endregion
# region Aplicar e restaurar

_CHAVE_ORIGINAIS = "session-wallpaper-saved"

# Cada sessão ganha um número e só a corrente pode vestir as telas: a arte é preparada numa thread (segundos), e uma sessão curta acaba antes;
# sem o número, a preparação vestiria os monitores DEPOIS da devolução. Só a thread de UI mexe nele.
_sessao = 0


def _cache() -> Path:
    return shared.wallpapers_dir / "cache"


# O nome que `aplicar` dá à arte, e o da cópia interna do Windows (`TranscodedWallpaper`, `Transcoded_000`).
_NOME_DA_ARTE = re.compile(r".+-\d+x\d+-\d+\.jpg", re.IGNORECASE)
_COPIA_DO_WINDOWS = re.compile(r"transcoded(wallpaper|_\d+)(\.\w+)?", re.IGNORECASE)


def _e_nossa(papel: str) -> bool:
    """O papel de parede que o monitor mostra é a arte de uma sessão? O Windows pode devolver o caminho escrito de outra forma."""
    pasta, nome = os.path.split(papel.removeprefix("\\\\?\\"))
    if os.path.normcase(pasta) == os.path.normcase(str(_cache())):
        return True
    # O `realpath` (nome curto 8.3, atalho de pasta) vai ao disco ou à rede: só com um nome que pode ser nosso.
    return bool(_NOME_DA_ARTE.fullmatch(nome)) and os.path.normcase(os.path.realpath(pasta)) == os.path.normcase(
        os.path.realpath(_cache())
    )


def _e_copia_do_windows(papel: str) -> bool:
    """O caminho é o da cópia interna do Windows? Ele não diz que imagem é, e a próxima troca a sobrescreve."""
    return bool(_COPIA_DO_WINDOWS.fullmatch(os.path.basename(papel)))


def _limpar_cache() -> None:
    try:
        for arquivo in _cache().glob("*.jpg"):
            arquivo.unlink(missing_ok=True)
    except OSError:
        pass


def comecar(game: "Jogo") -> None:
    """Começa a vestir as telas para ``game`` (thread de UI). Sem monitor além do principal, não faz nada e a opção continua como está."""
    if not window_geometry.has_secondary_monitor():
        return
    threading.Thread(target=aplicar, args=(game, _sessao), daemon=True).start()


def aplicar(game: "Jogo", sessao: int) -> None:
    """Prepara a arte de ``game`` para cada monitor-alvo, fora da UI; quem a põe na parede é :func:`_vestir`, na thread de UI, onde a sessão é conferida.

    Nunca levanta: é enfeite, e a sessão não pode falhar porque um monitor foi desligado ou o site saiu do ar.
    """
    try:
        with _AreaDeTrabalho() as area:
            if area.em_apresentacao():
                logging.info("Apresentação de slides ligada; parede intocada")
                return
            monitores = alvos(area.ligados())
        if not monitores:
            return

        arranjo = formatos(monitores)
        if not (fonte := _fonte(game, *arranjo.minimo, formato=arranjo.ratio)):
            return
        origem, posicoes = fonte

        _cache().mkdir(parents=True, exist_ok=True)
        carimbo = int(time.time())
        # A capa entra pela composição com fundo borrado; o resto é arte larga o bastante para o corte.
        da_capa_ = origem == game.get_cover_path()  # a do PlayStation mora no cache, e a da sessão em %TEMP%
        quadros = []
        for monitor in monitores:
            if da_capa_:
                quadro = da_capa(origem, monitor.largura, monitor.altura)
            else:
                with abrir_imagem(origem) as arquivo:
                    quadro = enquadrar(
                        arquivo.convert("RGB"),
                        monitor.largura,
                        monitor.altura,
                        posicoes.para(monitor),
                    )
            # Nome novo a cada sessão: o Windows guarda o papel de parede por caminho, e reescrever o mesmo arquivo deixa a imagem antiga.
            destino = _cache() / (
                f"{game.game_id}-{monitor.largura}x{monitor.altura}-{carimbo}.jpg"
            )
            quadro.save(destino, quality=92)
            quadros.append((monitor.id, destino))
    except Exception as erro:  # pylint: disable=broad-except
        logging.warning("Não foi possível preparar a arte da sessão: %s", erro)
        return

    na_thread_principal(_vestir, sessao, quadros)


def _originais() -> dict[str, str]:
    try:
        originais = json.loads(shared.schema.get_string(_CHAVE_ORIGINAIS) or "{}")
    except ValueError:
        return {}
    return originais if isinstance(originais, dict) else {}


def _gravar_originais(originais: dict[str, str]) -> None:
    shared.schema.set_string(_CHAVE_ORIGINAIS, json.dumps(originais) if originais else "")


def _apagar_quadros(quadros: list[tuple[str, Path]]) -> None:
    for _monitor, arquivo in quadros:
        try:
            arquivo.unlink(missing_ok=True)
        except OSError:
            pass


def _vestir(sessao: int, quadros: list[tuple[str, Path]]) -> None:
    """Põe na parede o que :func:`aplicar` preparou, na thread de UI: é onde a sessão é conferida sem corrida com :func:`restaurar`."""
    if sessao != _sessao:
        _apagar_quadros(quadros)
        return

    originais = _originais()

    try:
        with _AreaDeTrabalho() as area:
            # O original de cada monitor é gravado ANTES de vestir: com a chave em disco, um app morto no meio da sessão deixa o caminho de volta.
            a_vestir = []
            for monitor, arquivo in quadros:
                atual = area.papel(monitor)
                if atual is None:
                    continue
                # A cópia interna não serve de original: voltar a ela seria voltar à arte. Fica o da chave, se há.
                if not _e_nossa(atual) and not _e_copia_do_windows(atual):
                    # O que a pessoa mostra agora é o original, mesmo que a chave guarde outro, de uma devolução que falhou.
                    originais.pop(monitor, None)
                    # Apagado do disco, o Windows ainda o mostra mas recusaria a volta: este monitor não é vestido.
                    if not atual or Path(atual).is_file():
                        originais[monitor] = atual
                # Sem o original não há como voltar: não se veste.
                if monitor in originais:
                    a_vestir.append((monitor, arquivo))
                else:
                    logging.info("Papel de parede sem caminho de volta; monitor intocado")
            _gravar_originais(originais)

            for monitor, arquivo in a_vestir:
                area.vestir(monitor, str(arquivo))
            # Monitores do mesmo tamanho dividem o arquivo.
            usados = {arquivo for _monitor, arquivo in a_vestir}
            _apagar_quadros([quadro for quadro in quadros if quadro[1] not in usados])
    except Exception as erro:  # pylint: disable=broad-except
        logging.warning("Não foi possível vestir os monitores: %s", erro)


def restaurar() -> None:
    """Devolve cada monitor ao papel de parede que tinha, menos o que a pessoa já trocou; seguro chamar à toa. Encerra a sessão corrente antes de tudo, mesmo sem nada a devolver: com a arte ainda em preparo a chave está vazia, e a preparação vestiria as telas depois."""
    global _sessao  # pylint: disable=global-statement
    _sessao += 1

    if not shared.schema.get_string(_CHAVE_ORIGINAIS):
        return
    originais = _originais()

    try:
        with _AreaDeTrabalho() as area:
            # Vazio também volta: era o monitor só com a cor de fundo, e a IDesktopWallpaper aceita "" como "sem imagem".
            recusados = {}
            for monitor, caminho in originais.items():
                atual = area.papel(monitor)
                # Só a nossa arte é trocada; a cópia interna do Windows conta como ela, senão a arte poderia ficar para sempre.
                # Sem resposta (monitor desligado), fica para a próxima.
                if atual is None or ((_e_nossa(atual) or _e_copia_do_windows(atual)) and not area.vestir(monitor, str(caminho))):
                    recusados[monitor] = caminho
    except OSError as erro:
        # A chave fica: é o único registro dos originais (a sessão seguinte só o troca pelo que a pessoa escolheu depois) e o próximo arranque tenta de novo.
        logging.warning("Não foi possível devolver o papel de parede: %s", erro)
        return

    # Quem o Windows recusou fica na chave (o original no iCloud Drive sem rede, por exemplo); só sai quem voltou de fato. O cache vai embora assim
    # mesmo: a tela não depende dele (o Windows guarda a própria cópia), e mantê-lo para um monitor que nunca mais ligar o faria crescer.
    _gravar_originais(recusados)
    _limpar_cache()


def restaurar_orfaos() -> None:
    if shared.schema.get_string(_CHAVE_ORIGINAIS):
        logging.info("Papel de parede de uma sessão anterior encontrado; desfazendo")
        restaurar()


# endregion
