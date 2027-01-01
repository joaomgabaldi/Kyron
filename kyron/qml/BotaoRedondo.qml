import QtQuick
import QtQuick.Controls.Basic

// O botão redondo das barras: o X dos diálogos e os botões da janela. A área de clique é o item inteiro, maior que o círculo.
// `rotulo`: o nome para o leitor de tela.
Control {
    id: botao

    property string icone
    property string rotulo

    signal clicked()

    implicitWidth: 34
    implicitHeight: 34
    focusPolicy: Qt.StrongFocus
    Accessible.role: Accessible.Button
    Accessible.name: rotulo
    Accessible.onPressAction: clicked()
    Keys.onReturnPressed: clicked()
    Keys.onEnterPressed: clicked()
    Keys.onSpacePressed: clicked()

    CirculoDoBotao {
        anchors { centerIn: parent; verticalCenterOffset: -(botao.height % 2) / 2 }  // altura ímpar: em pixel inteiro
        icone: botao.icone
        sobre: area.containsMouse
        apertado: area.pressed
        AnelDeFoco { ativo: botao.visualFocus; raio: 12 }
    }
    MouseArea {
        id: area
        anchors.fill: parent
        hoverEnabled: true
        onClicked: botao.clicked()
    }
}
