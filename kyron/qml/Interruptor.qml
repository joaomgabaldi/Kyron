import QtQuick
import QtQuick.Controls.Basic

// O interruptor das linhas. `linhaSobre`: o ponteiro está na linha, que também o aciona.
Switch {
    id: chave

    property bool linhaSobre: false

    focusPolicy: Qt.StrongFocus
    hoverEnabled: true
    padding: 0
    Keys.onReturnPressed: click()
    Keys.onEnterPressed: click()
    indicator: Rectangle {
        implicitWidth: 46
        implicitHeight: 26
        radius: 14
        color: chave.checked ? Tema.destaque
            : Tema.mistura(chave.pressed ? 0.25 : chave.hovered || chave.linhaSobre ? 0.20 : 0.15)
        Behavior on color { ColorAnimation { duration: Tema.duracaoCurta } }
        Rectangle {
            anchors.fill: parent
            radius: parent.radius
            visible: chave.checked && (chave.hovered || chave.pressed)
            color: chave.pressed ? Qt.rgba(0, 0, 6 / 255, 0.2) : Qt.rgba(1, 1, 1, 0.1)
        }
        Rectangle {
            x: chave.checked ? parent.width - width - 3 : 3
            y: 3
            width: 20
            height: 20
            radius: 10
            color: chave.checked || chave.hovered || chave.pressed ? "white"
                : Qt.rgba(0.8 + 0.2 * Tema.vista.r, 0.8 + 0.2 * Tema.vista.g, 0.8 + 0.2 * Tema.vista.b, 1)
            Sombra { camadas: chave.enabled ? [[2, 4, 0, 0, 0, 6 / 255, 0.2]] : []; raio: 10 }
            Behavior on x { NumberAnimation { duration: Tema.duracaoCurta; easing { type: Easing.Bezier; bezierCurve: Tema.curva } } }
        }
    }
}
