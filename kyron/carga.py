# carga.py
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""A carga da biblioteca do disco (`games/*.json`) na abertura."""

import json
import logging
import math
import re
import threading
from pathlib import Path
from time import time
from types import SimpleNamespace
from typing import Any, Optional

from kyron import shared
from kyron.jogo import Jogo, capas_do_disco
from kyron.utils import troca_de_id
from kyron.utils.constantes import INSTANTE_MAXIMO
from kyron.utils.gravar_atomico import trocar_insistindo
from kyron.utils.ler_json import ler_json

# O tipo de cada campo que um game_id.json persiste, fora os de identidade (conferidos em `carregar_jogos_do_disco`).
_NUMBER = (int, float)
# Todo id que o app gera: `imported_12`, `shortcuts_<hash>`.
_GAME_ID_RE = re.compile(r"[A-Za-z0-9_-]+")
# A tentativa de depois da abertura e a de uma importação correm em threads: juntas, trariam o mesmo registro duas vezes.
_RETOMADA = threading.Lock()
# Registros presos em seguida, depois dos quais a leitura para de insistir.
_FALHAS_SEGUIDAS = 3

_GAME_FIELD_TYPES: dict[str, Any] = {
    **dict.fromkeys(
        (
            "added",
            "last_played",
            "playtime",
            "rating",
            "metacritic",
            "steam_checked",
            "hltb_id",
            "hltb_main",
            "hltb_main_extra",
            "hltb_completionist",
            "install_size",
            "install_size_ts",
            "version",
            "shortcut_mtime",
            "update_available_ts",
            "update_dismissed_ts",
            "removido_em",
        ),
        _NUMBER,
    ),
    **dict.fromkeys(
        (
            "status",
            "notes",
            "developer",
            "publisher",
            "release_date",
            "steam_review",
            "genre",
            "controller_support",
            "description",
            "steam_idioma",
            "steam_appid",
            "shortcut_path",
            "process_executable",
            "update_url",
            "ludusavi_nome",
            "plataforma",
        ),
        str,
    ),
    **dict.fromkeys(
        (
            "gamepad_recommended",
            "removed",
            "blacklisted",
            "run_as_admin",
            "track_process",
            "track_updates",
            "aviso_dos_inis_ligado",
            "conquistas",
            "saves_local_desconhecido_avisado",
            "backup_dos_saves_desligado",
            "comando_a_conferir",
            "appid_manual",
            "ausente",
            "zerado_removido",
            "preterido",
            "excluido",
            "capa_manual",
        ),
        bool,
    ),
    "hltb_chapters": list,
}

# Os que são um instante (epoch, em s): fora da faixa, a tela do jogo quebraria ao escrever a data.
_INSTANTES = frozenset(
    {
        "added",
        "last_played",
        "install_size_ts",
        "shortcut_mtime",
        "update_available_ts",
        "update_dismissed_ts",
        "removido_em",
    }
)

# Campos cujo default é None: só neles `null` é "não informado" (`"version": null` virava `None > 1.6`).
_NULLABLE_GAME_KEYS = frozenset(
    {
        "metacritic",
        "hltb_id",
        "hltb_main",
        "hltb_main_extra",
        "hltb_completionist",
        "developer",
        "publisher",
        "release_date",
        "steam_review",
        "genre",
        "controller_support",
        "description",
        "steam_appid",
        "hltb_chapters",
    }
)


def sanitize_game_fields(data: dict, record_name: str) -> dict:
    """Descarta campos de tipo errado num registro editado à mão: cai o campo, não o jogo. Muta e devolve ``data``."""
    for key, expected in _GAME_FIELD_TYPES.items():
        if key not in data:
            continue
        value = data[key]
        if value is None and key in _NULLABLE_GAME_KEYS:
            continue
        valid = isinstance(value, expected) and not (
            key == "hltb_chapters"
            and not all(isinstance(chapter, dict) for chapter in value)
        )
        # O JSON do Python aceita NaN e Infinity.
        if valid and expected is _NUMBER:
            valid = math.isfinite(value) and (key not in _INSTANTES or 0 <= value < INSTANTE_MAXIMO)
        if not valid:
            logging.warning("Campo %s inválido em %s, ignorado", key, record_name)
            del data[key]
    return data


def _por_de_lado(game_file: Path, motivo: object) -> bool:
    """Guarda com outro nome um registro estragado, para nada ser gravado por cima. ``False`` se não deu."""
    destino = game_file.with_name(f"{game_file.name}.corrompido")
    if destino.exists():
        destino = game_file.with_name(f"{game_file.name}.{int(time())}.corrompido")
    try:
        trocar_insistindo(game_file, destino)
    except OSError as error:
        logging.warning("O registro %s está estragado (%s) e não pôde ser posto de lado: %s", game_file.name, motivo, error)
        return False
    logging.error("O registro %s está estragado (%s); guardado como %s", game_file.name, motivo, destino.name)
    return True


def _malformado(data: Any) -> bool:
    # `Jogo.__init__` lê `source` fora do guarda do JSON: sem ele a abertura inteira cairia. O executável vazio só vale
    # num jogo zerado recriado por backup e num do PlayStation. O game_id vira nome de arquivo: um "..\x" de backup alheio saía da pasta.
    return (
        not isinstance(data, dict)
        or not all(isinstance(data.get(key), str) and data[key] for key in ("source", "game_id", "name"))
        or not _GAME_ID_RE.fullmatch(data["game_id"])
        or not isinstance(data.get("executable"), str)
        or not (data["executable"] or data.get("removed") is True or data["source"] == "playstation")
    )


def _ler_jogo(game_file: Path, store: Any, insistir: bool = True) -> Optional[Jogo]:
    """O jogo do arquivo. O que não pôde ser lido agora fica em ``store.nao_lidos``, intocado; o estragado é posto de lado."""
    try:
        data = ler_json(game_file) if insistir else json.loads(game_file.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except OSError as error:
        logging.warning("O registro %s não pôde ser lido agora: %s", game_file.name, error)
        store.nao_lidos.add(game_file.stem)
        return None
    except (ValueError, RecursionError) as error:
        data, motivo = None, type(error).__name__
    else:
        motivo = "fora do formato"
    if _malformado(data):
        if _por_de_lado(game_file, motivo):
            store.estragados += 1
        else:
            store.nao_lidos.add(game_file.stem)
        return None
    if game_file.stem.casefold() != data["game_id"].casefold():
        # Uma cópia deixada na pasta: o registro do jogo é o que tem o nome dele.
        logging.warning("O arquivo %s não é o registro de %s, ignorado", game_file.name, data["game_id"])
        return None
    # Um arquivo por vez: o que escapar da limpeza acima custa esse jogo, não a janela inteira.
    try:
        return Jogo(sanitize_game_fields(data, game_file.name))
    except Exception:  # pylint: disable=broad-exception-caught
        logging.exception("Skipping unloadable game record %s", game_file.name)
        store.nao_lidos.add(game_file.stem)
        return None


def _sem_os_incorporados(jogos: dict[str, Jogo]) -> list[Jogo]:
    """Tira os registros cujos dados já estão noutro: o app fechou, ou o arquivo estava preso, antes de eles serem apagados.

    Devolve os que perderam a marca da troca: ela tem de sair também do disco, senão valeria para o próximo jogo que usasse o id."""
    sem_marca = []
    for jogo in list(jogos.values()):
        if jogo.incorporado is None or jogo.game_id not in jogos:
            continue
        antigo, adicionado = jogo.incorporado
        velho = jogos.get(antigo)
        if velho is jogo or not _GAME_ID_RE.fullmatch(antigo):
            jogo.incorporado = None
            sem_marca.append(jogo)
            continue
        if velho is not None and velho.added == adicionado:
            del jogos[antigo]
        if troca_de_id.terminar(antigo, adicionado, jogo.game_id):
            jogo.incorporado = None
            sem_marca.append(jogo)
    return sem_marca


def carregar_jogos_do_disco(store: Any) -> int:
    """Lê cada arquivo de ``shared.games_dir`` e o entrega a ``store.add_game``; devolve quantos chegaram sem erro.

    ``store.nao_lidos`` sai com os ids em que nada pode ser gravado, e ``store.estragados`` com quantos foram postos de lado."""
    store.nao_lidos, store.estragados = set(), 0
    jogos = {}
    if shared.games_dir.is_dir():
        # Ignora sobras como .json.tmp de uma gravação interrompida.
        jogos = _ler_varios([arquivo for arquivo in shared.games_dir.iterdir() if arquivo.suffix == ".json"], store)
    return _entregar(store, jogos)


def _ler_varios(arquivos: list[Path], store: Any) -> dict[str, Jogo]:
    jogos: dict[str, Jogo] = {}
    seguidas = 0
    for arquivo in arquivos:
        presos = len(store.nao_lidos)
        # Muitos seguidos é a pasta que nega a leitura, e não um arquivo preso: esperar por cada um prenderia a abertura.
        if (jogo := _ler_jogo(arquivo, store, insistir=seguidas < _FALHAS_SEGUIDAS)) is not None:
            jogos[jogo.game_id] = jogo
        seguidas = seguidas + 1 if len(store.nao_lidos) > presos else 0
    return jogos


def retomar(store: Any) -> None:
    """O que um arquivo preso, ou uma queda, deixou para depois: os registros não lidos e as trocas de id. Fora da thread principal: espera por arquivos."""
    with _RETOMADA:
        reler_os_que_faltaram(store)
        store.terminar_trocas()


def reler_os_que_faltaram(store: Any) -> int:
    """Tenta de novo os registros presos na abertura, antes de uma importação; devolve quantos entraram."""
    presos = set(store.nao_lidos)
    # Só saem de `nao_lidos` depois de lidos: durante a leitura, a sincronização da PSN criaria um jogo por cima.
    lidos = SimpleNamespace(nao_lidos=set(), estragados=0)
    jogos = _ler_varios([shared.games_dir / f"{id_}.json" for id_ in sorted(presos) if store.get(id_) is None], lidos)
    store.nao_lidos = (store.nao_lidos - presos) | lidos.nao_lidos
    store.estragados += lidos.estragados
    entraram = _entregar(store, jogos)
    for jogo in jogos.values():
        jogo.update()  # na abertura, quem mostra é a própria carga
    return entraram


def _entregar(store: Any, jogos: dict[str, Jogo]) -> int:
    carregados = 0
    sem_marca = _sem_os_incorporados(jogos)
    with capas_do_disco():
        for game in jogos.values():
            try:
                store.add_game(game, {"skip_save": True})
            except Exception:  # pylint: disable=broad-exception-caught
                logging.exception("Skipping unloadable game record %s", game.game_id)
                store.nao_lidos.add(game.game_id)
            else:
                carregados += 1
    for game in sem_marca:
        game.save()
    return carregados
