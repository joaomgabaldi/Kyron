import QtQuick
import QtQuick.Controls.Basic

// Sem total conhecido (`indeterminate`), só pulsa.
ProgressBar {
    id: barra

    from: 0
    to: 1
    property color corDaTrilha: Tema.botaoSobre

    implicitHeight: 8
    background: Rectangle { radius: height / 2; color: barra.corDaTrilha }
    contentItem: Item {
        clip: barra.indeterminate
        Rectangle {
            visible: !barra.indeterminate
            width: barra.visualPosition * parent.width
            height: parent.height
            radius: height / 2
            color: Tema.destaque
        }
        Rectangle {
            id: pulso
            visible: barra.indeterminate
            width: parent.width * 0.3
            height: parent.height
            radius: height / 2
            color: Tema.destaque
            SequentialAnimation on x {
                running: pulso.visible && Tema.animacoes
                loops: Animation.Infinite
                NumberAnimation { from: 0; to: pulso.parent.width * 0.7; duration: 700; easing.type: Easing.InOutSine }
                NumberAnimation { from: pulso.parent.width * 0.7; to: 0; duration: 700; easing.type: Easing.InOutSine }
            }
        }
    }
}
