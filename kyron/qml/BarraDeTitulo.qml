import QtQuick

// Barra de título própria, com os botões de sistema que o QWindowKit liga ao Windows. `janela` e `agente` vêm de
// Principal.qml.
// Desabilitada, o QWindowKit a trata como inexistente (`isInTitleBarDraggableArea` e `isInSystemButtons` conferem o
// `isEnabled`): é assim que um modal a tranca.
Rectangle {
    id: barra

    required property Window janela
    property QtObject agente
    property string titulo: ""
    property bool sombra: false
    property bool transparente: false
    // A página tem uma coluna à esquerda: a cor dela sobe até o topo da janela.
    property bool comLateral: false
    property bool comMaximizar: true
    property bool comFechar: true
    default property alias inicio: areaDoInicio.data
    property alias fim: areaDoFim.data
    // O que passa por baixo da barra transparente. É da barra: entra e sai com ela na troca de página.
    property alias fundo: areaDoFundo.data
    // Durante a troca a sombra muda com o resto da barra, sem esmaecer por conta própria.
    property bool emTroca: false
    property real sombraCoberta: 0

    readonly property int altura: 47
    readonly property int larguraDoBotao: 34

    height: altura
    color: transparente ? "transparent" : Tema.fundo

    function ligarAgente() {
        agente.setTitleBar(barra)
        agente.botaoDeSistema("minimizar", minimizar)
        if (comMaximizar) agente.botaoDeSistema("maximizar", maximizar)
        if (comFechar) agente.botaoDeSistema("fechar", fechar)
    }

    Item {
        id: areaDoFundo
        anchors.fill: parent
        clip: true
    }

    Rectangle {
        objectName: "lateralDaBarra"
        width: Tema.larguraDaLateral(barra.width)
        height: parent.height
        visible: barra.comLateral
        color: Tema.cartao
        Rectangle { anchors.right: parent.right; width: 1; height: parent.height; color: Tema.contorno }
    }

    Item {
        anchors.fill: parent
        opacity: barra.janela.active ? 1 : 0.5
        Behavior on opacity { NumberAnimation { duration: Tema.duracaoCurta } }

        Row {
            id: areaDoInicio
            anchors { left: parent.left; leftMargin: 6; verticalCenter: parent.verticalCenter; verticalCenterOffset: -0.5 }
            spacing: 6
        }

        TituloDaBarra {
            objectName: "tituloDaBarraTexto"
            aEsquerda: areaDoInicio.width + 12
            aDireita: areaDoFim.width + sistema.width + 12
            text: barra.titulo
        }

        Row {
            id: areaDoFim
            anchors { right: sistema.left; rightMargin: 6; verticalCenter: parent.verticalCenter; verticalCenterOffset: -0.5 }
            spacing: 6
            layoutDirection: Qt.RightToLeft
        }

        Row {
            id: sistema
            anchors { top: parent.top; right: parent.right; rightMargin: 6; bottom: parent.bottom }
            spacing: 3
            BotaoDaJanela {
                id: minimizar
                objectName: "minimizarDaBarra"
                icone: "window-minimize"
                rotulo: qsTr("Minimizar")
                onClicked: barra.janela.showMinimized()
            }
            BotaoDaJanela {
                id: maximizar
                objectName: "maximizarDaBarra"
                readonly property bool maximizada: barra.janela.visibility === Window.Maximized
                visible: barra.comMaximizar
                icone: maximizada ? "window-restore" : "window-maximize"
                rotulo: maximizada ? qsTr("Restaurar") : qsTr("Maximizar")
                onClicked: maximizada ? barra.janela.showNormal() : barra.janela.showMaximized()
            }
            BotaoDaJanela {
                id: fechar
                objectName: "fecharDaBarra"
                visible: barra.comFechar
                icone: "window-close"
                rotulo: qsTr("Fechar")
                onClicked: barra.janela.close()
            }
        }
    }

    SombraDeRolagem { objectName: "sombraDaBarra"; ativa: barra.sombra; imediata: barra.emTroca; anchors.rightMargin: barra.sombraCoberta }

    // O item inteiro é o que o QWindowKit registra como botão do sistema. Fora do Tab, como os do Windows.
    component BotaoDaJanela: BotaoRedondo {
        width: barra.larguraDoBotao
        height: barra.altura
        focusPolicy: Qt.NoFocus
    }
}
