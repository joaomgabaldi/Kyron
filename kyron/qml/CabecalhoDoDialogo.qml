import QtQuick
import QtQuick.Layouts

// O cabeçalho dos diálogos: 47 de altura, título centrado e o X circular; botões da página entram em `inicio` e `fim`.
// `sombra`: a sombra sobre o conteúdo quando há rolagem.
Item {
    id: cabecalho
    // Acima do conteúdo que vem depois, para a sombra cobri-lo.
    z: 1

    property string titulo
    property bool comFechar: true
    // Sem o título centrado: a página põe o seu próprio em `inicio`.
    property bool comTitulo: true
    property bool sombra: false
    property alias objetoDoTitulo: textoDoTitulo.objectName
    property alias opacidadeDoTitulo: textoDoTitulo.opacity
    property alias inicio: areaDoInicio.data
    property alias fim: areaDoFim.data
    readonly property alias botaoFechar: botaoFechar

    signal fechar()

    Layout.fillWidth: true
    implicitHeight: 47

    Row {
        id: areaDoInicio
        anchors { left: parent.left; leftMargin: 6; verticalCenter: parent.verticalCenter; verticalCenterOffset: -0.5 }
        spacing: 6
    }

    TituloDaBarra {
        id: textoDoTitulo
        objectName: "tituloDoCabecalho"
        visible: cabecalho.comTitulo
        aEsquerda: areaDoInicio.width + 12
        aDireita: areaDoFim.width + (botaoFechar.visible ? 41 : 6) + 6
        text: cabecalho.titulo
        Behavior on opacity { NumberAnimation { duration: Tema.duracaoCurta } }
    }

    Row {
        id: areaDoFim
        anchors { right: botaoFechar.visible ? botaoFechar.left : parent.right; rightMargin: botaoFechar.visible ? 0 : 6; verticalCenter: parent.verticalCenter; verticalCenterOffset: -0.5 }
        spacing: 6
    }

    BotaoRedondo {
        id: botaoFechar
        objectName: "fecharDoCabecalho"
        visible: cabecalho.comFechar
        anchors { right: parent.right; rightMargin: 6; verticalCenter: parent.verticalCenter; verticalCenterOffset: -0.5 }
        icone: "window-close"
        rotulo: qsTr("Fechar")
        onClicked: cabecalho.fechar()
    }

    SombraDeRolagem { ativa: cabecalho.sombra }
}
