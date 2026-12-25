import QtQuick

// O tempo do período em barras (por dia, mês ou ano), PC embaixo e PlayStation em cima, crescendo com o `progresso` da
// página. Só desenha: as barras vêm prontas do `tempoDeJogo.grafico`.
Item {
    id: grafico
    objectName: "graficoDoTempoDeJogo"

    property var barras: []
    property real progresso: 1
    readonly property var maiorBarra: barras.reduce((m, b) => m === null || b.pc + b.ps > m.pc + m.ps ? b : m, null)
    readonly property real maior: maiorBarra ? Math.max(1, maiorBarra.pc + maiorBarra.ps) : 1
    readonly property bool comPlaystation: barras.some(b => b.ps > 0)
    readonly property real alturaUtil: height - 22 - 24
    readonly property real fatia: barras.length > 0 ? width / barras.length : width
    // Um rótulo a cada tantos, para não se encostarem (os 31 dias do mês).
    readonly property int passoDosRotulos: Math.max(1, Math.ceil(30 / Math.max(1, fatia)))
    property int sobre: -1

    implicitHeight: 220
    Accessible.role: Accessible.Graphic
    Accessible.name: qsTr("Tempo de jogo ao longo do período")

    // A escala: a linha na altura da maior barra, com o tempo dela.
    Text {
        objectName: "maiorDoGrafico"
        height: 16
        text: grafico.maiorBarra ? grafico.maiorBarra.texto : ""
        textFormat: Text.PlainText
        color: Tema.textoSecundario
        font { family: Tema.fonte; pixelSize: Tema.legenda }
    }
    Rectangle {
        y: 24
        width: grafico.width
        height: 1
        color: Tema.contorno
    }

    Row {
        id: legenda
        anchors.right: parent.right
        spacing: 14
        height: 16
        visible: grafico.comPlaystation
        Repeater {
            model: [{ cor: Tema.barraDoPc, nome: qsTr("PC") }, { cor: Tema.barraDaPlaystation, nome: qsTr("PlayStation") }]
            Row {
                required property var modelData
                spacing: 6
                Rectangle { anchors.verticalCenter: parent.verticalCenter; width: 10; height: 10; radius: 3; color: modelData.cor }
                Text {
                    text: modelData.nome
                    textFormat: Text.PlainText
                    color: Tema.textoSecundario
                    font { family: Tema.fonte; pixelSize: Tema.legenda }
                }
            }
        }
    }

    Repeater {
        model: grafico.barras
        Item {
            id: fatia
            required property var modelData
            required property int index
            readonly property real escala: grafico.alturaUtil / grafico.maior * Math.max(0, grafico.progresso)
            x: index * grafico.fatia
            y: legenda.height
            width: grafico.fatia
            height: grafico.height - legenda.height

            Rectangle {
                anchors.fill: parent
                anchors.bottomMargin: 22
                radius: 4
                color: grafico.sobre === fatia.index ? Tema.linhaSobre : "transparent"
            }
            Rectangle {
                id: pc
                anchors { horizontalCenter: parent.horizontalCenter; bottom: parent.bottom; bottomMargin: 22 }
                width: Math.max(2, Math.min(28, grafico.fatia * 0.62))
                // Na mola a barra passa do alvo, nunca da linha da escala.
                height: Math.min(grafico.alturaUtil, fatia.modelData.pc * fatia.escala)
                topLeftRadius: fatia.modelData.ps > 0 ? 0 : Math.min(3, height)
                topRightRadius: topLeftRadius
                color: Tema.barraDoPc
            }
            Rectangle {
                anchors { horizontalCenter: parent.horizontalCenter; bottom: pc.top }
                width: pc.width
                height: Math.min(grafico.alturaUtil - pc.height, fatia.modelData.ps * fatia.escala)
                topLeftRadius: Math.min(3, height)
                topRightRadius: topLeftRadius
                color: Tema.barraDaPlaystation
            }
            Text {
                anchors { horizontalCenter: parent.horizontalCenter; bottom: parent.bottom }
                height: 16
                visible: fatia.index % grafico.passoDosRotulos === 0
                text: fatia.modelData.rotulo
                textFormat: Text.PlainText
                color: Tema.textoSecundario
                font { family: Tema.fonte; pixelSize: Tema.legenda }
            }
        }
    }

    MouseArea {
        id: area
        anchors.fill: parent
        hoverEnabled: true
        acceptedButtons: Qt.NoButton
        onPositionChanged: mouse => grafico.sobre = grafico.barras.length > 0 ? Math.min(grafico.barras.length - 1, Math.floor(mouse.x / grafico.fatia)) : -1
        onExited: grafico.sobre = -1
    }

    Dica {
        x: Math.min(grafico.width - width, Math.max(0, area.mouseX + 12))
        y: area.mouseY + 16
        ativa: grafico.sobre >= 0 && grafico.sobre < grafico.barras.length
        texto: ativa ? qsTr("%1: %2").arg(grafico.barras[grafico.sobre].rotulo).arg(grafico.barras[grafico.sobre].texto) : ""
    }
}
