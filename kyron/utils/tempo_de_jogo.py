# tempo_de_jogo.py
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""O cálculo da página "Tempo de jogo": junta o PC e o PlayStation num mesmo jogo, recorta por período de
calendário e agrupa por visão.

Só cálculo: sem Qt, disco ou rede. As chaves dos grupos são neutras (``pc``, ``ps5``, ``beaten``, ``2019``, o
gênero como gravado, ``""`` = sem informação); a tradução fica com quem exibe. Sessão é ``(end, seconds)`` e
conta no período em que **termina**, como no histórico de sessões. Datas em horário local.
"""

import functools
import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from kyron.utils.title_match import SUFIXOS_DE_EDICAO, tokenize

# Quem dá o nome e os metadados de um jogo mesclado: o PC, senão o PS5, senão o PS4.
_PRIORIDADE = {"pc": 0, "ps5": 1, "ps4": 2}


def _palavras(nome: str) -> tuple[str, ...]:
    return tuple(palavra for palavra in tokenize(nome, x_e_numero=False) if palavra != "and")


_SUFIXOS = sorted({_palavras(sufixo) for sufixo in SUFIXOS_DE_EDICAO}, key=len, reverse=True)
# Com estes, o PC costuma ter os dois ("Skyrim" e "Skyrim Special Edition"): a versão do PlayStation procura antes a mesma edição.
_RELANCAMENTOS = {
    tuple(tokenize(sufixo))
    for sufixo in (
        "redux", "enhanced", "enhanced edition", "anniversary edition", "edição de aniversário", "special edition", "edição especial",
    )
}  # fmt: skip


@functools.lru_cache(maxsize=16384)  # a biblioteca inteira passa por aqui a cada junção das versões
def normalizar_nome(nome: str, com_relancamento: bool = False) -> str:
    """O nome que decide se dois títulos são o mesmo jogo: as palavras de `title_match.tokenize` ("&" = "and", "VII" = "7", mas "X" é letra),
    menos o "and" (há quem escreva "Ratchet Clank"), sem os sufixos de edição, tirados do fim; ``com_relancamento`` mantém os de `_RELANCAMENTOS`. Não serve para busca a cada tecla: use `texto.sem_acento_nem_caixa`."""
    resto = _palavras(nome)
    sufixos = [s for s in _SUFIXOS if not com_relancamento or s not in _RELANCAMENTOS]
    # Sobra sempre uma palavra: "Deluxe Edition" continua ele mesmo.
    while sufixo := next((s for s in sufixos if len(resto) > len(s) and resto[-len(s) :] == s), None):
        resto = resto[: -len(sufixo)]
    return " ".join(resto)


_ANO = re.compile(r"(?<!\d)(1[89]\d\d|2\d\d\d)(?!\d)")


def ano_de(data: str | None) -> int | None:
    """O ano de uma data de lançamento em qualquer formato ("12 Mar, 2019", "2019-03-12"); ``None`` sem ano."""
    achado = _ANO.search(data) if data else None
    return int(achado.group(1)) if achado else None


def _no_intervalo(end: int, intervalo: tuple[int, int] | None) -> bool:
    return intervalo is None or intervalo[0] <= end < intervalo[1]


@dataclass
class Item:
    """Um título de uma plataforma: um jogo do PC ou um título da PSN."""

    chave: str  # "pc:<game_id>" | "ps:<conta>:<title_id>"
    nome: str
    plataforma: str  # "pc" | "ps4" | "ps5"
    total: int
    sessoes: list[tuple[int, int]]  # (end, seconds)
    vezes: int | None
    genero: str | None
    desenvolvedora: str | None
    ano: int | None
    status: str
    primeira: int | None
    ultima: int | None
    imagem: str
    game_id: str | None
    na_biblioteca: bool = True  # só importa no PC: a versão do PlayStation prefere um jogo que está na biblioteca
    nome_original: str = ""  # o da Sony, se ``nome`` foi editado no app: a junção vale por qualquer um dos dois

    @property
    def sem_data(self) -> int:
        """O tempo do total que nenhuma sessão explica (anterior ao histórico, restaurações)."""
        return max(0, self.total - sum(seconds for _end, seconds in self.sessoes))

    def sessoes_em(self, intervalo: tuple[int, int] | None) -> list[tuple[int, int]]:
        return [sessao for sessao in self.sessoes if _no_intervalo(sessao[0], intervalo)]

    def segundos_em(self, intervalo: tuple[int, int] | None) -> int:
        """Todo o período (``None``) é o total; os outros, as sessões que terminam no intervalo."""
        if intervalo is None:
            return self.total
        return sum(seconds for _end, seconds in self.sessoes_em(intervalo))


@dataclass
class JogoConsolidado:
    """Um jogo na tela: os itens de todas as plataformas que são ele."""

    chave: str
    nome: str
    itens: list[Item]
    sem_tempo: Item | None = None  # o do PC nunca jogado que é este jogo, fora dos ``itens``

    def segundos_em(self, intervalo: tuple[int, int] | None) -> int:
        return sum(item.segundos_em(intervalo) for item in self.itens)

    def sessoes_em(self, intervalo: tuple[int, int] | None) -> list[tuple[int, int]]:
        return [sessao for item in self.itens for sessao in item.sessoes_em(intervalo)]


def _ordenados(itens: list[Item]) -> list[Item]:
    return sorted(itens, key=lambda item: (_PRIORIDADE.get(item.plataforma, 9), item.chave))


def montar_jogo(itens: list[Item]) -> JogoConsolidado:
    principal = _ordenados(itens)[0]
    return JogoConsolidado(chave=principal.chave, nome=principal.nome, itens=itens)


class _Grupos:
    """Chaves que se juntam (union-find)."""

    def __init__(self, itens: list[Item]) -> None:
        self._pai = {item.chave: item.chave for item in itens}

    def raiz(self, chave: str) -> str:
        pai = self._pai
        while pai[chave] != chave:
            pai[chave] = pai[pai[chave]]
            chave = pai[chave]
        return chave

    def juntar(self, chave: str, com: str) -> None:
        self._pai[self.raiz(chave)] = self.raiz(com)

    def separados(self, itens: list[Item]) -> list[list[Item]]:
        grupos: dict[str, list[Item]] = defaultdict(list)
        for item in itens:
            grupos[self.raiz(item.chave)].append(item)
        return list(grupos.values())


def consolidar(itens: list[Item], mesclas: dict[str, str]) -> list[JogoConsolidado]:
    """Junta os itens do mesmo jogo pelo nome normalizado; ``mesclas`` (escolha manual) vence.

    ``mesclas[chave] == "solo"`` separa o item; ``mesclas[chave] == outra_chave`` o junta ao grupo da outra.
    Um alvo que não existe mais é ignorado e vale a regra automática.

    Dois itens do PC só se juntam pela escolha manual: o original e a Definitive Edition são dois jogos. As versões do
    PlayStation ficam com um só deles (`_repartir`).

    Primeiro vale o nome original, com o relançamento. Só a versão do PlayStation que assim ficou sem jogo do PC na biblioteca
    é procurada pelo nome sem o relançamento e pelo editado no app: nenhum dos dois desfaz uma junção.
    """
    chaves = {item.chave for item in itens}
    grupos, a_mao = _Grupos(itens), _Grupos(itens)
    por_nome: dict[str, str] = {}
    fixos = set()  # os que a pessoa mesclou ou separou: o nome não os move
    for item in itens:
        manual = mesclas.get(item.chave)
        if manual == "solo":
            fixos.add(item.chave)
            continue
        if manual in chaves and manual != item.chave:
            fixos.add(item.chave)
            grupos.juntar(item.chave, manual)
            a_mao.juntar(item.chave, manual)
            continue
        nome = normalizar_nome(item.nome_original or item.nome, com_relancamento=True)
        if not nome:
            continue  # Nome só de símbolos ("™", "..."): mesclar por ele juntaria jogos sem relação.
        if nome in por_nome:
            grupos.juntar(item.chave, por_nome[nome])
        else:
            por_nome[nome] = item.chave
    com_pc = {grupos.raiz(item.chave) for item in itens if item.plataforma == "pc" and item.na_biblioteca}
    por_nome = {}
    # Os do PC que estão na biblioteca antes: é com um deles que a versão do PlayStation deve ficar.
    for item in sorted(itens, key=lambda item: (item.plataforma != "pc", not item.na_biblioteca, item.chave)):
        for nome in dict.fromkeys((normalizar_nome(item.nome_original or item.nome), normalizar_nome(item.nome))):
            if not nome or item.chave in fixos:
                continue
            outro = por_nome.setdefault(nome, item.chave)
            if item.plataforma != "pc" and grupos.raiz(item.chave) not in com_pc:
                grupos.juntar(item.chave, outro)
    return [montar_jogo(parte) for membros in grupos.separados(itens) for parte in _repartir(membros, a_mao)]


def _repartir(membros: list[Item], a_mao: _Grupos) -> list[list[Item]]:
    """Desfaz a junção pelo nome entre jogos do PC: fica um grupo por jogo do PC (ou por mescla manual entre eles).

    As versões do PlayStation vão com o do PC ao qual foram mescladas ou, sem ele na biblioteca, com o primeiro que está.
    """
    if sum(item.plataforma == "pc" for item in membros) < 2:
        return [membros]
    partes = a_mao.separados(membros)

    def ordem(parte: list[Item]) -> tuple[bool, str]:
        return min((not item.na_biblioteca, item.chave) for item in parte if item.plataforma == "pc")

    do_pc = [parte for parte in partes if any(item.plataforma == "pc" for item in parte)]
    primeira = min(do_pc, key=ordem)
    dono = {item.chave: primeira for item in membros}
    for parte in do_pc:
        perde_as_do_ps = ordem(parte)[0] and not ordem(primeira)[0]
        dono |= {item.chave: parte for item in parte if item.plataforma == "pc" or not perde_as_do_ps}
    juntos: dict[int, list[Item]] = defaultdict(list)
    for item in membros:
        juntos[id(dono[item.chave])].append(item)
    return list(juntos.values())


@dataclass(frozen=True)
class Periodo:
    tipo: str  # "semana" | "mes" | "ano" | "tudo"
    deslocamento: int = 0


def _epoch(dia: date) -> int:
    return int(datetime.combine(dia, time()).timestamp())


def intervalo(periodo: Periodo, hoje: date, primeiro_dia: int) -> tuple[int, int] | None:
    """``[início, fim)`` do período de calendário, em epoch local; ``None`` para todo o período.

    ``primeiro_dia``: 1 = segunda … 7 = domingo (``Qt.DayOfWeek``). ``deslocamento`` -1 é o período anterior.
    """
    if periodo.tipo == "tudo":
        return None
    if periodo.tipo == "semana":
        inicio = hoje - timedelta(days=(hoje.isoweekday() - primeiro_dia) % 7, weeks=-periodo.deslocamento)
        fim = inicio + timedelta(weeks=1)
    elif periodo.tipo == "mes":
        meses = hoje.year * 12 + hoje.month - 1 + periodo.deslocamento
        inicio = date(meses // 12, meses % 12 + 1, 1)
        fim = date((meses + 1) // 12, (meses + 1) % 12 + 1, 1)
    elif periodo.tipo == "ano":
        inicio = date(hoje.year + periodo.deslocamento, 1, 1)
        fim = date(inicio.year + 1, 1, 1)
    else:
        raise ValueError(f"período desconhecido: {periodo.tipo}")
    return _epoch(inicio), _epoch(fim)


@dataclass
class Grupo:
    chave: str  # neutra: "pc", "ps5", "beaten", "2019", nome do gênero, "" = sem informação
    segundos: int
    jogos: list[JogoConsolidado]


def _metadado(jogo: JogoConsolidado, campo: str) -> str:
    """O metadado do item de maior prioridade que o tem (num jogo mesclado, o do PC)."""
    for item in _ordenados(jogo.itens):
        valor = getattr(item, campo)
        if valor:
            return str(valor)
    return ""


_CAMPO_DA_VISAO = {"generos": "genero", "status": "status", "lancamento": "ano", "desenvolvedoras": "desenvolvedora"}


def agrupar(jogos: list[JogoConsolidado], visao: str, intervalo: tuple[int, int] | None) -> list[Grupo]:
    """Os grupos da visão, do mais jogado ao menos; grupo ou jogo sem tempo no intervalo some.

    "resumo" é um grupo só (``""``) com tudo; "jogos", um grupo por jogo; em "plataformas" um jogo mesclado
    divide o tempo entre as plataformas. "habitos" não agrupa: é ``habitos()``.
    """
    # chave do grupo -> jogo -> itens dele que contam no grupo
    partes: dict[str, dict[int, tuple[JogoConsolidado, list[Item]]]] = defaultdict(dict)
    for jogo in jogos:
        if visao == "plataformas":
            for item in jogo.itens:
                partes[item.plataforma].setdefault(id(jogo), (jogo, []))[1].append(item)
            continue
        if visao == "resumo":
            chave = ""
        elif visao == "jogos":
            chave = jogo.chave
        elif visao in _CAMPO_DA_VISAO:
            chave = _metadado(jogo, _CAMPO_DA_VISAO[visao])
        else:
            raise ValueError(f"visão sem agrupamento: {visao}")
        partes[chave][id(jogo)] = (jogo, jogo.itens)

    grupos = []
    for chave, por_jogo in partes.items():
        contados = []
        for jogo, itens in por_jogo.values():
            segundos = sum(item.segundos_em(intervalo) for item in itens)
            if segundos > 0:
                contados.append((segundos, jogo))
        if contados:
            contados.sort(key=lambda par: (-par[0], par[1].nome))
            grupos.append(
                Grupo(
                    chave=chave,
                    segundos=sum(segundos for segundos, _jogo in contados),
                    jogos=[jogo for _segundos, jogo in contados],
                )
            )
    grupos.sort(key=lambda grupo: (-grupo.segundos, grupo.chave))
    return grupos


def habitos(jogos: list[JogoConsolidado], intervalo: tuple[int, int] | None, primeiro_dia: int) -> list[list[int]]:
    """Segundos por dia da semana × hora (7×24), só do PC; a linha 0 é ``primeiro_dia``.

    Cada sessão que termina no intervalo é repartida pelas horas que ocupou (início = ``end - seconds``),
    recortada ao intervalo.
    """
    grade = [[0] * 24 for _ in range(7)]
    for jogo in jogos:
        for item in jogo.itens:
            if item.plataforma != "pc":
                continue
            for end, seconds in item.sessoes_em(intervalo):
                # shortcut: só as últimas 24 h de cada sessão entram, mudar se houver sessões reais mais longas.
                instante = end - min(max(0, seconds), 86400)
                if intervalo is not None:
                    instante = max(instante, intervalo[0])
                while instante < end:
                    agora = datetime.fromtimestamp(instante)
                    hora_cheia = agora.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
                    # Na volta do horário de verão a hora cheia local pode não avançar: garante o passo.
                    proximo = min(end, max(int(hora_cheia.timestamp()), instante + 1))
                    grade[(agora.isoweekday() - primeiro_dia) % 7][agora.hour] += proximo - instante
                    instante = proximo
    return grade
