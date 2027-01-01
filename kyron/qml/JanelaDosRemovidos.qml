import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts

// "Jogos removidos": o que saiu da biblioteca ou de Jogos Zerados, para voltar ou ser excluído de vez; só desenha, a lista e as
// ações são do `jogosRemovidos`.
ModalDaRestauracao {
    id: dialogo
    objectName: "dialogoDosRemovidos"

    property QtObject modelo
    readonly property var jogos: modelo ? modelo.jogos : []

    aberto: modelo !== null && modelo.aberto
    titulo: qsTr("Jogos removidos")
    largura: 620
    inicial: botaoFechar
    onSaiu: modelo.fechar()
    // A linha do botão acionado saiu da lista e levou o foco.
    onJogosChanged: Qt.callLater(recuperarFoco)
    function recuperarFoco() {
        const foco = Window.window ? Window.window.activeFocusItem : null
        if (aberto && enabled && (!foco || !foco.activeFocusOnTab)) focarInicial()
    }

    EstadoVazio {
        objectName: "removidosVazio"
        width: parent.width
        height: 260
        visible: dialogo.jogos.length === 0
        icone: "user-trash"
        titulo: qsTr("Nenhum jogo removido.")
    }
    Flickable {
        id: lista
        objectName: "listaDosRemovidos"
        width: parent.width
        height: Math.min(grupo.implicitHeight, 420)
        visible: dialogo.jogos.length > 0
        contentHeight: grupo.implicitHeight
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        RolagemDaRoda { alvo: lista }
        ScrollBar.vertical: BarraDeRolagem {}
        RolagemAoFoco { alvo: lista }

        GrupoDeLinhas {
            id: grupo
            width: lista.width
            visible: true  // criado com o diálogo escondido, mediria zero para sempre
            Repeater {
                model: dialogo.jogos
                delegate: LinhaDoGrupo {
                    id: linha
                    required property var modelData
                    objectName: "removido-" + modelData.id
                    comTextos: false
                    alturaMinima: Math.max(50, conteudo.implicitHeight + 12)

                    RowLayout {
                        id: conteudo
                        anchors {
                            left: parent.left; leftMargin: 14
                            right: parent.right; rightMargin: 14
                            verticalCenter: parent.verticalCenter; verticalCenterOffset: linha._separador / 2
                        }
                        spacing: 12

                        ModalDaRestauracao.Capa {
                            Layout.alignment: Qt.AlignVCenter
                            fonte: linha.modelData.capa
                        }
                        ColumnLayout {
                            Layout.fillWidth: true
                            Layout.alignment: Qt.AlignVCenter
                            spacing: 3
                            Text {
                                objectName: "nomeDoRemovido"
                                Layout.fillWidth: true
                                text: linha.modelData.nome
                                textFormat: Text.PlainText
                                wrapMode: Text.Wrap
                                lineHeightMode: Text.FixedHeight
                                lineHeight: Tema.alturaDoCorpo
                                color: Tema.texto
                                font { family: Tema.fonte; pixelSize: Tema.corpo }
                            }
                            Text {
                                objectName: "detalheDoRemovido"
                                Layout.fillWidth: true
                                text: linha.modelData.detalhe
                                textFormat: Text.PlainText
                                wrapMode: Text.Wrap
                                lineHeightMode: Text.FixedHeight
                                lineHeight: Tema.alturaDaLegenda
                                color: Tema.textoSecundario
                                font { family: Tema.fonte; pixelSize: Tema.legenda }
                            }
                        }
                        Botao {
                            objectName: "botaoRestaurarJogo"
                            Layout.alignment: Qt.AlignVCenter
                            text: qsTr("Restaurar jogo")
                            Accessible.description: linha.modelData.nome
                            onClicked: dialogo.modelo.restaurar(linha.modelData.id)
                        }
                        Botao {
                            objectName: "botaoExcluirRemovido"
                            Layout.alignment: Qt.AlignVCenter
                            text: qsTr("Excluir")
                            estilo: "destrutivo"
                            Accessible.description: linha.modelData.nome
                            onClicked: dialogo.modelo.excluir(linha.modelData.id)
                        }
                    }
                }
            }
        }
    }
}
