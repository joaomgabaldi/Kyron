import QtQuick

// A sombra que a página de cima lança sobre a de baixo durante a troca: o escurecimento e a faixa junto à `borda` (o x da
// página de cima). `avanco`: 0 fora da janela, 1 no lugar.
Item {
    id: sombra

    property real borda: 0
    property real avanco: 0

    enabled: false
    Rectangle { width: sombra.borda; height: parent.height; color: Qt.rgba(0, 0, 6 / 255, 0.2 * sombra.avanco) }
    Rectangle {
        x: sombra.borda - width
        width: 32
        height: parent.height
        gradient: Gradient {
            orientation: Gradient.Horizontal
            GradientStop { position: 0; color: "transparent" }
            GradientStop { position: 1; color: Qt.rgba(0, 0, 6 / 255, 0.25 * sombra.avanco) }
        }
    }
}
