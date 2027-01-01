# idioma.py
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""Decide o idioma da interface e carrega a tradução (`kyron_<idioma>.qm`)."""

import builtins
import logging
import os
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QDate, QLocale, QTime, QTranslator

IDIOMAS: tuple[str, ...] = ("pt-BR", "en")

_atual = "pt-BR"
_tradutor: QTranslator | None = None


def resolver(preferencia: str, idiomas_do_windows: list[str]) -> str:
    """A preferência válida vence; senão o primeiro idioma do Windows (pt* → pt-BR); o resto é inglês."""
    if preferencia in IDIOMAS:
        return preferencia
    if idiomas_do_windows and idiomas_do_windows[0].lower().startswith("pt"):
        return "pt-BR"
    return "en"


def _instalar(tradutor: QTranslator | None) -> None:
    if tradutor is None:
        builtins._ = lambda message: message  # type: ignore[attr-defined]
        builtins.ngettext = lambda singular, plural, n: singular if n == 1 else plural  # type: ignore[attr-defined]
        return
    builtins._ = lambda message: tradutor.translate("kyron", message) or message  # type: ignore[attr-defined]
    builtins.ngettext = lambda singular, plural, n: (  # type: ignore[attr-defined]
        tradutor.translate("kyron", singular, "", n) or (singular if n == 1 else plural)
    )


def ativar(pasta_i18n: Path | None = None) -> str:
    """Escolhe o idioma, carrega o .qm e instala `_`/`ngettext`; devolve o idioma ativo."""
    global _atual, _tradutor  # noqa: PLW0603
    _atual, _tradutor = "pt-BR", None
    _instalar(None)  # antes de ler o schema: o que importar `_` na importação já o encontra
    escolhido = os.environ.get("KYRON_IDIOMA", "")
    if escolhido not in IDIOMAS:
        from kyron import shared  # noqa: PLC0415

        try:
            preferencia = shared.schema.get_string("idioma-do-app")
        except Exception:  # noqa: BLE001
            preferencia = ""
        escolhido = resolver(preferencia, list(QLocale.system().uiLanguages()))
    if escolhido == "pt-BR":
        return _atual
    pasta = pasta_i18n or Path(__file__).parent / "i18n"
    arquivo = pasta / f"kyron_{escolhido}.qm"
    tradutor = QTranslator()
    if not tradutor.load(str(arquivo)):
        logging.warning("Tradução %s não carregou; a interface fica em português", arquivo)
        return _atual
    _atual, _tradutor = escolhido, tradutor
    _instalar(tradutor)
    return _atual


def atual() -> str:
    return _atual


def tradutor() -> QTranslator | None:
    return _tradutor


def qlocale() -> QLocale:
    return QLocale("pt_BR" if _atual == "pt-BR" else "en_US")


def data_curta(quando: datetime) -> str:
    """"29/11/2026" em português, "11/29/2026" em inglês."""
    formato = "dd/MM/yyyy" if _atual == "pt-BR" else "MM/dd/yyyy"
    return qlocale().toString(QDate(quando.year, quando.month, quando.day), formato)


def hora(quando: datetime) -> str:
    """"15:45" em português, "3:45 PM" em inglês (espaço comum, não o espaço fino do Qt novo)."""
    formato = "HH:mm" if _atual == "pt-BR" else "h:mm AP"
    return qlocale().toString(QTime(quando.hour, quando.minute), formato)


def nome_do_dia(dia_da_semana: int) -> str:
    """0 = segunda; o nome por extenso no idioma ativo."""
    return qlocale().dayName(dia_da_semana + 1)


def nome_do_mes(mes: int) -> str:
    """1 = janeiro; o nome por extenso no idioma ativo."""
    return qlocale().standaloneMonthName(mes)


def nome_curto_do_dia(dia_da_semana: int) -> str:
    """0 = segunda; "seg." / "Mon"."""
    return qlocale().dayName(dia_da_semana + 1, QLocale.FormatType.ShortFormat)


def nome_curto_do_mes(mes: int) -> str:
    """1 = janeiro; "jan." / "Jan"."""
    return qlocale().standaloneMonthName(mes, QLocale.FormatType.ShortFormat)


def primeiro_dia_da_semana() -> int:
    """1 = segunda … 7 = domingo. Segunda em português (o Qt diz domingo para pt_BR), domingo em inglês."""
    return 1 if _atual == "pt-BR" else 7


def decimal(valor: float, casas: int = 1) -> str:
    """O número com ``casas`` decimais, com o separador do idioma e sem separador de milhar ("1234,5" / "1234.5")."""
    local = qlocale()
    local.setNumberOptions(QLocale.NumberOption.OmitGroupSeparator)
    return local.toString(float(valor), "f", casas)


_LOJAS = {
    "steam": ("brazilian", "english"),
    "ea": ("pt-BR", "en-US"),
    "ea_lang": ("pt_BR", "en_US"),
    "epic": ("pt-BR", "en-US"),
    "xbox": ("pt-BR, pt;q=0.9, en-US;q=0.8", "en-US, en;q=0.9"),
    "playstation": ("pt-BR", "en-US"),
}


def para_loja(loja: str) -> str:
    """O código de idioma que a loja espera (`loja` em steam, ea, ea_lang, epic, xbox, playstation), lido na hora do pedido."""
    pt, en = _LOJAS[loja]
    return pt if _atual == "pt-BR" else en


def preferidos_ubisoft() -> tuple[str, ...]:
    return ("pt-br", "en-us") if _atual == "pt-BR" else ("en-us",)


def preferidos_steam() -> tuple[str, ...]:
    return ("brazilian", "portuguese", "english") if _atual == "pt-BR" else ("english",)


def sufixo_do_cache() -> str:
    """"" em português (o nome de arquivo de sempre), ".en" em inglês: o cache de um idioma nunca vale no outro."""
    return "" if _atual == "pt-BR" else f".{_atual}"
