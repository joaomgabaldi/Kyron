# dados.py
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""Os dados do PlayStation em disco: o que as sincronizações trouxeram, prontos para o cálculo do tempo de jogo.

``playstation.json`` guarda, por conta, o maior total já visto de cada título (a referência da próxima diferença), os
títulos, o que já se leu dos troféus e as mesclagens manuais (de jogos do PC e do PlayStation). A PSN só dá o total
acumulado: a cada sincronização, o que passou da referência vira uma sessão sintética em ``playstation_sessions.jsonl``,
com o fim no instante da sincronização. A primeira sincronização de uma conta (e a primeira depois de
reconectar) é só o ponto de partida: o total anterior não tem data e viraria um pico falso.

Os dois arquivos podem ter sido editados à mão ou cortados: tudo é validado na leitura. Um ``playstation.json``
danificado é posto de lado e a contagem recomeça; um de versão mais nova, ou preso, deixa a página sem PlayStation e nunca
é sobrescrito. A página diz qual dos três (`situacao`). Nada é apagado ao desconectar.
"""

import dataclasses
import json
import logging
import re
import threading
from pathlib import Path
from typing import Any, Callable

from kyron import shared
from kyron.conquistas.historico import _por_de_lado
from kyron.conquistas.saneamento import limpo, url_https
from kyron.playstation.api import _ACCOUNT_ID, _CONJUNTO, _NOME_MAXIMO, _TITLE_ID, Titulo
from kyron.utils.constantes import INSTANTE_MAXIMO
from kyron.utils.gravar_atomico import gravar_atomico, insistir
from kyron.utils.ler_json import ler_json
from kyron.utils.tempo_de_jogo import Item

VERSAO = 1
_CHAVE_PS = re.compile(r"ps:([0-9]{1,32}):([A-Za-z0-9_]{1,32})")
# O game_id do PC: letras, números, `_`, `-` e `.` (os das lojas e os `imported_N`).
_CHAVE_PC = re.compile(r"pc:[A-Za-z0-9_.-]{1,200}")

# Sincronização (thread de trabalho) e mesclagem (interface) mexem nos mesmos arquivos.
_LOCK = threading.Lock()
# O que houve com o arquivo: "" (em ordem), "danificado" (posto de lado, até fechar o app), "versao" ou "preso".
_situacao = ""


def _caminho() -> Path:
    return shared.app_dir / "playstation.json"


def _caminho_das_sessoes() -> Path:
    return shared.app_dir / "playstation_sessions.jsonl"


def _vazio() -> dict[str, Any]:
    return {"versao": VERSAO, "contas": {}, "titulos": {}, "mesclas": {}}


def _inteiro(valor: Any) -> int | None:
    """Um instante, uma duração ou uma contagem; além do teto, o Windows não converte a data e o Qt não mostra o número."""
    # `type is int`: um bool não é contagem nem instante.
    return valor if type(valor) is int and 0 <= valor < INSTANTE_MAXIMO else None


def _item_valido(chave: Any) -> bool:
    return isinstance(chave, str) and bool(_CHAVE_PS.fullmatch(chave) or _CHAVE_PC.fullmatch(chave))


def _titulo(bruto: Any) -> dict[str, Any] | None:
    """Um título gravado, validado como o da `api` (o arquivo pode ter sido editado); ``None`` se faltar o essencial."""
    if not isinstance(bruto, dict):
        return None
    nome = limpo(bruto.get("nome"), _NOME_MAXIMO)
    segundos = _inteiro(bruto.get("segundos"))
    if not nome or bruto.get("plataforma") not in ("ps4", "ps5") or segundos is None:
        return None
    return {
        "nome": nome,
        "plataforma": bruto["plataforma"],
        "imagem": url_https(bruto.get("imagem")),
        "vezes": _inteiro(bruto.get("vezes")) or 0,
        "primeira": _inteiro(bruto.get("primeira")),
        "ultima": _inteiro(bruto.get("ultima")),
        "segundos": segundos,
    }


def _leitura_dos_trofeus(bruto: Any) -> dict[str, Any] | None:
    """O que se sabia do título na última leitura dos troféus dele (``playstation/trofeus.py``)."""
    if not isinstance(bruto, dict) or _inteiro(bruto.get("conferido_em")) is None:
        return None
    conjunto = bruto.get("conjunto")
    if not isinstance(conjunto, str) or (conjunto and not _CONJUNTO.fullmatch(conjunto)):
        return None
    return {
        "ultima": _inteiro(bruto.get("ultima")),
        "conferido_em": bruto["conferido_em"],
        "conjunto": conjunto,
        "atualizado": _inteiro(bruto.get("atualizado")),
    }


def _limpar(bruto: dict) -> dict[str, Any]:
    """O arquivo lido sem as entradas que não servem (cada uma some sozinha, o resto fica)."""
    dados = _vazio()
    contas = bruto.get("contas")
    for conta, valor in (contas.items() if isinstance(contas, dict) else ()):
        if not _ACCOUNT_ID.fullmatch(conta) or not isinstance(valor, dict):
            continue
        totais, trofeus_ = valor.get("totais"), valor.get("trofeus")
        dados["contas"][conta] = {
            "nome": limpo(valor.get("nome"), 64),
            "totais": {
                title_id: total
                for title_id, total in (totais.items() if isinstance(totais, dict) else ())
                if _TITLE_ID.fullmatch(title_id) and _inteiro(total) is not None
            },
            "partida_pendente": valor.get("partida_pendente") is not False,
            "sincronizado_em": _inteiro(valor.get("sincronizado_em")) or 0,
            "trofeus": {
                title_id: leitura
                for title_id, bruta in (trofeus_.items() if isinstance(trofeus_, dict) else ())
                if _TITLE_ID.fullmatch(title_id) and (leitura := _leitura_dos_trofeus(bruta)) is not None
            },
        }
    titulos = bruto.get("titulos")
    for chave, valor in (titulos.items() if isinstance(titulos, dict) else ()):
        titulo = _titulo(valor)
        if titulo is not None and _CHAVE_PS.fullmatch(f"ps:{chave}"):
            dados["titulos"][chave] = titulo
    mesclas = bruto.get("mesclas")
    for item, alvo in (mesclas.items() if isinstance(mesclas, dict) else ()):
        if _item_valido(item) and (alvo == "solo" or _item_valido(alvo)) and alvo != item:
            dados["mesclas"][item] = alvo
    return dados


def _ler() -> dict[str, Any] | None:
    """O arquivo validado; vazio se não existe ou se estava danificado (foi posto de lado); ``None`` se preso ou de versão mais
    nova (quem grava desiste). Chamada sob a trava."""
    global _situacao
    try:
        bruto = ler_json(_caminho())
    except FileNotFoundError:
        if _situacao != "danificado":
            _situacao = ""
        return _vazio()
    except OSError as erro:
        return _fora("preso", type(erro).__name__)
    except (ValueError, RecursionError) as erro:
        motivo = type(erro).__name__
    else:
        versao = bruto.get("versao") if isinstance(bruto, dict) else None
        if type(versao) is int and versao == VERSAO:
            if _situacao != "danificado":
                _situacao = ""
            return _limpar(bruto)
        if type(versao) is int and versao > VERSAO:
            return _fora("versao", "de versão mais nova")
        motivo = "fora do formato"
    if not _por_de_lado(_caminho(), "playstation.json.corrompido"):
        return _fora("preso", motivo)
    _situacao = "danificado"
    logging.warning("playstation.json danificado (%s): a contagem do PlayStation recomeça", motivo)
    return _vazio()


def _fora(situacao_: str, motivo: str) -> None:
    global _situacao
    # O arquivo é lido a cada abertura da página: o log diz por quê uma vez só.
    if _situacao != situacao_:
        _situacao = situacao_
        logging.warning("playstation.json não lido (%s): o PlayStation fica de fora", motivo)


def situacao() -> str:
    """Por que os dados do PlayStation faltam ou recomeçaram: "danificado", "versao" ou "preso"; "" em ordem."""
    return _situacao


def _gravar(dados: dict[str, Any]) -> bool:
    try:
        gravar_atomico(_caminho(), json.dumps(dados, ensure_ascii=False, indent=1))
    except (OSError, ValueError):
        logging.exception("Não foi possível gravar playstation.json")
        return False
    return True


def _alterar(mudar: Callable[[dict[str, Any]], None]) -> dict[str, Any] | None:
    """Lê, aplica ``mudar`` e grava, sob a trava. Devolve o que ficou no arquivo, ou ``None`` se não gravou."""
    with _LOCK:
        dados = _ler()
        if dados is None:
            return None
        mudar(dados)
        return dados if _gravar(dados) else None


def _anotar_sessoes(linhas: list[str]) -> None:
    """Acrescenta as sessões ao jsonl (chamada sob a trava)."""
    caminho = _caminho_das_sessoes()
    try:
        # Sem quebra de linha final (append cortado, editor), a primeira linha colaria na última e as duas se perderiam.
        prefixo = ""
        try:
            with caminho.open("rb") as existente:
                existente.seek(0, 2)
                if existente.tell() > 0:
                    existente.seek(-1, 2)
                    if existente.read(1) != b"\n":
                        prefixo = "\n"
        except FileNotFoundError:
            pass
        with insistir(lambda: caminho.open("a", encoding="utf-8")) as arquivo:
            arquivo.write(prefixo + "".join(linha + "\n" for linha in linhas))
    except OSError:
        # O total já foi gravado: perder a sessão só deixa o tempo sem data, nunca o conta duas vezes.
        logging.exception("Não foi possível anotar as sessões do PlayStation")


def marcar_partida(conta: str, nome: str) -> bool:
    """A próxima sincronização dessa conta é ponto de partida (conexão ou reconexão). ``False`` se não gravou."""
    if not _ACCOUNT_ID.fullmatch(conta):
        return False

    def mudar(dados):
        anterior = dados["contas"].get(conta, {})
        dados["contas"][conta] = {
            "nome": nome[:64],
            "totais": anterior.get("totais", {}),
            "partida_pendente": True,
            "sincronizado_em": anterior.get("sincronizado_em", 0),
            "trofeus": anterior.get("trofeus", {}),
        }

    return _alterar(mudar) is not None


def registrar(conta: str, titulos: list[Titulo], agora: int) -> bool:
    """Grava os totais da sincronização; o quanto cada um cresceu desde a anterior vira sessão com fim em ``agora``.

    Devolve se gravou (``False``: conta inválida, arquivo ilegível ou falha de disco).
    """
    if not _ACCOUNT_ID.fullmatch(conta):
        return False
    with _LOCK:
        dados = _ler()
        if dados is None:
            return False
        registro = dados["contas"].setdefault(
            conta, {"nome": "", "totais": {}, "partida_pendente": True, "sincronizado_em": 0}
        )
        partida, anterior_em = registro["partida_pendente"], registro["sincronizado_em"]
        linhas = []
        aceitos = set()
        for titulo in titulos:
            if not _TITLE_ID.fullmatch(titulo.title_id):
                continue
            anterior = registro["totais"].get(titulo.title_id)
            if anterior is None:
                # Só o jogo estreado depois da última sincronização cresceu de zero; o que faltou nela (ou não diz quando
                # começou) traz tempo de antes, sem data.
                estreou = titulo.primeira is not None and titulo.primeira >= anterior_em
                anterior = 0 if estreou else titulo.segundos
            # A referência é o maior total já visto: o que cai (ou zera) numa resposta e volta na seguinte não é tempo jogado.
            if not partida and titulo.segundos > anterior:
                linhas.append(
                    json.dumps({"item": f"ps:{conta}:{titulo.title_id}", "end": int(agora), "seconds": titulo.segundos - anterior})
                )
            registro["totais"][titulo.title_id] = max(anterior, titulo.segundos)
            aceitos.add(titulo.title_id)
            gravado = dataclasses.asdict(titulo)
            del gravado["title_id"]
            dados["titulos"][f"{conta}:{titulo.title_id}"] = gravado
        # Uma resposta sem títulos (fora do formato, todos recusados) não é ponto de partida: a próxima boa seria toda sessão.
        if aceitos:
            registro["partida_pendente"] = False
        if partida and aceitos:
            # O título que faltou na partida volta com tempo de quando a conta estava desconectada: sem a referência antiga, entra sem data.
            registro["totais"] = {title_id: total for title_id, total in registro["totais"].items() if title_id in aceitos}
        registro["sincronizado_em"] = int(agora)
        # O total antes da sessão: se a gravação dele falhar, a próxima sincronização não conta a mesma diferença duas vezes.
        if not _gravar(dados):
            return False
        if linhas:
            _anotar_sessoes(linhas)
    return True


def _sessoes() -> dict[str, list[tuple[int, int]]]:
    try:
        texto = insistir(lambda: _caminho_das_sessoes().read_text(encoding="utf-8", errors="replace"))
    except FileNotFoundError:
        return {}
    except OSError:
        logging.exception("Não foi possível ler as sessões do PlayStation")
        return {}
    por_item: dict[str, list[tuple[int, int]]] = {}
    for linha in texto.splitlines():
        if not linha.strip():
            continue
        try:
            entrada = json.loads(linha)
            item, end, seconds = entrada["item"], entrada["end"], entrada["seconds"]
        except (ValueError, TypeError, KeyError, RecursionError):
            logging.debug("Linha ilegível nas sessões do PlayStation, ignorada")
            continue
        # Faixa como em `session_log`: fora dela, a tela de histórico e os períodos quebrariam.
        if (
            not isinstance(item, str)
            or not _CHAVE_PS.fullmatch(item)
            or _inteiro(end) is None
            or _inteiro(seconds) is None
            or seconds == 0
            or end - seconds < 172800
        ):
            logging.debug("Sessão do PlayStation fora do formato, ignorada")
            continue
        por_item.setdefault(item, []).append((end, seconds))
    return por_item


def itens() -> list[Item]:
    """Todos os títulos de todas as contas, com as sessões sintéticas. Gênero, desenvolvedora, ano e status são do ``Jogo`` da biblioteca."""
    with _LOCK:
        dados = _ler()
        if dados is None:
            return []
        sessoes = _sessoes()
    lista = []
    for chave, titulo in dados["titulos"].items():
        item = f"ps:{chave}"
        lista.append(
            Item(
                chave=item,
                nome=titulo["nome"],
                plataforma=titulo["plataforma"],
                total=titulo["segundos"],
                sessoes=sorted(sessoes.get(item, [])),
                vezes=titulo["vezes"],
                genero=None,
                desenvolvedora=None,
                ano=None,
                status="",
                primeira=titulo["primeira"],
                ultima=titulo["ultima"],
                imagem=titulo["imagem"],
                game_id=None,
            )
        )
    return lista


def titulos() -> list[Titulo]:
    """Os títulos guardados, de todas as contas (o mesmo título em duas contas vem duas vezes)."""
    with _LOCK:
        dados = _ler()
    return [Titulo(title_id=chave.split(":", 1)[1], **titulo) for chave, titulo in dados["titulos"].items()] if dados else []


def guardados() -> dict[str, Any] | None:
    """O arquivo inteiro, validado, numa leitura só; ``None`` se ilegível."""
    with _LOCK:
        return _ler()


def mesclas() -> dict[str, str]:
    """As mesclagens manuais: ``item -> outro item`` ou ``item -> "solo"``."""
    with _LOCK:
        dados = _ler()
    return dados["mesclas"] if dados is not None else {}


def mesclar(chaves: list[str], com: str) -> dict[str, Any] | None:
    """Junta os itens ao jogo de ``com`` (chaves ``pc:``/``ps:``, nunca nomes). Devolve como `_alterar`."""

    def mudar(dados):
        if _item_valido(com):
            dados["mesclas"].update({item: com for item in chaves if _item_valido(item) and item != com})

    return _alterar(mudar)


def separar(chaves: list[str]) -> dict[str, Any] | None:
    """Deixa cada item sozinho; quem tinha sido mesclado a ele volta à regra automática. Devolve como `_alterar`."""

    def mudar(dados):
        for item in filter(_item_valido, chaves):
            for outro, alvo in list(dados["mesclas"].items()):
                if alvo == item:
                    del dados["mesclas"][outro]
            dados["mesclas"][item] = "solo"

    return _alterar(mudar)


def trocar_id(antigo: str, novo: str) -> bool:
    """O jogo do PC mudou de id: as mesclagens dele o acompanham. ``False`` se não foi possível gravar.

    ``novo`` vazio: o jogo foi excluído, e as mesclagens dele saem."""
    de, para = f"pc:{antigo}", f"pc:{novo}"
    with _LOCK:
        dados = _ler()
        if dados is None:
            return False
        antes = dados["mesclas"]
        if de not in antes and de not in antes.values():
            return True
        depois: dict[str, str] = {}
        for item, alvo in antes.items():
            if not novo and de in (item, alvo):
                continue
            item, alvo = (para if chave == de else chave for chave in (item, alvo))
            # Uma escolha já feita para o id novo vale mais que a que chega.
            if item != alvo and (item not in depois or antes.get(item) == alvo):
                depois[item] = alvo
        dados["mesclas"] = depois
        return _gravar(dados)


def trofeus(conta: str) -> dict[str, dict[str, Any]]:
    """Por ``title_id``, o que se sabia na última leitura dos troféus: ``ultima`` (vez jogado), ``conferido_em``,
    ``conjunto`` ("" = sem troféus) e ``atualizado`` (o instante da Sony)."""
    with _LOCK:
        dados = _ler()
    return dados["contas"].get(conta, {}).get("trofeus", {}) if dados is not None else {}


def anotar_trofeus(conta: str, leituras: dict[str, dict[str, Any]]) -> None:
    """``leituras``: por ``title_id``, como em `trofeus`."""

    def mudar(dados):
        if conta in dados["contas"]:
            dados["contas"][conta].setdefault("trofeus", {}).update(leituras)

    _alterar(mudar)


def sincronizado_em(conta: str) -> int | None:
    """O instante da última sincronização gravada da conta; 0 se nunca; ``None`` se agora não dá para ler nem gravar."""
    with _LOCK:
        dados = _ler()
    return dados["contas"].get(conta, {}).get("sincronizado_em", 0) if dados is not None else None
