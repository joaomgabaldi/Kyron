# capa_video.py
#
# Copyright 2026 joaomgabaldi
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""Capa a partir de um vídeo: o ffmpeg o converte num WebP animado do tamanho das capas, sem áudio.

Daí em diante é uma capa animada como as do SteamGridDB. O enquadramento é o de ``enquadramento``.
O ``ffmpeg.exe`` vai no instalador, ao lado do Python do app; rodando do código-fonte, vale o do PATH.
"""

import io
import logging
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path
from typing import Callable, Iterable, Optional

from PIL import Image, UnidentifiedImageError

from kyron import shared
from kyron.utils.enquadramento import escala_sobre_fundo

SUFIXOS = (".mp4", ".m4v", ".mov", ".webm", ".mkv", ".avi")

# Só o começo do vídeo vira capa (um WebP de minutos seria enorme). 30 quadros/s é o que ``copias_animadas`` mantém.
DURACAO_MAXIMA_S = 15
QUADROS_POR_SEGUNDO = 30

# Só para um arquivo que trave o ffmpeg não deixar o diálogo carregando para sempre (15 s de vídeo levam uns 20 s).
LIMITE_DE_TEMPO = 300


class VideoFalhou(Exception):
    """O vídeo não pôde virar capa. A mensagem vai para o usuário."""


def eh_video(caminho: Path) -> bool:
    return caminho.suffix.lower() in SUFIXOS


def executavel() -> Optional[Path]:
    exe = Path(sys.executable).parent / "ffmpeg.exe"
    if exe.is_file():
        return exe
    achado = shutil.which("ffmpeg")
    return Path(achado) if achado else None


# Pixel não quadrado (DVD, celulares) vira quadrado antes de tudo, para o tamanho medido ser o que se vê.
_PIXEL_QUADRADO = "scale=trunc(iw*sar/2)*2:ih,setsar=1"


def filtro(largura: int, altura: int, capa: tuple[int, int]) -> str:
    largura_capa, altura_capa = capa
    inicio = f"{_PIXEL_QUADRADO},fps=fps='min(source_fps,{QUADROS_POR_SEGUNDO})',format=rgb24"
    escala = escala_sobre_fundo(largura, altura, capa)
    if escala is None:
        return f"{inicio},scale={largura_capa}:{altura_capa}:flags=bicubic"
    # O fundo de ``composite_cover`` é a imagem a 2x2 ampliada com bilinear; o ``scale`` do ffmpeg não interpola
    # de 2 pixels (sai em blocos chapados), então o degradê vem de um desfoque leve num 8x12.
    frente_l, frente_a = int(largura * escala), int(altura * escala)
    return (
        f"{inicio},split[origem][fundo_origem];"
        "[fundo_origem]scale=2:2:flags=area,scale=8:12:flags=neighbor,gblur=sigma=1.5,"
        f"scale={largura_capa}:{altura_capa}:flags=bicubic[fundo];"
        f"[origem]scale={frente_l}:{frente_a}:flags=bicubic[frente];"
        "[fundo][frente]overlay=(W-w)/2:(H-h)/2"
    )


# O que a conversão em andamento tem aberto. `encerrar` sobe a geração: a que veio de antes dele não começa outro ffmpeg.
_trava = threading.Lock()
_geracao = 0
_processos: set[subprocess.Popen] = set()
_arquivos: set[Path] = set()


def encerrar() -> None:
    """Para as conversões e apaga o que elas deixavam em %TEMP%: sem isto o ffmpeg seguiria depois de o app fechar."""
    global _geracao  # pylint: disable=global-statement
    with _trava:
        _geracao += 1
        processos, arquivos = list(_processos), list(_arquivos)
        for processo in processos:
            processo.kill()
    for processo in processos:
        try:
            processo.wait(2)  # até sair, ele segura os arquivos
        except subprocess.TimeoutExpired:
            logging.warning("O ffmpeg não encerrou a tempo")
    for arquivo in arquivos:
        _apagar(arquivo)


def _apagar(arquivo: Path) -> None:
    try:
        arquivo.unlink(missing_ok=True)
    except OSError as erro:
        logging.info("Temporário do vídeo não apagado (%s): %s", arquivo.name, erro)


def _rodar(argumentos: list[str], geracao: int) -> bytes:
    exe = executavel()
    if exe is None:
        raise VideoFalhou(_("O ffmpeg não foi encontrado."))
    with _trava:
        if geracao != _geracao:
            raise VideoFalhou
        try:
            processo = subprocess.Popen(
                [str(exe), "-hide_banner", "-loglevel", "error", "-nostdin", *argumentos],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                stdin=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except OSError as erro:
            raise VideoFalhou(_("Não foi possível iniciar o ffmpeg.")) from erro
        _processos.add(processo)
    try:
        saida, erros = processo.communicate(timeout=LIMITE_DE_TEMPO)
    except subprocess.TimeoutExpired as erro:
        processo.kill()
        processo.communicate()
        raise VideoFalhou(_("A conversão do vídeo demorou demais e foi interrompida.")) from erro
    finally:
        with _trava:
            _processos.discard(processo)
    if geracao != _geracao:
        raise VideoFalhou
    if processo.returncode != 0:
        logging.warning(
            "ffmpeg saiu com o código %s: %s",
            processo.returncode,
            erros.decode(errors="replace").strip(),
        )
        raise VideoFalhou(_("O arquivo não pôde ser lido como vídeo."))
    return saida


def _tamanho(video: Path, geracao: int) -> tuple[int, int]:
    png = _rodar(
        ["-i", str(video), "-map", "0:v:0", "-frames:v", "1", "-vf", _PIXEL_QUADRADO,
         "-f", "image2pipe", "-c:v", "png", "-"],
        geracao,
    )  # fmt: skip
    try:
        with Image.open(io.BytesIO(png)) as quadro:
            return quadro.size
    except (UnidentifiedImageError, OSError) as erro:
        raise VideoFalhou(_("O arquivo não pôde ser lido como vídeo.")) from erro


# Onde gravar as cópias reduzidas de uma capa e em que tamanho (``copias_animadas``).
Copias = Callable[[Path], Iterable[tuple[Path, tuple[int, int]]]]


def _saida_webp(rotulo: str, destino: Path, qualidade: int) -> list[str]:
    # Com perda, como as capas do SteamGridDB; o nível 2 custa ~10% de arquivo e codifica ~25% mais rápido que o 4.
    return ["-map", f"[{rotulo}]", "-c:v", "libwebp_anim", "-lossless", "0",
            "-quality", str(qualidade), "-compression_level", "2", "-loop", "0",
            "-f", "webp", str(destino)]  # fmt: skip


def converter(video: Path, copias: Copias = lambda _capa: ()) -> Path:
    """Um WebP animado, em %TEMP%, com o começo de ``video`` como capa. Roda fora da thread principal.

    As cópias reduzidas que ``copias`` pedir saem do mesmo ffmpeg (o Pillow levaria dezenas de segundos) e o
    Aplicar as reaproveita. Levanta ``VideoFalhou``, e sem mensagem se `encerrar` a interrompe.
    """
    geracao = _geracao
    largura, altura = _tamanho(video, geracao)
    descritor, nome = tempfile.mkstemp(prefix="cartridges_capa_", suffix=".webp")
    os.close(descritor)
    destino = Path(nome)
    reduzidas = list(copias(destino))
    # Um ramo do filtro por saída: a capa e cada cópia, reduzida com o mesmo Lanczos de ``copias_animadas``.
    grafo = f"[0:v:0]{filtro(largura, altura, shared.image_size)},split={1 + len(reduzidas)}[capa]"
    grafo += "".join(f"[r{indice}]" for indice in range(len(reduzidas)))
    saidas = _saida_webp("capa", destino, 85)
    for indice, (caminho, (largura_copia, altura_copia)) in enumerate(reduzidas):
        grafo += f";[r{indice}]scale={largura_copia}:{altura_copia}:flags=lanczos[c{indice}]"
        saidas += _saida_webp(f"c{indice}", caminho, 90)
    temporarios = {destino, *(caminho for caminho, _tamanho_copia in reduzidas)}
    with _trava:
        _arquivos.update(temporarios)
    try:
        _rodar(
            ["-y", "-t", str(DURACAO_MAXIMA_S), "-i", str(video),
             "-filter_complex", grafo, *saidas],
            geracao,
        )  # fmt: skip
        if destino.stat().st_size == 0:
            raise VideoFalhou(_("O arquivo não pôde ser lido como vídeo."))
    except BaseException:
        for caminho in temporarios:
            _apagar(caminho)
        raise
    finally:
        with _trava:
            _arquivos.difference_update(temporarios)
    return destino
