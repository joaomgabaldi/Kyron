import QtQuick

// O título centrado da barra da janela e do cabeçalho dos diálogos. `aEsquerda` e `aDireita`: quanto os botões de cada lado
// ocupam; o título corta antes de encostar neles, sem sair do centro.
Text {
    property real aEsquerda: 0
    property real aDireita: 0

    anchors { centerIn: parent; verticalCenterOffset: -1.5 }
    width: Math.min(implicitWidth, Math.max(0, parent.width - 2 * Math.max(aEsquerda, aDireita)))
    elide: Text.ElideRight
    textFormat: Text.PlainText
    color: Tema.texto
    font { family: Tema.fonte; pixelSize: Tema.corpo; weight: Tema.pesoForte }
    Accessible.role: Accessible.Heading
    Accessible.name: text
}
