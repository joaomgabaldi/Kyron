# restauracao.py
#
# Copyright 2026 joaomgabaldi
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""O que sobra de uma restauração de backup depois da troca: os jogos restaurados cujo atalho ainda não foi encontrado.

Só existe enquanto `restauracao_pendente.json` existir na pasta do app; ele nasce na troca
(`backup.aplicar_pendente`) e morre quando a última pendência sai.
"""

import difflib
import json
import logging
import shutil
from pathlib import Path
from time import monotonic
from typing import Iterable, Optional

from kyron import shared
from kyron.conquistas import historico
from kyron.jogo import Jogo
from kyron.importer.shortcuts_source import atalhos_da_pasta
from kyron.store.store import _path_key
from kyron.utils import session_log, troca_de_id
from kyron.utils.gravar_atomico import apagar_insistindo, gravar_atomico, trocar_insistindo
from kyron.utils.ler_json import ler_json
from kyron.utils.name_cleaner import clean_for_search
from kyron.utils.save_cover import save_cover
from kyron.utils.texto import sem_acento_nem_caixa

_NOME = "restauracao_pendente.json"

# Lido uma vez por caminho (`e_pendente` roda por card em todo filtro); só `gravar` escreve e descarta a entrada.
_cache: dict[str, tuple[frozenset[str], int]] = {}
_NADA: tuple[frozenset[str], int] = (frozenset(), 0)
# Por caminho, até quando não insistir num arquivo preso: a grade pergunta por cada jogo, e cada leitura espera.
_preso_ate: dict[str, float] = {}


def _arquivo() -> Path:
    return shared.app_dir / _NOME


def _ler() -> tuple[frozenset[str], int]:
    caminho = _arquivo()
    chave = str(caminho)
    if chave not in _cache:
        if monotonic() < _preso_ate.get(chave, 0):
            return _NADA
        try:
            dados = ler_json(caminho)
            lidos = (
                frozenset(str(game_id) for game_id in dados.get("jogos", [])),
                int(dados.get("restaurado_em", 0)),
            )
        except FileNotFoundError:
            lidos = _NADA
        except OSError as erro:
            # Não ler agora não é não haver pendências: fica sem resposta, e a próxima consulta tenta de novo.
            logging.warning("%s não pôde ser lido agora: %s", caminho, erro)
            _preso_ate[chave] = monotonic() + 2
            return _NADA
        except (ValueError, TypeError, AttributeError, RecursionError):
            logging.warning("%s estragado; guardado à parte, e as pendências da restauração acabam", caminho)
            try:
                trocar_insistindo(caminho, caminho.with_name(_NOME + ".corrompido"))
            except OSError as erro:
                logging.warning("%s não pôde ser posto de lado: %s", caminho, erro)
            lidos = _NADA
        _cache[chave] = lidos
    return _cache[chave]


def disponivel() -> bool:
    """``False``: a lista existe e não pôde ser lida agora; ninguém pode concluir que ela está vazia, nem gravar por cima."""
    _preso_ate.pop(str(_arquivo()), None)
    _ler()
    return str(_arquivo()) in _cache


def existe() -> bool:
    return _arquivo().is_file()


def ids() -> frozenset[str]:
    return _ler()[0]


def restaurado_em() -> int:
    return _ler()[1]


def e_pendente(game_id: str) -> bool:
    return game_id in _ler()[0]


def gravar(game_ids: Iterable[str], quando: int) -> None:
    """Lista vazia apaga o arquivo e encerra o fluxo."""
    caminho = _arquivo()
    _cache.pop(str(caminho), None)
    ordenados = sorted(set(game_ids))
    if not ordenados:
        apagar_insistindo(caminho)
        return
    gravar_atomico(caminho, json.dumps({"restaurado_em": quando, "jogos": ordenados}, ensure_ascii=False))


def remover(game_id: str) -> None:
    if e_pendente(game_id):
        gravar(ids() - {game_id}, restaurado_em())


def resolver(encontrados: set[str]) -> None:
    """Depois de uma importação que varreu a pasta de atalhos até o fim: sai da lista o pendente achado
    (``encontrados`` é o ``duplicate_game_ids`` da store) e o que não está mais na store com esse id."""
    if not disponivel():
        return
    restantes = []
    for game_id in ids():
        jogo = shared.store.get(game_id)
        if jogo is None or jogo.removed or game_id in encontrados:
            continue
        restantes.append(game_id)
    gravar(restantes, restaurado_em())


def pendentes() -> list[Jogo]:
    jogos = [jogo for game_id in ids() if (jogo := shared.store.get(game_id)) is not None]
    return sorted(jogos, key=lambda jogo: sem_acento_nem_caixa(jogo.name))


def ids_que_dependem_de_atalho(pasta_games: Path) -> list[str]:
    """Os jogos de ``pasta_games`` que só abrem com um atalho: vivos, visíveis e de fonte de atalhos."""
    game_ids = []
    for arquivo in sorted(pasta_games.glob("*.json")):
        try:
            dados = ler_json(arquivo)
        except (OSError, ValueError, RecursionError):
            continue
        if (
            isinstance(dados, dict)
            and isinstance(dados.get("game_id"), str)
            and dados.get("source") not in ("imported", "playstation")
            and not dados.get("removed")
            and not dados.get("blacklisted")
        ):
            game_ids.append(dados["game_id"])
    return game_ids


# region Escolher atalho


class AtalhoJaExiste(Exception):
    """Já existe na pasta de atalhos um arquivo com o nome do escolhido."""


def _do_backup(jogo: Jogo) -> bool:
    return (jogo.added or 0) < restaurado_em()


def _pasta() -> Path:
    return Path(shared.schema.get_string("shortcuts-location")).expanduser()


def candidatos(jogo: Jogo) -> list[Path]:
    """Os atalhos da pasta que nenhum jogo do backup usa, os de nome mais parecido primeiro.
    Os de jogos criados pela importação depois da restauração entram: escolher um resolve o conflito.
    Para um jogo removido, todos: o que ele pede pode já ter entrado como jogo novo."""
    usados = set() if jogo.removed else {
        _path_key(outro.shortcut_path)
        for outro in shared.store
        if outro.shortcut_path and _do_backup(outro)
    }
    alvo = sem_acento_nem_caixa(clean_for_search(jogo.name))

    def parecido(caminho: Path) -> float:
        nome = sem_acento_nem_caixa(clean_for_search(caminho.stem))
        return difflib.SequenceMatcher(None, alvo, nome).ratio()

    livres = [c for c in atalhos_da_pasta() if _path_key(str(c)) not in usados]
    return sorted(livres, key=lambda c: (-parecido(c), sem_acento_nem_caixa(c.name)))


def copiar_para_a_pasta(origem: Path) -> Path:
    """``origem`` dentro da pasta de atalhos (um arquivo de fora é copiado para a raiz dela).
    ``AtalhoJaExiste`` se já houver lá um com esse nome: dois atalhos do mesmo jogo duplicariam o jogo."""
    raiz = _pasta()
    chave_raiz = _path_key(str(raiz)).rstrip("\\")
    chave_pai = _path_key(str(origem.parent)).rstrip("\\")
    if chave_pai == chave_raiz or (
        shared.schema.get_boolean("shortcuts-recursive")
        and chave_pai.startswith(chave_raiz + "\\")
    ):
        return origem
    destino = raiz / origem.name
    if destino.exists():
        raise AtalhoJaExiste(origem.name)
    shutil.copy2(origem, destino)
    return destino


def jogo_do_atalho(caminho: Path, tambem_do_backup: bool = False) -> Optional[Jogo]:
    """O jogo que a importação criou a partir de ``caminho`` depois da restauração, se houver.

    ``tambem_do_backup``: qualquer jogo da biblioteca que use o atalho, para um removido que volta."""
    chave = _path_key(str(caminho))
    for jogo in shared.store:
        if (
            jogo.shortcut_path
            and not jogo.removed
            and not jogo.blacklisted
            and (tambem_do_backup or not _do_backup(jogo))
            and _path_key(jogo.shortcut_path) == chave
        ):
            return jogo
    return None


def tem_historico(jogo: Jogo) -> bool:
    """Horas jogadas ou sessões: o tempo é gravado a cada minuto, e a sessão só entra no histórico quando termina bem."""
    return bool(jogo.playtime) or bool(session_log.load(jogo.game_id))


def resumo(jogo: Jogo) -> tuple[int, int, int]:
    """(segundos jogados, número de sessões, última vez jogado) para a tela de conflito."""
    return jogo.playtime or 0, len(session_log.load(jogo.game_id)), jogo.last_played or 0


def decidir(restaurado: Jogo, caminho: Path, novo: Optional[Jogo], decisao: str) -> bool:
    """Aplica a escolha para ``restaurado`` com o atalho ``caminho`` (``novo`` é o jogo que a importação já criou dele): ``"backup"`` e ``"mesclar"`` ficam com o restaurado (a mescla leva antes as sessões e o tempo do novo), ``"este_pc"`` com o novo. Quem chama importa em seguida, exceto em ``"este_pc"``: a varredura adota o restaurado pelo atalho novo. O lado preterido fica em "Jogos removidos" com tudo. ``False``: não foi possível gravar, e a escolha pode ser refeita."""
    # Conquista desbloqueada é fato, não uma versão a escolher: o histórico do jogo que sai passa também para o que fica.
    if decisao == "este_pc":
        if novo is not None:
            historico.transferir(restaurado.game_id, novo.game_id)
            troca_de_id.levar_mesclas(restaurado.game_id, novo.game_id)
        if not shared.store.preterir(restaurado):
            return False
        remover(restaurado.game_id)
        return True
    if novo is not None:
        if decisao == "mesclar":
            from kyron.utils.ligacao_zerado import mover_escolhas  # noqa: PLC0415  (importa este módulo)

            # O que a pessoa escolheu depois da restauração (capa, logo, papel de parede, iluminação) não some com o jogo que sai.
            leva_a_capa = (
                novo.capa_manual and not restaurado.capa_manual and restaurado.capa_da_sessao is None
                and (capa := novo.get_cover_path()) is not None
            )
            try:
                mover_escolhas(novo, restaurado)
                if leva_a_capa:
                    save_cover(restaurado.game_id, capa)
            except OSError as erro:
                logging.warning("Mescla de %s adiada: arquivos não copiados: %s", restaurado.name, erro)
                return False

            def somar() -> None:
                from kyron.playstation import versoes  # noqa: PLC0415  (importa este módulo)

                restaurado.playtime = (restaurado.playtime or 0) + (novo.playtime or 0)
                restaurado.last_played = max(restaurado.last_played or 0, novo.last_played or 0)
                versoes.trazer(novo, restaurado)
                restaurado.capa_manual = restaurado.capa_manual or leva_a_capa

            if not shared.store.absorver(novo, restaurado, somar):
                return False
            remover(novo.game_id)
        else:
            historico.transferir(novo.game_id, restaurado.game_id)
            troca_de_id.levar_mesclas(novo.game_id, restaurado.game_id)
            if not shared.store.preterir(novo):
                return False
    shared.store.apontar_atalho(restaurado, str(caminho))
    return True


# endregion
