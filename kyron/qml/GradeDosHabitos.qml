import QtQuick

// Hábitos: dia da semana × hora, cada célula mais clara quanto mais tempo; acende com o `progresso` da página. Só desenha:
// a grade vem pronta do `tempoDeJogo.habitos`.
Item {
    id: grade
    objectName: "gradeDosHabitos"

    property var habitos: ({})
    property real progresso: 1
    readonly property var dias: habitos.dias || []
    readonly property var horas: habitos.horas || []
    readonly property var celulas: habitos.celulas || []
    readonly property real larguraDosDias: colunaDosDias.width + 12
    readonly property real celula: Math.max(6, (width - larguraDosDias) / 24)
    // Nunca menor que o nome do dia: numa janela estreita as células ficam mais altas que largas.
    readonly property real altura: Math.max(14, Math.min(30, celula))
    property int sobre: -1
    // Uma hora a cada tantas, para os nomes não se encostarem: a cada três, se couberem.
    readonly property int passoDasHoras: [3, 6, 12].find(n => n * celula >= maiorHora.width + 4) || 24
    readonly property string horaMaisLonga: horas.reduce((a, b) => b.length > a.length ? b : a, "")
    TextMetrics { id: maiorHora; text: grade.horaMaisLonga; font { family: Tema.fonte; pixelSize: Tema.legenda } }

    implicitHeight: 18 + 7 * altura + (nota.visible ? 12 + nota.implicitHeight : 0)
    Accessible.role: Accessible.Graphic
    Accessible.name: qsTr("Tempo de jogo por dia da semana e hora")
    Accessible.description: nota.text

    Repeater {
        model: grade.horas
        Text {
            required property var modelData
            required property int index
            objectName: "horaDosHabitos" + index
            x: grade.larguraDosDias + index * grade.celula
            visible: index % grade.passoDasHoras === 0
            text: modelData
            textFormat: Text.PlainText
            color: Tema.textoSecundario
            font { family: Tema.fonte; pixelSize: Tema.legenda }
        }
    }
    Column {
        id: colunaDosDias
        y: 18
        Repeater {
            model: grade.dias
            Text {
                required property var modelData
                required property int index
                objectName: "diaDosHabitos" + index
                height: grade.altura
                verticalAlignment: Text.AlignVCenter
                text: modelData
                textFormat: Text.PlainText
                color: Tema.textoSecundario
                font { family: Tema.fonte; pixelSize: Tema.legenda }
            }
        }
    }
    Repeater {
        model: grade.celulas
        Rectangle {
            required property var modelData
            required property int index
            x: grade.larguraDosDias + modelData.hora * grade.celula + 1
            y: 18 + modelData.dia * grade.altura + 1
            width: grade.celula - 2
            height: grade.altura - 2
            radius: 3
            color: Qt.alpha(Tema.texto, 0.05 + 0.8 * modelData.fracao * Math.min(1, Math.max(0, grade.progresso)))
            border { width: grade.sobre === index ? 1 : 0; color: Tema.destaqueTexto }
        }
    }

    MouseArea {
        id: area
        x: grade.larguraDosDias
        y: 18
        width: 24 * grade.celula
        height: 7 * grade.altura
        hoverEnabled: true
        acceptedButtons: Qt.NoButton
        onPositionChanged: mouse => {
            const dia = Math.floor(mouse.y / grade.altura), hora = Math.floor(mouse.x / grade.celula)
            grade.sobre = dia >= 0 && dia < 7 && hora >= 0 && hora < 24 ? dia * 24 + hora : -1
        }
        onExited: grade.sobre = -1
    }
    Dica {
        x: Math.min(grade.width - width, Math.max(0, area.x + area.mouseX + 12))
        y: area.y + area.mouseY + 16
        ativa: grade.sobre >= 0 && grade.celulas.length > grade.sobre
        texto: ativa ? qsTr("%1, %2: %3").arg(grade.dias[grade.celulas[grade.sobre].dia]).arg(grade.horas[grade.celulas[grade.sobre].hora])
            .arg(grade.celulas[grade.sobre].texto) : ""
    }

    Text {
        id: nota
        objectName: "notaDosHabitos"
        y: 18 + 7 * grade.altura + 12
        width: grade.width
        visible: text !== ""
        text: grade.habitos.nota || ""
        textFormat: Text.PlainText
        wrapMode: Text.Wrap
        color: Tema.textoSecundario
        font { family: Tema.fonte; pixelSize: Tema.legenda + 1 }
    }
}
