import QtQuick
import QtQuick.Window

// A janela "Restaurando o backup" da abertura, num motor próprio antes da biblioteca; `restaurando` vem do contexto.
JanelaPropria {
    id: raiz
    objectName: "janelaRestaurando"

    semAgente: typeof comAgente === "undefined"
    larguraPedida: 420
    alturaPedida: barra.altura + conteudo.implicitHeight
    comContorno: !semAgente
    barra { objectName: "barraDeTituloDaRestauracao"; visible: !semAgente; comMaximizar: false; comFechar: false }

    title: qsTr("Kyron")
    flags: semAgente ? Qt.Window | Qt.CustomizeWindowHint | Qt.WindowTitleHint | Qt.WindowMinimizeButtonHint : Qt.Window
    visible: true

    onClosing: (fechar) => fechar.accepted = restaurando.podeFechar

    Column {
        id: conteudo
        x: 24
        y: raiz.semAgente ? 0 : barra.altura
        width: parent.width - 48
        topPadding: 12
        bottomPadding: 24
        spacing: 12

        Text {
            objectName: "tituloDaRestauracao"
            width: parent.width
            text: restaurando.presa ? qsTr("A biblioteca não pôde ser aberta") : qsTr("Restaurando o backup")
            textFormat: Text.PlainText
            horizontalAlignment: Text.AlignHCenter
            wrapMode: Text.Wrap
            color: Tema.texto
            font { family: Tema.fonte; pixelSize: Tema.titulo2; weight: Tema.pesoTitulo2 }
        }
        Text {
            objectName: "textoDaRestauracao"
            width: parent.width
            text: restaurando.presa
                ? qsTr("Uma restauração anterior foi interrompida, e um arquivo da biblioteca está em uso por outro programa. Feche os outros programas e tente novamente. Nenhum dado foi perdido.")
                : qsTr("O aplicativo será aberto quando a restauração terminar.")
            textFormat: Text.PlainText
            horizontalAlignment: Text.AlignHCenter
            wrapMode: Text.Wrap
            color: Tema.textoSecundario
            font { family: Tema.fonte; pixelSize: Tema.corpo }
        }
        Row {
            objectName: "botoesDaRestauracao"
            anchors.horizontalCenter: parent.horizontalCenter
            visible: restaurando.presa
            spacing: 12
            Botao {
                objectName: "botaoFecharRestauracao"
                text: qsTr("Fechar")
                onClicked: raiz.close()
            }
            Botao {
                objectName: "botaoTentarDeNovo"
                text: qsTr("Tentar novamente")
                focus: true
                onClicked: restaurando.tentarDeNovo()
            }
        }
        Column {
            objectName: "andamentoDaRestauracao"
            width: parent.width
            visible: !restaurando.presa
            spacing: 6

            Text {
                objectName: "porcentagemDaRestauracao"
                width: parent.width
                text: restaurando.porcentagem
                textFormat: Text.PlainText
                horizontalAlignment: Text.AlignHCenter
                color: Tema.texto
                font { family: Tema.fonte; pixelSize: Tema.legenda; features: { "tnum": 1 } }
            }
            BarraDeProgresso {
                objectName: "barraDaRestauracao"
                width: parent.width
                value: restaurando.fracao
                Accessible.name: qsTr("Restaurando o backup")
            }
        }
    }
}
