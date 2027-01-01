# troca_de_id.py
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""Passa para outro id tudo o que está guardado sob o id de um jogo: imagens, escolhas, sessões, conquistas e mesclas.

Um jogo muda de id quando o atalho dele muda, e dois registros viram um quando são o mesmo jogo. A ordem é sempre a mesma:
o registro novo vai inteiro para o disco, com a marca `Jogo.incorporado` dizendo qual é o velho; depois os arquivos mudam
de nome; só no fim o velho é apagado. Uma queda, ou um arquivo preso, no meio deixa a marca, e `terminar` acaba o serviço na
abertura ou na importação seguinte.
"""

import json
import logging
from pathlib import Path

from kyron import shared
from kyron.conquistas import historico
from kyron.utils import copias_animadas, session_log
from kyron.utils.constantes import SUFIXOS_DE_CAPA
from kyron.utils.gravar_atomico import apagar_insistindo, copiar_atomico, gravar_atomico, trocar_insistindo
from kyron.utils.ler_json import ler_json
from kyron.utils.logo_arquivos import IMAGE_SUFFIXES
from kyron.utils.wallhaven import IMAGE_SUFFIXES as WALLPAPER_SUFFIXES


def registro(game_id: str) -> Path:
    return shared.games_dir / f"{game_id}.json"


def _grupos(game_id: str) -> list[list[Path]]:
    """Os arquivos do jogo, fora o registro: a capa, o logo, o papel de parede e a cor da iluminação. Com escolha gravada
    (`.json`), ela é a última do grupo: existindo no destino, o grupo já passou inteiro."""
    return [
        [shared.covers_dir / f"{game_id}{sufixo}" for sufixo in SUFIXOS_DE_CAPA],
        [shared.logos_dir / f"{game_id}{sufixo}" for sufixo in (*IMAGE_SUFFIXES, ".json")],
        [shared.wallpapers_dir / f"{game_id}{sufixo}" for sufixo in (*WALLPAPER_SUFFIXES, ".json")],
        [shared.fitas_dir / f"{game_id}.json"],
    ]


def arquivos_do_jogo(game_id: str) -> list[Path]:
    """Os de `_grupos`, para apagar."""
    return [caminho for grupo in _grupos(game_id) for caminho in grupo]


def _levar(origem: Path, destino: Path) -> bool:
    """``True`` se ``origem`` já não existe. Presa por outro programa, vale a cópia, e a original sai depois."""
    try:
        trocar_insistindo(origem, destino)
        return True
    except FileNotFoundError:
        return True
    except OSError as erro:
        logging.warning("Could not move %s to %s: %s", origem, destino, erro)
    try:
        copiar_atomico(origem, destino)
    except OSError as erro:
        logging.warning("Could not copy %s to %s: %s", origem, destino, erro)
    return False


def _levar_escolha(origem: Path, destino: Path, antigo: str, novo: str) -> bool:
    """A escolha do logo e a do papel de parede nomeiam a imagem, que mudou de nome."""
    try:
        dados = ler_json(origem)
    except FileNotFoundError:
        return True
    except OSError as erro:
        logging.warning("Could not read %s: %s", origem, erro)
        return False
    except (ValueError, RecursionError):
        return _levar(origem, destino)
    if not isinstance(dados, dict) or not dados.get("file"):
        return _levar(origem, destino)
    dados["file"] = str(dados["file"]).replace(antigo, novo, 1)
    try:
        gravar_atomico(destino, json.dumps(dados))
        apagar_insistindo(origem)
    except OSError as erro:
        logging.warning("Could not move %s to %s: %s", origem, destino, erro)
        return False
    return True


def levar_arquivos(antigo: str, novo: str, sobrepor: bool = True) -> bool:
    """Imagens e escolhas. ``sobrepor=False``: o que ``novo`` já tem fica. Devolve se nada ficou para trás."""
    tudo = True
    for de, para in zip(_grupos(antigo), _grupos(novo), strict=True):
        com_escolha = para[-1].suffix == ".json"
        if not sobrepor and any(caminho.exists() for caminho in (para[-1:] if com_escolha else para)):
            continue
        for origem, destino in zip(de, para, strict=True):
            if not origem.exists():
                continue
            if origem.suffix == ".json" and len(de) > 1:
                tudo &= _levar_escolha(origem, destino, antigo, novo)
            else:
                tudo &= _levar(origem, destino)
    # As cópias animadas são refeitas se faltarem: não seguram a troca, e as de outra capa enganariam a grade.
    for origem, destino in copias_animadas.pares_de_migracao(antigo, novo) if sobrepor else ():
        _levar(origem, destino)
    return tudo


def levar_sessoes(antigo: str, novo: str) -> bool:
    if session_log.mover_jogo(antigo, novo):
        return True
    logging.warning("As sessões de %s ainda não passaram para %s", antigo, novo)
    return False


def _levar_conquistas(antigo: str, novo: str) -> bool:
    historico.mover(antigo, novo)
    return not historico.caminho(antigo).exists()


def levar_mesclas(antigo: str, novo: str) -> bool:
    from kyron.playstation import dados, versoes  # noqa: PLC0415  (importam a store)

    lidos = dados.guardados()
    if lidos is None:
        return False
    if not any(f"pc:{antigo}" in par for par in lidos["mesclas"].items()):
        return True
    if not dados.trocar_id(antigo, novo):
        return False
    versoes.reler()  # na fila do disco: uma leitura de antes da troca não chega depois desta
    return True


def levar_historico(antigo: str, novo: str) -> bool:
    """Sessões, conquistas e mesclas, somadas às que ``novo`` tem. Devolve se nada ficou para trás."""
    return all([levar_sessoes(antigo, novo), _levar_conquistas(antigo, novo), levar_mesclas(antigo, novo)])


def terminar(antigo: str, adicionado: float, novo: str) -> bool:
    """Acaba uma troca interrompida. ``True``: não resta nada a fazer.

    Só mexe em ``antigo`` se o registro dele ainda for o que foi incorporado: o id pode já ser de outro jogo.
    """
    try:
        dados = ler_json(registro(antigo))
    except FileNotFoundError:
        return True
    except OSError:
        return False
    except (ValueError, RecursionError):
        return True
    if not isinstance(dados, dict) or dados.get("game_id") != antigo or dados.get("added", 0) != adicionado:
        return True
    if not (levar_arquivos(antigo, novo, sobrepor=False) and levar_historico(antigo, novo)):
        return False
    try:
        for caminho in (*arquivos_do_jogo(antigo), registro(antigo)):
            apagar_insistindo(caminho)
    except OSError as erro:
        logging.warning("O registro antigo de %s ainda não pôde ser apagado: %s", novo, erro)
        return False
    logging.info("Troca de %s para %s terminada", antigo, novo)
    return True
