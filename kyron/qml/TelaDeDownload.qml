import QtQuick

// Sem total conhecido (`progresso` negativo ou sem texto), a barra só pulsa.
Column {
    id: tela

    property real progresso: -1
    property string texto
    property string nomeDaBarra
    readonly property alias barra: barra

    width: 280
    spacing: 12

    Text {
        width: parent.width
        text: qsTr("Baixando…")
        textFormat: Text.PlainText
        horizontalAlignment: Text.AlignHCenter
        color: Tema.texto
        font { family: Tema.fonte; pixelSize: Tema.titulo3; weight: Tema.pesoTitulo3 }
    }
    BarraDeProgresso {
        id: barra
        objectName: tela.nomeDaBarra
        width: parent.width
        indeterminate: tela.progresso < 0 || tela.texto === ""
        value: Math.max(0, tela.progresso)
        corDaTrilha: Tema.mistura(0.15)
    }
    Text {
        width: parent.width
        text: tela.texto
        textFormat: Text.PlainText
        horizontalAlignment: Text.AlignHCenter
        color: Tema.textoSecundario
        font { family: Tema.fonte; pixelSize: Tema.corpo; features: ({ "tnum": 1 }) }
    }
}
