import QtQuick

// O jogo aberto no "Tempo de jogo" quando tem versão do PlayStation: o tempo por plataforma, o que a PSN informa de cada
// versão (primeira e última vez, vezes aberto, total e média) e os botões de mesclar e separar; ou quando junta, à mão, dois
// jogos do PC. Nome e datas vêm da Sony: sempre PlainText.
Column {
    id: detalhe
    objectName: "detalheDoTituloPlaystation"

    property var dados: ({})
    readonly property var plataformas: dados.plataformas || []
    readonly property var versoes: dados.playstation || []
    readonly property var historicos: dados.historicos || []

    signal mesclar()
    signal separar()
    signal abrirHistorico(string jogoId, var doPlaystation)

    function focarInicial() {
        (historicosDoPc.count > 0 ? historicosDoPc.itemAt(0) : botaoMesclar).forceActiveFocus(Qt.TabFocusReason)
    }

    spacing: 10

    component Titulo: Text {
        width: detalhe.width
        topPadding: 8
        textFormat: Text.PlainText
        elide: Text.ElideRight
        color: Tema.texto
        font { family: Tema.fonte; pixelSize: Tema.corpo; weight: Tema.pesoForte }
        Accessible.role: Accessible.Heading
        Accessible.name: text
    }
    component Dado: LinhaDoGrupo {
        property string valor
        propriedade: true
        subtitulo: valor
        aparece: valor !== ""
        alturaMinima: 46
        Accessible.role: Accessible.StaticText
        Accessible.name: titulo + ": " + valor
    }

    Titulo {
        visible: detalhe.plataformas.length > 1
        text: qsTr("Tempo por plataforma")
    }
    GrupoDeLinhas {
        width: detalhe.width
        visible: detalhe.plataformas.length > 1
        Repeater {
            model: detalhe.plataformas
            LinhaDoGrupo {
                id: linha
                required property var modelData
                titulo: modelData.rotulo
                reservaADireita: tempo.implicitWidth
                Accessible.role: Accessible.StaticText
                Accessible.name: modelData.rotulo + ": " + modelData.texto
                Text {
                    id: tempo
                    anchors { right: parent.right; rightMargin: 14; verticalCenter: parent.verticalCenter }
                    text: linha.modelData.texto
                    textFormat: Text.PlainText
                    color: Tema.textoSecundario
                    font { family: Tema.fonte; pixelSize: Tema.corpo }
                }
            }
        }
    }

    Repeater {
        model: detalhe.versoes
        Column {
            id: versao
            required property var modelData
            width: detalhe.width
            spacing: 10
            Titulo { text: qsTr("Versão de %1").arg(versao.modelData.plataforma) }
            Row {
                spacing: 16
                // A capa ao lado dos dados; sem ela, ou sem largura para os dois, só os dados.
                IconeDaConquista {
                    id: capa
                    objectName: "capaDaVersao"
                    visible: url !== "" && versao.width >= 480
                    tamanho: dadosDaVersao.height
                    assincrona: true
                    iconeDoLadrilho: "input-gaming"
                    url: versao.modelData.capa
                }
                GrupoDeLinhas {
                    id: dadosDaVersao
                    objectName: "dadosDaVersao"
                    width: versao.width - (capa.visible ? capa.width + 16 : 0)
                    Dado { titulo: qsTr("Primeira vez jogado"); valor: versao.modelData.primeira }
                    Dado { titulo: qsTr("Última vez jogado"); valor: versao.modelData.ultima }
                    Dado { objectName: "vezesAberto"; titulo: qsTr("Vezes aberto"); valor: versao.modelData.vezes }
                    Dado { titulo: qsTr("Tempo total"); valor: versao.modelData.total }
                    Dado { titulo: qsTr("Média por sessão"); valor: versao.modelData.media }
                }
            }
        }
    }

    Flow {
        width: detalhe.width
        topPadding: 6
        spacing: 12
        // Um por jogo do PC. O modelo é a quantidade: com a lista, cada aviso refaria os botões e tiraria o foco deles.
        Repeater {
            id: historicosDoPc
            model: detalhe.historicos.length
            Botao {
                required property int index
                readonly property var jogo: detalhe.historicos[index] || ({ gameId: "", nome: "", playstation: [] })
                objectName: "botaoHistoricoDoTitulo" + index
                width: Math.min(implicitWidth, detalhe.width)
                cortarRotulo: true
                text: detalhe.historicos.length > 1 ? qsTr("Histórico de sessões de %1").arg(jogo.nome) : qsTr("Ver o histórico de sessões")
                onClicked: detalhe.abrirHistorico(jogo.gameId, jogo.playstation)
            }
        }
        Botao {
            id: botaoMesclar
            objectName: "botaoMesclarVersoes"
            text: qsTr("Mesclar versões")
            onClicked: detalhe.mesclar()
        }
        Botao {
            objectName: "botaoSepararVersoes"
            visible: detalhe.dados.podeSeparar === true
            text: qsTr("Separar versões")
            onClicked: detalhe.separar()
        }
    }
}
