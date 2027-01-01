# versoes.py
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""Um jogo, várias versões: quais registros da biblioteca são o mesmo jogo no PC e no PlayStation.

Quem decide é a regra do Tempo de jogo (`consolidar`, com as mesclagens de lá). Na grade aparece o do PC, senão o do PS5,
senão o do PS4; os outros ficam na store sem aparecer. Dois jogos do PC nunca se escondem um ao outro, pois cada um abre
um executável: só o primeiro leva as versões do PlayStation.

O status, a nota e a anotação são gravados em todas as versões a cada mudança, então qualquer uma pode sair sem levar
nada. Cada campo leva no registro a origem e a data da última mudança (`Jogo.marcas`), copiadas com o valor. Num reencontro,
a mesma origem diz que o valor já foi um só, e vale o mais novo, mesmo que tenha sido apagado. Sem origem em comum é uma
primeira junção: vale o que está preenchido no PC, e o que estiver vazio vem do PlayStation. O mesmo quando o valor mais novo
do PlayStation está também noutro jogo do PC de mesmo nome: é dele, continua lá, e o que assume o cartão mantém o seu.

Numa mescla feita à mão (`mesclar`) a regra é a que a tela diz: vale o preenchido do PC, seja qual for o mais novo. Cada
registro guarda o que tinha (`Jogo.antes_da_mescla`), e `separar` o devolve se ninguém editou nada depois.

Os grupos são só da thread principal: ficam em memória e se refazem (uma vez por ciclo de eventos) quando um jogo entra, sai
ou muda de nome. O arquivo é lido em `recalcular`, na abertura; depois dela, `reler`, `mesclar` e `separar` vão ao disco
numa thread, uma por vez, e o que leram ou gravaram chega à principal na mesma ordem.
"""

import logging
from collections import deque
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from time import time
from typing import Any, NamedTuple
from uuid import uuid4

from PySide6.QtCore import QObject, Signal

from kyron import shared
from kyron.jogo import ANOTADOS, Jogo
from kyron.playstation import dados
from kyron.playstation.biblioteca import id_do_jogo
from kyron.utils import restauracao
from kyron.utils.tempo_de_jogo import Item, consolidar
from kyron.utils.thread_principal import na_thread_principal

_ORDEM = {"pc": 0, "ps5": 1, "ps4": 2}

_disco = ThreadPoolExecutor(max_workers=1, thread_name_prefix="versoes")
_prontos: deque[Callable[[], None]] = deque()  # o que já foi ao disco e a principal ainda não recebeu


class _Anotado(NamedTuple):
    valor: Any
    marca: list | None  # [origem, instante], como em `Jogo.marcas`


@dataclass(frozen=True)
class Versao:
    plataforma: str  # "pc" | "ps5" | "ps4"
    game_id: str
    title_id: str  # "" no PC
    segundos: int
    ultima: int


class _Sinais(QObject):
    # Os ids (frozenset) cujo grupo ou tempo no console mudou.
    mudou = Signal(object)


sinais = _Sinais()


@dataclass
class _Grupo:
    ids: tuple[str, ...]  # o primeiro é o representante
    comum: tuple[_Anotado, ...]  # por campo de `ANOTADOS`: o que as versões têm em comum


@dataclass
class _Estado:
    lido: dict[str, Any] | None = None  # o playstation.json; ``None`` até a primeira leitura boa: sem ele, ninguém se junta
    tempos: dict[str, tuple[int, int]] = field(default_factory=dict)  # do console: id -> (segundos, última vez)
    grupos: dict[str, _Grupo] = field(default_factory=dict)  # só os que têm PlayStation, por cada um dos ids
    vistos: dict[str, tuple[str, bool]] = field(default_factory=dict)
    # Os do PlayStation removidos com outra versão do mesmo jogo na biblioteca.
    encobertos: frozenset[str] = frozenset()
    herdados: dict[tuple[str, str], Any] = field(default_factory=dict)  # (id, campo) -> o que veio de outra versão
    pedido: bool = False


_estado = _Estado()


# --- consulta --------------------------------------------------------------------------------------


def plataforma_de(jogo: Jogo) -> str:
    if not jogo.do_playstation:
        return "pc"
    return "ps4" if jogo.plataforma == "ps4" else "ps5"


def tempo_e_ultima(*jogos: Jogo) -> tuple[int, int]:
    """Segundos jogados e última vez: os do PlayStation vêm da PSN, somadas as contas. Com vários, a soma e a mais nova."""
    partes = [
        _estado.tempos.get(jogo.game_id, (0, 0)) if jogo.do_playstation else (jogo.playtime, jogo.last_played)
        for jogo in jogos
    ]
    return sum(segundos for segundos, _ultima in partes), max(ultima for _segundos, ultima in partes)


def do_jogo(game_id: str) -> tuple[Versao, ...]:
    """As versões do jogo, na ordem pc, ps5, ps4; vazia se ele só existe no PC."""
    if shared.store is None:
        return ()
    grupo = _estado.grupos.get(game_id)
    jogos = [jogo for id_ in (grupo.ids if grupo else (game_id,)) if (jogo := shared.store.get(id_)) is not None]
    if not any(jogo.do_playstation for jogo in jogos):
        return ()
    return tuple(
        Versao(
            plataforma_de(jogo),
            jogo.game_id,
            jogo.game_id.removeprefix(id_do_jogo("")) if jogo.do_playstation else "",
            *tempo_e_ultima(jogo),
        )
        for jogo in jogos
    )


def representante(game_id: str) -> str:
    """O id mostrado na grade no lugar deste."""
    grupo = _estado.grupos.get(game_id)
    return grupo.ids[0] if grupo else game_id


def capa_de(jogo: Jogo) -> tuple[str, Path | None]:
    """A capa do cartão e o id do dono dela: a do jogo ou, sem ela, a de outra versão."""
    grupo = _estado.grupos.get(jogo.game_id)
    for dono in (jogo, *(shared.store.get(id_) for id_ in (grupo.ids if grupo else ()) if id_ != jogo.game_id)):
        if dono is not None and (caminho := dono.get_cover_path()) is not None:
            return dono.game_id, caminho
    return jogo.game_id, None


def encoberto(jogo: Jogo) -> bool:
    """O do PlayStation retirado de um cartão que continua na biblioteca pela outra versão: não vai para Jogos Zerados."""
    if not jogo.do_playstation:
        return False
    grupo = _estado.grupos.get(jogo.game_id)  # recém-removido, com os grupos ainda por refazer
    return jogo.game_id in _estado.encobertos or (grupo is not None and len(grupo.ids) > 1)


# --- status, nota e anotação -----------------------------------------------------------------------


def _anotados(jogo: Jogo) -> tuple[_Anotado, ...]:
    jogo.carimbar()
    marcas = jogo.marcas or {}
    return tuple(_Anotado(getattr(jogo, campo) or type(getattr(Jogo, campo))(), marcas.get(campo)) for campo in ANOTADOS)


def _por(jogo: Jogo, comum: tuple[_Anotado, ...]) -> None:
    for campo, anotado in zip(ANOTADOS, comum, strict=True):
        jogo.receber(campo, *anotado)
    jogo.save()
    jogo.update()


def espelhar(jogo: Jogo) -> None:
    """Copia status, nota e anotação do jogo para as outras versões dele, e grava as que mudaram."""
    grupo = _estado.grupos.get(jogo.game_id)
    # Contra o que há em comum, e não contra a outra versão: ela pode ter uma mudança ainda por gravar.
    if grupo is None or _anotados(jogo) == grupo.comum or shared.store.get(jogo.game_id) is not jogo:
        return
    if _estado.pedido:
        # O jogo pode ter acabado de sair do grupo (removido e excluído no mesmo ciclo).
        _refazer()
        if (grupo := _estado.grupos.get(jogo.game_id)) is None:
            return
    # Antes de gravar: cada gravação volta aqui, e com o grupo em dia não há o que copiar.
    grupo.comum = _anotados(jogo)
    for id_ in grupo.ids:
        if (outro := shared.store.get(id_)) is not None and _anotados(outro) != grupo.comum:
            _por(outro, grupo.comum)


def _ja_foram_um(a: _Anotado, b: _Anotado) -> bool:
    return a.marca is not None and b.marca is not None and a.marca[0] == b.marca[0]


def _preenchido(valor: Any) -> bool:
    return bool(valor.strip() if isinstance(valor, str) else valor)


def _escolher(a: _Anotado, b: _Anotado) -> _Anotado:
    """O que vale entre ``a`` (o de maior prioridade) e ``b``."""
    if _ja_foram_um(a, b):
        if a.marca[1] == b.marca[1]:
            return a if _preenchido(a.valor) else b
        return b if b.marca[1] > a.marca[1] else a
    if a.valor == b.valor:
        return a if a.marca else b
    return a if _preenchido(a.valor) else b


def _escolher_na_mescla(anotados: tuple[_Anotado, ...]) -> _Anotado:
    """O primeiro preenchido, na ordem das versões; trocando algum, com a data de agora, para valer sobre as cópias de fora."""
    vale = next((anotado for anotado in anotados if _preenchido(anotado.valor)), anotados[0])
    if vale.marca is None or all(anotado == vale for anotado in anotados):
        return vale
    return _Anotado(vale.valor, [vale.marca[0], max(time(), *(a.marca[1] + 0.001 for a in anotados if a.marca))])


def _com_marca(comum: tuple[_Anotado, ...]) -> tuple[_Anotado, ...]:
    """Quem ainda não tem origem ganha uma: as próximas mudanças de cada versão passam a ser comparáveis."""
    origem = uuid4().hex
    return tuple(anotado if anotado.marca else _Anotado(anotado.valor, [origem, 0]) for anotado in comum)


def trazer(zerado: Jogo, jogo: Jogo) -> None:
    """Passa ao jogo do PC o status, a nota e a anotação do zerado do PC ao qual ele se liga. Quem chama grava."""
    comum = []
    for campo, dele, proprio in zip(ANOTADOS, _anotados(zerado), _anotados(jogo), strict=True):
        # O que veio do PlayStation numa primeira junção não é do jogo: o zerado do PC vale mais.
        herdado = _estado.herdados.get((jogo.game_id, campo)) == proprio
        if herdado and not _ja_foram_um(dele, proprio) and _preenchido(dele.valor):
            comum.append(dele)
        else:
            comum.append(_escolher(proprio, dele))
    if jogo.marcas:
        comum = _com_marca(tuple(comum))
    for campo, anotado in zip(ANOTADOS, comum, strict=True):
        jogo.receber(campo, *anotado)


# --- os grupos -------------------------------------------------------------------------------------


def na_biblioteca(jogo: Jogo) -> bool:
    return not (jogo.removed or jogo.blacklisted or restauracao.e_pendente(jogo.game_id))


def _assinatura(jogo: Jogo) -> tuple[str, bool]:
    """O que decide o grupo de um jogo: o nome e se ele está na biblioteca."""
    return jogo.name, na_biblioteca(jogo)


def conferir(jogo: Jogo) -> None:
    """Um jogo mudou: leva a mudança às outras versões e, se ele entrou, saiu ou trocou de nome, pede outro cálculo."""
    espelhar(jogo)
    if _estado.vistos.get(jogo.game_id) != _assinatura(jogo):
        pedir()


def pedir() -> None:
    """Refaz os grupos no próximo ciclo de eventos: uma importação inteira vira poucos cálculos."""
    if _estado.lido is not None and not _estado.pedido:
        _estado.pedido = True
        na_thread_principal(_atender)


def _atender() -> None:
    if _estado.pedido:
        _refazer()


def recalcular() -> None:
    """Relê ``playstation.json`` nesta thread e refaz os grupos."""
    # Ilegível: valem os últimos dados lidos.
    if (lido := dados.guardados()) is not None:
        _estado.lido = lido
    _refazer()


def _no_disco(trabalho: Callable[[], dict[str, Any] | None], depois: Callable[[dict[str, Any] | None], None]) -> None:
    """``trabalho()`` na thread do disco e ``depois(resultado)`` na principal."""

    def rodar() -> None:
        lido = None
        try:
            lido = trabalho()
        except Exception:  # pylint: disable=broad-exception-caught
            logging.exception("Falha no disco das versões do PlayStation")
        _prontos.append(lambda: depois(lido))
        na_thread_principal(_receber_prontos)

    _disco.submit(rodar)


def _receber_prontos() -> None:
    while _prontos:
        _prontos.popleft()()


def encerrar() -> None:
    """Ao fechar o app: espera a fila do disco e aplica o que ela gravou. Sem isso, uma mescla feita na hora de sair não
    guardaria o que cada versão tinha, e separar não o devolveria."""
    _disco.submit(lambda: None).result()
    _receber_prontos()


def reler() -> None:
    """Como `recalcular`, depois de uma sincronização: lê numa thread e só refaz os grupos se os títulos ou as mesclagens mudaram."""
    _no_disco(dados.guardados, _relido)


def _relido(lido: dict[str, Any] | None) -> None:
    if lido is None:
        return
    antes, _estado.lido = _estado.lido, lido
    # Os jogos que entraram, saíram ou mudaram de nome já pediram o cálculo deles (`conferir`).
    if antes is None or any(antes[parte] != lido[parte] for parte in ("titulos", "mesclas")):
        _refazer()


def _item(chave: str, jogo: Jogo, original: str = "") -> Item:
    # `consolidar` só olha a chave, o nome, a plataforma e se está na biblioteca.
    na_grade = _estado.vistos[jogo.game_id][1]
    return Item(
        chave, jogo.name, plataforma_de(jogo), 0, [], None, None, None, None, "", None, None, "", jogo.game_id, na_grade, original
    )


def _formar(jogos: dict[str, Jogo], mesclas: dict[str, str]) -> tuple[list[tuple[str, ...]], frozenset[str]]:
    """Os ids de cada jogo que tem versão do PlayStation, na ordem de `_ORDEM`, e os encobertos."""
    vivo = {id_: assinatura[1] for id_, assinatura in _estado.vistos.items()}
    sem_titulo = {id_ for id_, jogo in jogos.items() if jogo.do_playstation}
    if not sem_titulo:
        return [], frozenset()
    # Os removidos entram na conta, como no Tempo de jogo (uma mescla pode passar por eles), e saem do grupo.
    itens = [_item(f"pc:{id_}", jogo) for id_, jogo in jogos.items() if not jogo.do_playstation]
    for chave, titulo in _estado.lido["titulos"].items():
        if (jogo := jogos.get(id_do_jogo(chave.split(":", 1)[1]))) is not None:
            itens.append(_item(f"ps:{chave}", jogo, titulo["nome"]))
            sem_titulo.discard(jogo.game_id)
    itens += [_item(f"ps::{id_}", jogos[id_]) for id_ in sem_titulo]

    candidatos, encobertos = [], set()
    for junto in consolidar(itens, mesclas):
        ids = {item.game_id for item in junto.itens}
        vivos = {id_ for id_ in ids if vivo[id_]}
        if vivos:
            encobertos |= {id_ for id_ in ids - vivos if jogos[id_].do_playstation}
            candidatos.append(sorted(vivos, key=lambda id_: (_ORDEM[plataforma_de(jogos[id_])], id_)))
    grupos, colocados = [], set()
    # O mesmo título em duas contas, separado numa só, está em dois candidatos: fica no maior.
    for ids in sorted(candidatos, key=len, reverse=True):
        do_ps = [id_ for id_ in ids if jogos[id_].do_playstation and id_ not in colocados]
        if do_ps:
            colocados.update(do_ps)
            grupos.append((*[id_ for id_ in ids if not jogos[id_].do_playstation][:1], *do_ps))
    return grupos, frozenset(encobertos)


def _refazer(mesclados: frozenset[str] = frozenset()) -> None:
    """``mesclados``: os ids que a pessoa acabou de mesclar; no grupo novo deles vale a regra de `mesclar`."""
    _estado.pedido = False
    if _estado.lido is None or shared.store is None:
        return
    jogos = {jogo.game_id: jogo for jogo in shared.store}
    _estado.vistos = {id_: _assinatura(jogo) for id_, jogo in jogos.items()}
    antes, tempos_antes, encobertos_antes = _estado.grupos, _estado.tempos, _estado.encobertos
    _estado.tempos = _tempos()
    _estado.grupos = {}
    formados, _estado.encobertos = _formar(jogos, _estado.lido["mesclas"])
    mudados, lembrados = [], set()
    do_pc = [jogo for jogo in jogos.values() if jogo.marcas and not jogo.do_playstation]
    for ids in formados:
        if (grupo := antes.get(ids[0])) is None or grupo.ids != ids:
            a_mao = len(ids) > 1 and not mesclados.isdisjoint(ids)
            grupo = _Grupo(ids, _juntar(ids, jogos, do_pc, a_mao))
            mudados.append(grupo)
            # Com o arquivo danificado, as separações se perderam e o nome pode juntar o que a pessoa tinha separado: como na
            # mescla, "Separar versões" devolve o de cada um.
            if a_mao or (dados.situacao() == "danificado" and any(_anotados(jogos[id_]) != grupo.comum for id_ in ids)):
                lembrados.add(ids)
                _lembrar([jogos[id_] for id_ in ids], grupo.comum)
        _estado.grupos.update(dict.fromkeys(ids, grupo))

    for grupo in mudados:
        for id_ in grupo.ids:
            if len(grupo.ids) > 1 and (_anotados(jogos[id_]) != grupo.comum or grupo.ids in lembrados):
                _por(jogos[id_], grupo.comum)

    def retrato(grupos: dict[str, _Grupo], tempos: dict[str, tuple[int, int]], id_: str) -> tuple | None:
        grupo = grupos.get(id_)
        return grupo and (grupo.ids, [tempos.get(i) for i in grupo.ids])

    sinais.mudou.emit(
        (encobertos_antes ^ _estado.encobertos)
        | frozenset(
            id_
            for id_ in {*antes, *_estado.grupos, *tempos_antes, *_estado.tempos}
            if retrato(antes, tempos_antes, id_) != retrato(_estado.grupos, _estado.tempos, id_)
            or tempos_antes.get(id_) != _estado.tempos.get(id_)
        )
    )


def _tempos() -> dict[str, tuple[int, int]]:
    tempos: dict[str, tuple[int, int]] = {}
    for chave, titulo in _estado.lido["titulos"].items():
        id_ = id_do_jogo(chave.split(":", 1)[1])
        segundos, ultima = tempos.get(id_, (0, 0))
        tempos[id_] = segundos + titulo["segundos"], max(ultima, titulo["ultima"] or 0)
    return tempos


def _juntar(ids: tuple[str, ...], jogos: dict[str, Jogo], do_pc: list[Jogo], a_mao: bool) -> tuple[_Anotado, ...]:
    """O status, a nota e a anotação de um grupo novo. ``do_pc``: os do PC que já se juntaram a alguém, removidos inclusive."""
    primeiro, *outros = (_anotados(jogos[id_]) for id_ in ids)
    if not outros:
        return primeiro
    no_pc = not jogos[ids[0]].do_playstation
    comum = []
    for campo, valendo, *do_ps in zip(ANOTADOS, primeiro, *outros, strict=True):
        if a_mao:
            comum.append(_escolher_na_mescla((valendo, *do_ps)))
            continue
        for outro in do_ps:
            de_outro_jogo = no_pc and any(j.game_id != ids[0] and j.marcas.get(campo) == outro.marca for j in do_pc)
            if not (de_outro_jogo and _preenchido(valendo.valor)):
                valendo = _escolher(valendo, outro)
        comum.append(valendo)
    comum = _com_marca(tuple(comum))
    for campo, antes, anotado in zip(ANOTADOS, primeiro, comum, strict=True):
        if _preenchido(anotado.valor) and not _preenchido(antes.valor):
            _estado.herdados[ids[0], campo] = anotado
    return comum


# --- mesclar e separar à mão -------------------------------------------------------------------------


def _id_da_chave(chave: str) -> str:
    """O id do jogo de uma chave do Tempo de jogo: ``pc:<game_id>`` ou ``ps:<conta>:<title_id>``."""
    return chave.removeprefix("pc:") if chave.startswith("pc:") else id_do_jogo(chave.rsplit(":", 1)[1])


def vencedor_da_mescla(chaves: list[str], com: str) -> Jogo | None:
    """O jogo cujos status, nota e anotação valeriam, se `mesclar` trocasse um valor preenchido de alguma versão."""
    if _estado.lido is None or shared.store is None:
        return None
    if _estado.pedido:
        _refazer()
    # Só os já vistos: uma importação em curso acrescenta jogos de outra thread.
    jogos = {jogo.game_id: jogo for jogo in shared.store if jogo.game_id in _estado.vistos}
    mesclas = _estado.lido["mesclas"] | {chave: com for chave in chaves if chave != com}
    ids = {_id_da_chave(chave) for chave in (*chaves, com)}
    for grupo in _formar(jogos, mesclas)[0]:
        if ids.isdisjoint(grupo):
            continue
        for anotados in zip(*(_anotados(jogos[id_]) for id_ in grupo), strict=True):
            valores = [anotado.valor for anotado in anotados if _preenchido(anotado.valor)]
            if any(valor != valores[0] for valor in valores):
                return jogos[grupo[0]]
    return None


def mesclas() -> dict[str, str]:
    """As mesclagens manuais em vigor: ``item -> outro item`` ou ``item -> "solo"``."""
    return _estado.lido["mesclas"] if _estado.lido is not None else {}


def mesclar(chaves: list[str], com: str, ao_terminar: Callable[[bool], None] = lambda _gravou: None) -> None:
    """Junta os itens ``chaves`` ao jogo de ``com``. Em cada campo vale o preenchido do PC; o vazio vem da outra versão.

    ``ao_terminar`` recebe, na thread principal, se foi gravado; sem gravar, nada muda."""

    def juntar(lido: dict[str, Any] | None) -> None:
        if lido is not None:
            if _estado.pedido:
                _refazer()
            _estado.lido = lido
            _refazer(frozenset(_id_da_chave(chave) for chave in (*chaves, com)))
        ao_terminar(lido is not None)

    _no_disco(lambda: dados.mesclar(chaves, com), juntar)


def separar(chaves: list[str], ao_terminar: Callable[[bool], None] = lambda _gravou: None) -> None:
    """Deixa cada item sozinho e devolve às versões o que tinham antes da mescla; editadas depois dela, ficam com as cópias.

    ``ao_terminar`` é como em `mesclar`."""

    def soltar(lido: dict[str, Any] | None) -> None:
        if lido is not None:
            _estado.lido = lido
            _refazer()
            _devolver(chaves)
        ao_terminar(lido is not None)

    _no_disco(lambda: dados.separar(chaves), soltar)


def _devolver(chaves: list[str]) -> None:
    if shared.store is None:
        return
    ids = {_id_da_chave(chave) for chave in chaves}
    for mescla in {jogo.antes_da_mescla["id"] for jogo in shared.store if jogo.game_id in ids and jogo.antes_da_mescla}:
        membros = _da_mescla(mescla)
        if any((grupo := _estado.grupos.get(jogo.game_id)) and len(grupo.ids) > 1 for jogo in membros):
            continue  # ainda há versões juntas
        devolver = _intacta(membros)
        for jogo in membros:
            antes, jogo.antes_da_mescla = jogo.antes_da_mescla, None
            if devolver:
                for campo in ANOTADOS:
                    jogo.receber(campo, antes[campo][0], None)
                jogo.marcas = {campo: antes[campo][1] for campo in ANOTADOS if antes[campo][1]} or None
            jogo.save()
            jogo.update()


def _da_mescla(mescla: str) -> list[Jogo]:
    return [jogo for jogo in shared.store if jogo.antes_da_mescla and jogo.antes_da_mescla["id"] == mescla]


def _intacta(membros: list[Jogo]) -> bool:
    """Nenhuma versão da mescla foi editada nem excluída: devolver o de antes não perde o único exemplar de um valor."""
    return len(membros) == membros[0].antes_da_mescla["versoes"] and all(
        anotado.marca == jogo.antes_da_mescla[campo][2]
        for jogo in membros
        for campo, anotado in zip(ANOTADOS, _anotados(jogo), strict=True)
    )


def _lembrar(jogos: list[Jogo], comum: tuple[_Anotado, ...]) -> None:
    """Guarda em cada registro o que ele tem antes de receber ``comum``.

    Uma mescla sobre outra ainda intacta vira uma só, com o de antes da primeira. Por isso alcança também os jogos da
    primeira que já não estão com estes.
    """
    de_fora: list[Jogo] = []
    for anterior in {jogo.antes_da_mescla["id"] for jogo in jogos if jogo.antes_da_mescla}:
        membros = _da_mescla(anterior)
        intacta = _intacta(membros)
        for jogo in membros:
            if not intacta:
                jogo.antes_da_mescla = None
            if jogo not in jogos:
                de_fora.append(jogo)
    juntos = [*jogos, *(jogo for jogo in de_fora if jogo.antes_da_mescla)]
    mescla = {"id": uuid4().hex, "versoes": len(juntos)}
    for jogo in jogos:
        antes = jogo.antes_da_mescla or dict(zip(ANOTADOS, _anotados(jogo), strict=True))
        jogo.antes_da_mescla = mescla | {
            campo: [*antes[campo][:2], novo.marca] for campo, novo in zip(ANOTADOS, comum, strict=True)
        }
    for jogo in de_fora:
        if jogo.antes_da_mescla:
            jogo.antes_da_mescla = jogo.antes_da_mescla | mescla
        jogo.save()
