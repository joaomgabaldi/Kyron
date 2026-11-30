"""Todo texto visível do QML passa por `qsTr`: nenhum literal com letras fica solto."""

import re
from pathlib import Path

QML = Path(__file__).resolve().parent.parent / "kyron" / "qml"

# Linhas cujo literal é técnico, não texto de tela. Cada regra olha o trecho da linha ANTES do literal.
_EXCECOES = [
    # propriedades técnicas (identificadores, caminhos, fontes, estados, cores, curvas)
    re.compile(
        r"^\s*(objectName|id|source|icon\.name|icon\.source|state|name|font\.family|color|easing\.type|import)\s*:\s*$"
    ),
    re.compile(r"^\s*import\s"),
    re.compile(r"(===?|!==?)\s*$"),  # comparação com código interno: `=== "beaten"`
    re.compile(r"\bcase\s*$"),  # `case "beaten":`
    re.compile(r"(http|https|file:|qrc:|image://)"),  # URLs e esquemas
    re.compile(r"\b(console\.\w+|Qt\.rgba|Qt\.createComponent)\("),  # não aparece na tela
    re.compile(r"\b(on\w+|Keys\.\w+)\s*:"),  # nomes de sinal em atribuição
    re.compile(r"\bsequences\s*:\s*\[[^\]]*$"),  # atalhos de teclado
    re.compile(r"\b(papelAcessivel\s*:[^\"]*|objeto\s*:\s*)$"),  # códigos que os testes consultam
    re.compile(r"\b(path|ctx\.font)\s*[:=]\s*$"),  # traço de SVG e fonte do Canvas
    re.compile(r"\bsequence\s*:\s*$"),  # `sequence: "Alt+" + mnemonico`
    re.compile(r"(objectName|prefixoDosObjetos)\s*\+\s*$"),  # `objectName: x.objectName + "Limpar"`
    re.compile(r"fonte\w*\s*:|\.includes\("),  # nomes de fonte e flags de linha de comando
]
# Literais técnicos pela forma: código interno em minúscula inicial e sem espaço (`"plano"`, `"view-refresh"`, `"2d"`),
# letra solta, nome de arquivo, cor `#abc`, atalho `Alt+Left`, tag HTML. Texto de tela começa em maiúscula ou tem espaço.
_TECNICO = re.compile(
    r"^([a-z0-9_][A-Za-z0-9_-]*|\w|#[0-9a-fA-F]+|\S+\.(svg|png|qml|wav|jpg|ico|ttf)|[\w.]+://\S*"
    r"|(Alt|Ctrl|Shift)\+\w*|(</?\w+>)+|\\[nt])$"
)
_LITERAL = re.compile(r"\"((?:[^\"\\]|\\.)*)\"|'((?:[^'\\]|\\.)*)'")
_QSTR = re.compile(r"qsTr(Id)?\([^)]*$")


def _sem_comentarios(texto: str) -> str:
    """Troca comentários por espaços (preserva as linhas) sem tocar nos literais."""
    saida, i, n = [], 0, len(texto)
    while i < n:
        c = texto[i]
        if c in "\"'":
            j = i + 1
            while j < n and texto[j] != c and texto[j] != "\n":
                j += 2 if texto[j] == "\\" else 1
            saida.append(texto[i : j + 1])
            i = j + 1
        elif texto.startswith("//", i):
            j = texto.find("\n", i)
            j = n if j < 0 else j
            saida.append(" " * (j - i))
            i = j
        elif texto.startswith("/*", i):
            j = texto.find("*/", i)
            j = n if j < 0 else j + 2
            saida.append(re.sub(r"[^\n]", " ", texto[i:j]))
            i = j
        else:
            saida.append(c)
            i += 1
    return "".join(saida)


def _soltos(arquivo: Path) -> list[str]:
    achados = []
    linhas = _sem_comentarios(arquivo.read_text(encoding="utf-8")).splitlines()
    for numero, linha in enumerate(linhas, 1):
        for m in _LITERAL.finditer(linha):
            texto = m.group(1) if m.group(1) is not None else m.group(2)
            antes = linha[: m.start()]
            if not re.search(r"[^\W\d_]", texto) or _QSTR.search(antes) or _TECNICO.match(texto):
                continue
            if any(e.search(antes) for e in _EXCECOES):
                continue
            achados.append(f"{arquivo.relative_to(QML.parent.parent).as_posix()}:{numero}: {texto}")
    return achados


def test_nenhum_texto_fixo_no_qml():
    soltos = [s for a in sorted(QML.rglob("*.qml")) for s in _soltos(a)]
    assert not soltos, "Texto sem qsTr:\n" + "\n".join(soltos)
