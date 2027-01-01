"""Saneadores do que vem de fora: da rede das lojas, dos arquivos de outros programas e dos tokens de login."""

import calendar
import datetime
import math
import re
import time
import unicodedata
from pathlib import Path
from typing import Any

# Um título ou uma descrição de conquista não passa disto na tela.
TEXTO_MAXIMO = 300
_CHAVE_MAXIMA = 300
_URL_MAXIMA = 2048
_UMA_HORA = 3600
_FORA_DO_LOG = re.compile(r"[^A-Za-z0-9_.:-]")


def numero_finito(valor: Any) -> bool:
    """Número (não booleano) que cabe num float: um inteiro de 400 dígitos faz
    ``math.isfinite`` levantar ``OverflowError``."""
    if isinstance(valor, bool) or not isinstance(valor, (int, float)):
        return False
    try:
        return math.isfinite(valor)
    except OverflowError:
        return False


def segundos_iso(texto: Any) -> int:
    """``2026-08-06T01:15:55.7870000Z`` em segundos Unix; 0 quando não vale."""
    if not isinstance(texto, str):
        return 0
    try:
        momento = datetime.datetime.strptime(texto[:19], "%Y-%m-%dT%H:%M:%S")
        # As lojas usam o ano 1 para "nunca"; nada anterior a 1971 é uma data real.
        if momento.year < 1971:
            return 0
        segundos = calendar.timegm(momento.timetuple())
    except (ValueError, OverflowError, OSError):
        return 0
    return segundos if 0 <= segundos < 2**63 else 0


def vence_em(segundos: Any, padrao: float = _UMA_HORA) -> float:
    """O instante em que vence um token de ``segundos`` de vida (número ou texto); na dúvida, ``padrao``.

    Pela duração, nunca pela data da loja: com o relógio do PC errado, a data daria um token sempre vencido."""
    try:
        duracao = float(segundos)
    except (TypeError, ValueError, OverflowError):
        duracao = padrao
    if not math.isfinite(duracao) or duracao <= 0:
        duracao = padrao
    return time.time() + duracao


def codifica(texto: str) -> bool:
    """Se o texto grava em UTF-8: `json.loads` aceita `"\\ud800"`, que não grava."""
    try:
        texto.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def chave_valida(valor: Any) -> bool:
    """Se o nome interno de uma conquista serve de chave do histórico: um que não grava derrubaria as outras."""
    return isinstance(valor, str) and bool(valor.strip()) and len(valor) <= _CHAVE_MAXIMA and codifica(valor)


def _invisivel(caractere: str) -> bool:
    """Controle (Cc) ou formatação, como os de direção do texto (Cf)."""
    return unicodedata.category(caractere) in ("Cc", "Cf")


def limpo(valor: Any, maximo: int = TEXTO_MAXIMO) -> str:
    """O texto numa linha, sem caractere invisível, com teto e sem surrogate solto (vira `?`); ``""`` se não for texto."""
    if not isinstance(valor, str):
        return ""
    # Os espaços e as quebras primeiro: tiradas como "controle", as quebras colariam as palavras.
    visivel = "".join(caractere for caractere in " ".join(valor.split()) if not _invisivel(caractere)).strip()
    return visivel.encode("utf-8", "replace").decode("utf-8")[:maximo]


def url_https(valor: Any) -> str:
    """A URL, se for https, com teto, sem espaço nem caractere invisível; senão ``""``."""
    if (
        isinstance(valor, str)
        and len(valor) <= _URL_MAXIMA
        and valor.startswith("https://")
        and codifica(valor)
        and not any(caractere.isspace() or _invisivel(caractere) for caractere in valor)
    ):
        return valor
    return ""


def no_log(valor: Any) -> str:
    """Um valor da loja pronto para o log: sem quebra de linha nem caractere estranho, com teto."""
    return _FORA_DO_LOG.sub("?", str(valor)[:120])


def ler_com_teto(caminho: Path, teto: int) -> bytes:
    """O arquivo de outro programa, que pode ser enorme ou adulterado. Levanta ``OSError``, ou ``ValueError`` acima do ``teto``."""
    with open(caminho, "rb") as arquivo:
        dados = arquivo.read(teto + 1)
    if len(dados) > teto:
        raise ValueError("arquivo grande demais")
    return dados
