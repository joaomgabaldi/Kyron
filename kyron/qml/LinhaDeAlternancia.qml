import QtQuick

LinhaDoGrupo {
    id: linha

    property alias checked: chave.checked

    signal alternado()

    reservaADireita: chave.width
    sobre: areaDaLinha.containsMouse && !chave.hovered
    pressionada: areaDaLinha.pressed
    foco: chave.visualFocus

    MouseArea {
        id: areaDaLinha
        anchors.fill: parent
        hoverEnabled: true
        onClicked: { chave.forceActiveFocus(Qt.MouseFocusReason); chave.click() }
    }

    Interruptor {
        id: chave
        objectName: linha.objectName + "Chave"
        anchors { right: parent.right; rightMargin: 14; verticalCenter: parent.verticalCenter }
        linhaSobre: areaDaLinha.containsMouse
        Accessible.name: linha.titulo
        onToggled: linha.alternado()
    }
}
