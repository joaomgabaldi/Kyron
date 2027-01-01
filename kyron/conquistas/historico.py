"""As conquistas desbloqueadas de cada jogo, guardadas pelo app.

Os arquivos dos emuladores não bastam: os da pasta do jogo somem com a desinstalação, e trocar o crack zera o arquivo. O app guarda o que leu pela regra do Hydra (`mergeUnlockedAchievementLists`): **só soma**. Conquista nova entra, a que some do arquivo fica, e a mesma com outra data fica com a mais antiga.

Um arquivo por jogo, `conquistas/<id>.json`, que acompanha o jogo como o resto dos dados por id (Jogos Zerados, troca de id, Excluir, ligação de zerado, backup). Guarda também a fonte das conquistas (`"fonte"`, como `"xbox:123"`, `"steam:570"` ou `"playstation:NPWR12345_00"`; ver `fontes.py`) e, nas fontes de conta (Xbox, Epic, EA, PlayStation), a conta (`"conta"`: XUID, `account_id` ou persona), pois o `xbox:<titleId>` não distingue duas contas. A regra de só somar vale para as desbloqueadas; fonte e conta podem trocar.

O que não pôde ser lido ou somado vai para o lado, com outro nome (`<id>.json.corrompido`, `<id>.json.pendente`), e nunca é substituído; os `.pendente` são somados na abertura seguinte (`juntar_pendentes`).

Arquivo inexistente marca "nunca varrido": a primeira varredura grava mesmo sem nada desbloqueado e não conta como conquista nova.
"""

import enum
import json
import logging
import math
import threading
import time
from pathlib import Path
from typing import Any, Iterable, NamedTuple, Optional

from kyron import shared
from kyron.conquistas.formatos import Desbloqueio
from kyron.utils.ler_json import ler_json
from kyron.utils.gravar_atomico import apagar_insistindo, gravar_atomico, trocar_insistindo

_trava = threading.Lock()
# Fontes cuja conta é guardada junto: as lojas com conta (`contas.lojas()`), a Ubisoft
# (a pasta da conta no `.spool`) e o PlayStation. "Primeira leitura" = fonte ou conta diferente da
# gravada. Sem importar `contas`, que fecharia um ciclo (um teste confere que batem).
_FONTES_COM_CONTA_GUARDADA = ("xbox:", "epic:", "ea:", "ubisoft:", "playstation:")


def caminho(game_id: str) -> Path:
    return shared.conquistas_dir / f"{game_id}.json"


class _Dados(NamedTuple):
    desbloqueadas: dict[str, int]
    fonte: Optional[str] = None
    conta: Optional[str] = None


def _texto_ou_none(valor: Any) -> Optional[str]:
    return valor if isinstance(valor, str) and valor.strip() else None


def _limpo(dados: Any) -> Optional[_Dados]:
    if not isinstance(dados, dict) or not isinstance(dados.get("desbloqueadas"), dict):
        return None
    desbloqueadas = {
        str(nome).upper(): int(quando)
        for nome, quando in dados["desbloqueadas"].items()
        if _data_valida(quando) and str(nome).strip()
    }
    return _Dados(desbloqueadas, _texto_ou_none(dados.get("fonte")), _texto_ou_none(dados.get("conta")))


def _data_valida(quando: Any) -> bool:
    if isinstance(quando, bool) or not isinstance(quando, (int, float)):
        return False
    if isinstance(quando, float) and not math.isfinite(quando):
        return False
    return -(2**63) <= quando < 2**63


class _Estado(enum.Enum):
    OK = enum.auto()
    # Existe e o conteúdo não presta (JSON inválido, formato errado): vai para o `.corrompido`.
    ILEGIVEL = enum.auto()
    # Existe, mas não deu para abrir agora (antivírus, indexador, disco): o
    # conteúdo pode estar perfeito, então nada é gravado nem renomeado.
    INDISPONIVEL = enum.auto()


def _ler_estado(game_id: str) -> tuple[Optional[_Dados], _Estado]:
    """``(dados, estado)``, com ``dados`` sendo ``(desbloqueadas, fonte, conta)``.

    Sem arquivo: ``(None, OK)``, o jogo nunca foi varrido.
    """
    try:
        dados = ler_json(caminho(game_id))
    except FileNotFoundError:
        return None, _Estado.OK
    except OSError as erro:
        logging.warning("Conquistas guardadas indisponíveis (%s): %s", caminho(game_id).name, erro)
        return None, _Estado.INDISPONIVEL
    except (ValueError, RecursionError, OverflowError) as erro:
        logging.warning("Conquistas guardadas ilegíveis (%s): %s", caminho(game_id).name, erro)
        return None, _Estado.ILEGIVEL
    limpo = _limpo(dados)
    if limpo is None:
        logging.warning(
            "Conquistas guardadas ilegíveis (%s): formato inesperado", caminho(game_id).name
        )
        return None, _Estado.ILEGIVEL
    return limpo, _Estado.OK


def ler(game_id: str) -> Optional[dict[str, int]]:
    dados = _ler_estado(game_id)[0]
    return dados.desbloqueadas if dados else None


def fonte(game_id: str) -> Optional[str]:
    dados = _ler_estado(game_id)[0]
    return dados.fonte if dados else None


def conta(game_id: str) -> Optional[str]:
    dados = _ler_estado(game_id)[0]
    return dados.conta if dados else None


def contem(game_id: str, lidos: Iterable[Desbloqueio]) -> bool:
    """Se tudo o que foi lido já está guardado (o histórico só soma); jogo nunca varrido: só vale para uma leitura vazia."""
    guardado = ler(game_id)
    if guardado is None:
        return not any(True for _lido in lidos)
    return all(d.nome.strip().upper() in guardado for d in lidos)


def _por_de_lado(origem: Path, destino: str) -> bool:
    """Renomeia ``origem`` para ``destino``, ao lado dela; com o nome já tomado, acrescenta a hora: o que está à parte nunca é substituído. False (logado) se não deu."""
    livre = origem.with_name(destino)
    tentativa = 0
    while livre.exists():
        tentativa += 1
        livre = origem.with_name(f"{destino}-{time.strftime('%Y%m%d-%H%M%S')}-{tentativa}")
    try:
        trocar_insistindo(origem, livre)
    except OSError as erro:
        logging.warning("%s não guardado à parte: %s", origem.name, erro)
        return False
    logging.warning("%s guardado à parte em %s", origem.name, livre.name)
    return True


def _guardar_ilegivel(game_id: str) -> bool:
    """Põe de lado o arquivo ilegível, para não ser sobrescrito. False se não deu."""
    return _por_de_lado(caminho(game_id), f"{caminho(game_id).name}.corrompido")


def fundir(
    atual: dict[str, int], novos: Iterable[Desbloqueio]
) -> tuple[dict[str, int], list[str]]:
    resultado = dict(atual)
    entraram: list[str] = []
    for desbloqueio in novos:
        nome = desbloqueio.nome.strip().upper()
        if not nome:
            continue
        quando = max(int(desbloqueio.quando), 0)
        if nome not in resultado:
            resultado[nome] = quando
            entraram.append(nome)
        elif quando and (not resultado[nome] or quando < resultado[nome]):
            resultado[nome] = quando
    return resultado, entraram


def _gravar(
    game_id: str,
    desbloqueadas: dict[str, int],
    fonte: Optional[str] = None,
    conta: Optional[str] = None,
) -> None:
    conteudo: dict[str, Any] = {"desbloqueadas": desbloqueadas}
    if fonte is not None:
        conteudo["fonte"] = fonte
        if conta is not None:
            conteudo["conta"] = conta
    gravar_atomico(caminho(game_id), json.dumps(conteudo, ensure_ascii=False, sort_keys=True))


def registrar(
    game_id: str,
    novos: Iterable[Desbloqueio],
    fonte: Optional[str] = None,
    conta: Optional[str] = None,
) -> tuple[list[str], bool]:
    """Funde ``novos`` no que está guardado e grava; devolve ``(as que entraram agora, se era a primeira vez)``.

    Com ``fonte``, grava também de onde vêm as conquistas (mesmo sem nada novo) e, só para as fontes de loja com conta, a Ubisoft e o PlayStation, a ``conta``; sem fonte, a guardada (e a conta dela) fica.
    """
    with _trava:
        dados, estado = _ler_estado(game_id)
        if estado is _Estado.INDISPONIVEL:
            # Não é a primeira vez nem arquivo ruim: quem chama tenta de novo depois.
            return [], False
        if estado is _Estado.ILEGIVEL and not _guardar_ilegivel(game_id):
            return [], False
        atual, fonte_atual, conta_atual = dados if dados else (None, None, None)
        primeira = atual is None
        if fonte is None:
            fonte_final, conta_final = fonte_atual, conta_atual
        else:
            fonte_final = fonte
            conta_final = conta if fonte.startswith(_FONTES_COM_CONTA_GUARDADA) else None
        resultado, entraram = fundir(atual or {}, novos)
        if (
            primeira
            or resultado != atual
            or fonte_final != fonte_atual
            or conta_final != conta_atual
        ):
            try:
                _gravar(game_id, resultado, fonte_final, conta_final)
            except (OSError, ValueError) as erro:
                logging.warning("Conquistas de %s não gravadas: %s", game_id, erro)
                # O aviso de "conquista nova" não anuncia o que não foi guardado.
                return [], primeira
        return entraram, primeira


def esquecer_fonte(game_id: str) -> None:
    """Tira do arquivo a fonte gravada, sem mexer nas desbloqueadas. Não cria arquivo e não levanta: ausente, ilegível ou indisponível fica como está."""
    with _trava:
        dados, estado = _ler_estado(game_id)
        if estado is not _Estado.OK or not dados or dados.fonte is None:
            return
        try:
            _gravar(game_id, dados.desbloqueadas, None, None)
        except OSError as erro:
            logging.warning("Fonte das conquistas de %s não esquecida: %s", game_id, erro)


def _deixar_pendente(de_id: str, para_id: str) -> None:
    """`<de>.json` vira `<para>.json.pendente`: o Excluir da origem não o alcança, e `juntar_pendentes` o funde no destino."""
    _por_de_lado(caminho(de_id), f"{caminho(para_id).name}.pendente")


def transferir(de_id: str, para_id: str) -> bool:
    """Funde o que ``de_id`` tem no que ``para_id`` tem (ligação de zerado).

    True: a fusão foi gravada, ou não havia o que transferir. False: não deu para gravar; como quem chama exclui a origem logo depois (o Excluir apaga `<de>.json`), a origem já saiu do caminho (vira `<para>.json.pendente`) e é fundida na próxima abertura.
    """
    with _trava:
        return _transferir(de_id, para_id)


def _transferir(de_id: str, para_id: str) -> bool:
    """`transferir`, com `_trava` já tomada."""
    dados_da_origem, estado_da_origem = _ler_estado(de_id)
    if estado_da_origem is _Estado.ILEGIVEL:
        # À parte antes do Excluir, para o que não deu para ler não ir embora junto.
        logging.warning("Conquistas de %s ilegíveis: nada a transferir", de_id)
        return _guardar_ilegivel(de_id)
    if estado_da_origem is _Estado.INDISPONIVEL:
        # O conteúdo pode estar bom: sem `.corrompido`, só fica à parte.
        logging.warning("Conquistas de %s indisponíveis: nada a transferir", de_id)
        _deixar_pendente(de_id, para_id)
        return False
    if dados_da_origem is None or not dados_da_origem.desbloqueadas or _juntar(dados_da_origem, para_id):
        return True
    _deixar_pendente(de_id, para_id)
    return False


def _juntar(dados: _Dados, para_id: str) -> bool:
    """Soma ``dados`` ao que ``para_id`` tem, com `_trava` já tomada; a fonte e a conta do destino, se houver, ficam. False se não deu para ler ou gravar o destino."""
    do_destino, estado = _ler_estado(para_id)
    if estado is _Estado.INDISPONIVEL or (estado is _Estado.ILEGIVEL and not _guardar_ilegivel(para_id)):
        return False
    atual = do_destino or _Dados({})
    dona = atual if atual.fonte else dados
    resultado, _entraram = fundir(
        atual.desbloqueadas, [Desbloqueio(nome, quando) for nome, quando in dados.desbloqueadas.items()]
    )
    try:
        _gravar(para_id, resultado, dona.fonte, dona.conta)
    except (OSError, ValueError) as erro:
        logging.warning("Conquistas não somadas às de %s: %s", para_id, erro)
        return False
    return True


def mover(de_id: str, para_id: str) -> None:
    """O jogo trocou de id. Se o id novo já tem conquistas, as duas se somam."""
    with _trava:
        origem, destino = caminho(de_id), caminho(para_id)
        try:
            if not origem.exists():
                return
            if not destino.exists():
                trocar_insistindo(origem, destino)
            elif _transferir(de_id, para_id):
                apagar_insistindo(origem)
        except OSError as erro:
            logging.warning("Conquistas de %s não movidas para %s: %s", de_id, para_id, erro)


def _pendentes(game_id: str) -> list[Path]:
    prefixo = f"{caminho(game_id).name}.pendente"
    return [arquivo for arquivo in shared.conquistas_dir.glob("*.json.pendente*") if arquivo.name.startswith(prefixo)]


def juntar_pendentes() -> None:
    """Funde nos jogos o que `transferir` deixou à parte. Roda numa thread, na abertura, e não levanta; o que ainda não der fica para a próxima."""
    try:
        ids = sorted({arquivo.name.split(".json.pendente")[0] for arquivo in shared.conquistas_dir.glob("*.json.pendente*")})
    except OSError as erro:
        logging.warning("Conquistas à parte não procuradas: %s", erro)
        return
    for game_id in ids:
        with _trava:
            for arquivo in _pendentes(game_id):
                try:
                    dados = _limpo(ler_json(arquivo))
                except (OSError, ValueError, RecursionError, OverflowError) as erro:
                    logging.warning("%s continua à parte: %s", arquivo.name, type(erro).__name__)
                    continue
                if dados is not None and _juntar(dados, game_id):
                    try:
                        apagar_insistindo(arquivo)
                    except OSError as erro:
                        # Fundir de novo na próxima abertura não muda nada.
                        logging.warning("%s não apagado: %s", arquivo.name, erro)


def apagar(game_id: str) -> None:
    with _trava:
        try:
            for arquivo in (caminho(game_id), *_pendentes(game_id)):
                apagar_insistindo(arquivo)
        except OSError as erro:
            logging.warning("Conquistas de %s não apagadas: %s", game_id, erro)
