"""Atualiza (ou confere) os arquivos de tradução e, com --compilar, gera os `.qm`.

    python tools/atualizar_traducoes.py [--conferir] [--compilar [--saida PASTA]]

Python: varre `kyron/**/*.py` com `ast` (o `lupdate` não enxerga `_()`), pega o primeiro argumento literal de `_(...)`
e os dois de `ngettext(...)` e grava `kyron/i18n/kyron_py_<idioma>.ts`, no contexto `kyron`.
QML: `lupdate` em `kyron/qml`. O `-target-language` é obrigatório: sem ele o plural do inglês sai errado.
"""

import argparse
import ast
import os
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
PACOTE = RAIZ / "kyron"
I18N = PACOTE / "i18n"
CONTEXTO = "kyron"


def _idiomas() -> list[str]:
    sys.path.insert(0, str(RAIZ))
    from kyron.idioma import IDIOMAS  # noqa: PLC0415

    return [i for i in IDIOMAS if i != "pt-BR"]


def _ferramenta(nome: str) -> str:
    import PySide6  # noqa: PLC0415

    return str(Path(PySide6.__file__).parent / f"{nome}.exe")


def extrair() -> list[tuple[str, str | None]]:
    """(singular, plural|None) de cada texto, na ordem (arquivo, linha), sem repetir."""
    achados: dict[tuple[str, str | None], None] = {}
    for arquivo in sorted(PACOTE.rglob("*.py")):
        arvore = ast.parse(arquivo.read_text(encoding="utf-8"))
        chamadas = sorted(
            (n for n in ast.walk(arvore) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)),
            key=lambda n: (n.lineno, n.col_offset),
        )
        for no in chamadas:
            args = [a.value if isinstance(a, ast.Constant) and isinstance(a.value, str) else None for a in no.args]
            if no.func.id in ("_", "N_") and args and args[0] is not None:
                achados[(args[0], None)] = None
            elif no.func.id == "ngettext" and len(args) >= 2 and args[0] is not None and args[1] is not None:
                achados[(args[0], args[1])] = None
    return list(achados)


def _traducoes_existentes(ts: Path) -> dict[str, list[str]]:
    if not ts.exists():
        return {}
    existentes = {}
    for msg in ET.parse(ts).getroot().iter("message"):
        trad = msg.find("translation")
        if trad.get("type") == "unfinished":
            continue
        formas = [f.text or "" for f in trad.iter("numerusform")] or [trad.text or ""]
        existentes[msg.findtext("source")] = formas
    return existentes


def _ts_python(idioma: str) -> str:
    existentes = _traducoes_existentes(I18N / f"kyron_py_{idioma}.ts")
    raiz = ET.Element("TS", version="2.1", language=idioma)
    ctx = ET.SubElement(raiz, "context")
    ET.SubElement(ctx, "name").text = CONTEXTO
    for singular, plural in extrair():
        msg = ET.SubElement(ctx, "message", **({"numerus": "yes"} if plural else {}))
        ET.SubElement(msg, "source").text = singular
        formas = existentes.get(singular)
        if plural:
            trad = ET.SubElement(msg, "translation", **({} if formas else {"type": "unfinished"}))
            for forma in formas or ["", ""]:
                ET.SubElement(trad, "numerusform").text = forma
        else:
            trad = ET.SubElement(msg, "translation", **({} if formas else {"type": "unfinished"}))
            trad.text = formas[0] if formas else None
    ET.indent(raiz, space="    ")
    corpo = ET.tostring(raiz, encoding="unicode")
    return '<?xml version="1.0" encoding="utf-8"?>\n<!DOCTYPE TS>\n' + corpo + "\n"


def _rodar(comando: list[str]) -> None:
    """Roda a ferramenta do Qt; se falhar, mostra a saída dela (o CalledProcessError sozinho não a traz)."""
    try:
        subprocess.run(comando, check=True, capture_output=True, text=True)
    except subprocess.CalledProcessError as erro:
        sys.stderr.write(f"{erro.stdout or ''}{erro.stderr or ''}")
        raise


def _lupdate(idioma: str, ts: Path) -> None:
    _rodar(
        [_ferramenta("lupdate"), str(PACOTE / "qml"), "-extensions", "qml", "-target-language", idioma,
         "-no-obsolete", "-locations", "none", "-ts", str(ts)]
    )


def _qml_gerado(idioma: str) -> str:
    # Um por processo: dois ao mesmo tempo no mesmo arquivo apagariam as traduções.
    temporario = I18N / f"_conferir_qml_{idioma}_{os.getpid()}.ts"
    existente = I18N / f"kyron_qml_{idioma}.ts"
    if existente.exists():
        shutil.copy2(existente, temporario)
    try:
        _lupdate(idioma, temporario)
        return temporario.read_text(encoding="utf-8")
    finally:
        temporario.unlink(missing_ok=True)


def compilar(idioma: str, saida: Path) -> None:
    saida.mkdir(parents=True, exist_ok=True)
    _rodar(
        [_ferramenta("lrelease"), str(I18N / f"kyron_py_{idioma}.ts"), str(I18N / f"kyron_qml_{idioma}.ts"),
         "-qm", str(saida / f"kyron_{idioma}.qm")]
    )


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--conferir", action="store_true")
    ap.add_argument("--compilar", action="store_true")
    ap.add_argument("--saida", type=Path, default=I18N)
    args = ap.parse_args()
    I18N.mkdir(exist_ok=True)
    desatualizados = []
    for idioma in _idiomas():
        py = _ts_python(idioma)
        qml = _qml_gerado(idioma)
        for nome, novo in ((f"kyron_py_{idioma}.ts", py), (f"kyron_qml_{idioma}.ts", qml)):
            destino = I18N / nome
            atual = destino.read_text(encoding="utf-8") if destino.exists() else None
            if atual == novo:
                continue
            if args.conferir:
                desatualizados.append(nome)
            else:
                destino.write_text(novo, encoding="utf-8", newline="\n")
    if args.conferir and desatualizados:
        print("Traduções desatualizadas (rode tools/atualizar_traducoes.py): " + ", ".join(desatualizados))
        return 1
    if args.compilar:
        for idioma in _idiomas():
            compilar(idioma, args.saida)
    return 0


if __name__ == "__main__":
    sys.exit(main())
