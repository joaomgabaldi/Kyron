import QtQuick
import QtQuick.Controls.Basic

// Um botão do seletor de período (Semana, Mês…), dentro de um fundo `Tema.botao` de raio 9: o histórico de sessões, o
// "Tempo de jogo" e as versões (PC, PS5) na página do jogo.
Button {
    id: botao
    focusPolicy: Qt.StrongFocus
    hoverEnabled: true
    implicitHeight: 28
    implicitWidth: Math.max(contentItem.implicitWidth + 16, 24)
    leftPadding: 8
    rightPadding: 8
    topPadding: 0
    bottomPadding: 0
    Accessible.role: Accessible.RadioButton
    Accessible.checked: checked
    Keys.onReturnPressed: click()
    Keys.onEnterPressed: click()
    contentItem: Text {
        text: botao.text
        textFormat: Text.PlainText
        horizontalAlignment: Text.AlignHCenter
        verticalAlignment: Text.AlignVCenter
        color: Tema.texto
        font { family: Tema.fonte; pixelSize: Tema.corpo; weight: Tema.pesoForte }
    }
    background: Rectangle {
        radius: 6
        color: botao.checked ? Qt.rgba(1, 1, 1, 0.2)
            : botao.down ? Tema.planoPressionado : botao.hovered ? Tema.planoSobre : "transparent"
        Behavior on color { ColorAnimation { duration: Tema.duracaoCurta; easing { type: Easing.Bezier; bezierCurve: Tema.curva } } }
        Sombra { visible: botao.checked; camadas: Tema.sombraAviso; raio: 6 }
        AnelDeFoco { ativo: botao.visualFocus; raio: 6; afastamento: 0 }
    }
}
