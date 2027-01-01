import QtQuick

// Uma linha de texto com uma credencial: oculta, com o botão que a mostra.
LinhaDeTexto {
    id: linha

    property bool revelado: false

    echoMode: revelado ? TextInput.Normal : TextInput.Password

    Botao {
        objectName: linha.objectName + "Mostrar"
        estilo: "plano"
        icone: linha.revelado ? "view-conceal" : "view-reveal"
        dica: linha.revelado ? qsTr("Ocultar o texto") : qsTr("Mostrar o texto")
        onClicked: linha.revelado = !linha.revelado
    }
}
