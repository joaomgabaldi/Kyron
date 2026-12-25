# biblioteca.py
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""Os títulos da PSN como jogos da biblioteca: um ``Jogo`` sem executável por título.

Só acrescenta. Um título que sumiu da resposta não tira nada, e um jogo removido fica na store como removido: a
sincronização seguinte o acha lá e não o traz de volta.

O jogo entra na grade e no disco na hora, com a capa da PSN. Os dados da Steam, do HowLongToBeat e do SteamGridDB vêm
depois, um jogo por vez: a cota da Steam segura uma biblioteca grande por minutos, e todos juntos ocupariam as threads de
rede de que a importação de atalhos precisa. Quem ficou sem resposta (app fechado, rede) volta à fila na chamada seguinte.
"""

import logging
import threading
from collections import deque
from time import time
from typing import Callable

from PySide6.QtCore import Qt

from kyron import shared
from kyron.jogo import Jogo, capas_do_disco
from kyron.modelos import tarefas
from kyron.playstation import capas
from kyron.playstation.api import _TITLE_ID, Titulo
from kyron.store.pipeline import Pipeline
from kyron.utils.gravar_atomico import gravar_atomico
from kyron.utils.thread_principal import na_thread_principal

# Tudo aqui é só da thread principal.
_fila: deque[Jogo] = deque()  # à espera dos dados
_atual: Pipeline | None = None  # a busca em curso
# A linha "PlayStation" do painel de tarefas: [tarefa, feitos, total], somados os jogos daqui e as capas da sincronização.
_andamento: list | None = None

# Chamada quando o andamento chega ao fim (a sincronização a troca pelo aviso às telas).
ao_completar: Callable[[], None] = lambda: None


def id_do_jogo(title_id: str) -> str:
    return f"playstation_{title_id}"


# --- o andamento ---


def somar(quantos: int) -> None:
    """Mais ``quantos`` passos na linha do painel, que nasce com o primeiro."""
    global _andamento  # pylint: disable=global-statement
    if not quantos:
        return
    if _andamento is None:
        _andamento = [tarefas.comecar(_("PlayStation"), quantos), 0, quantos]
    else:
        _andamento[2] += quantos
        _andamento[0].atualizar(*_andamento[1:])


def avancar(quantos: int = 1) -> None:
    global _andamento  # pylint: disable=global-statement
    if not quantos or _andamento is None:
        return
    _andamento[1] += quantos
    tarefa, feitos, total = _andamento
    if feitos < total:
        tarefa.atualizar(feitos, total)
        return
    _andamento = None
    tarefa.terminar()
    ao_completar()


# --- a entrada ---


def importar(titulos: list[Titulo]) -> int:
    """Põe na biblioteca os títulos que ainda não estão nela; devolve quantos entraram. Só na thread principal."""
    entraram, por_buscar, sem_capa = 0, [], []
    com_steam = shared.schema.get_boolean("steam-metadata")
    with capas_do_disco():
        for titulo in titulos:
            # O id vira nome de arquivo.
            if not _TITLE_ID.fullmatch(titulo.title_id):
                continue
            jogo = shared.store.get(id_do_jogo(titulo.title_id))
            if jogo is None:
                jogo = _criar(titulo)
                entraram += 1
                por_buscar.append(jogo)
            elif jogo.removed:
                continue
            elif com_steam and not jogo.steam_checked and not _na_fila(jogo) and jogo not in por_buscar:
                por_buscar.append(jogo)
            if jogo.get_cover_path() is None:
                sem_capa.append((jogo, titulo.imagem))
    if sem_capa:
        threading.Thread(target=_por_capas_da_psn, args=(sem_capa,), name="capas-da-psn", daemon=True).start()
    somar(len(por_buscar))
    _fila.extend(por_buscar)
    _proximo()
    return entraram


def _na_fila(jogo: Jogo) -> bool:
    return jogo in _fila or (_atual is not None and _atual.game is jogo)


def _criar(titulo: Titulo) -> Jogo:
    jogo = Jogo(
        {
            "game_id": id_do_jogo(titulo.title_id),
            "source": "playstation",
            "name": titulo.nome,
            "executable": "",
            "plataforma": titulo.plataforma,
            "added": titulo.primeira or int(time()),
        }
    )
    shared.store.add_game(jogo, {}, run_pipeline=False)
    # O "Desfazer" de uma importação de atalhos em curso não pode levá-lo embora.
    shared.store.new_game_ids.discard(jogo.game_id)
    jogo.save()  # o sinal grava no disco e põe na grade
    return jogo


# --- as buscas ---


def _proximo() -> None:
    global _atual  # pylint: disable=global-statement
    while _atual is None and _fila and _fila[0].removed:  # removido enquanto esperava
        _fila.popleft()
        avancar()
    if _atual is not None or not _fila:
        return
    # `sem_ligacao`: o appID é o da versão de PC, e a ligação daria a este jogo os dados de um zerado do PC, apagando-o.
    # `only_missing`: o jogo já está na grade, e o que a pessoa editou enquanto ele esperava vale mais que a resposta.
    dados = {"sem_ligacao": True, "only_missing": True}
    _atual = Pipeline(_fila.popleft(), dados, shared.store.pipeline_managers)
    _atual.advanced.connect(_avancou, Qt.ConnectionType.DirectConnection)
    _atual.advance()


def _avancou() -> None:
    global _atual  # pylint: disable=global-statement
    if _atual is not None and _atual.is_done:
        _atual = None
        avancar()
        na_thread_principal(_proximo)  # enfileirado: sem busca assíncrona, a fila inteira seria uma recursão só


# --- a capa ---


def _por_capas_da_psn(sem_capa: list[tuple[Jogo, str]]) -> None:
    """Trabalho de thread: monta a capa provisória de cada um, inteira sobre o fundo desfocado (a da PSN é quadrada)."""
    from kyron.edicao import descartar_provisoria, preparar_capa  # noqa: PLC0415  (a edição puxa os managers)

    for jogo, imagem in sem_capa:
        origem = capas.arquivo(imagem)
        if origem is None or (montada := preparar_capa(origem)) is None:
            continue
        try:
            gravar_atomico(jogo.capa_da_psn, montada.read_bytes())
            na_thread_principal(_mostrar, jogo)
        except OSError as erro:
            logging.warning("PSN: capa não gravada (%s)", type(erro).__name__)
        finally:
            descartar_provisoria(montada)


def _mostrar(jogo: Jogo) -> None:
    if shared.store.get(jogo.game_id) is jogo:
        jogo.update()
