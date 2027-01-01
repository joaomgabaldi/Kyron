import QtQuick

// A sombra que cai de uma barra sobre o conteúdo rolado, que corre por baixo dela. Fica abaixo do item pai; o pai
// precisa de `z` acima do conteúdo para que ela o cubra.
Rectangle {
    id: sombra

    property bool ativa: false
    property bool imediata: false

    anchors { left: parent.left; right: parent.right; top: parent.bottom }
    height: 10
    enabled: false
    opacity: ativa ? 1 : 0
    visible: opacity > 0
    Behavior on opacity { enabled: !sombra.imediata; NumberAnimation { duration: Tema.duracaoRapida } }
    gradient: Gradient {
        GradientStop { position: 0; color: Tema.sombraDaBarra }
        GradientStop { position: 1; color: "transparent" }
    }
}
