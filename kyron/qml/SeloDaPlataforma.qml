import QtQuick

// O selo da plataforma sobre a capa: "PC", "PS5" ou "PS4".
Rectangle {
    id: selo

    property string plataforma
    readonly property alias text: rotulo.text

    objectName: "seloDaPlataforma"
    implicitWidth: rotulo.implicitWidth + 12
    implicitHeight: 20
    radius: 6
    color: Qt.rgba(0, 0, 0, 0.65)

    Text {
        id: rotulo
        anchors.centerIn: parent
        text: selo.plataforma.toUpperCase()
        textFormat: Text.PlainText
        color: "white"
        font { family: Tema.fonte; pixelSize: Tema.legenda; weight: Tema.pesoForte }
    }
}
