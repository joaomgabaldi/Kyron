import QtQuick
import QtQuick.Controls.Basic

// O seletor do papel de parede da sessão: grade de candidatos do wallhaven já cortados no formato dos monitores e, depois da escolha, a barra que desliza a faixa de cada monitor.
SeletorBase {
    id: seletorDePapel

    readonly property int colunas: Math.max(1, Math.min(4, Math.floor((larguraDaArea - 24 - 12) / (seletor.larguraDaCelula + 18))))

    largura: 860
    altura: 700
    titulo: qsTr("Escolher papel de parede")
    placeholder: qsTr("Buscar no wallhaven…")
    nomeDaBusca: qsTr("Buscar no wallhaven")
    comBusca: !seletor.soArquivo
    carregando: seletor.buscando && grade.vista.count === 0 && !seletor.baixando && !seletor.ajustando
    iconeDoVazio: "image-x-generic"
    // O primeiro foco do diálogo: "Não trocar" na grade do wallhaven; nada, com arquivo do disco; nada forçado depois.
    focoInicial: seletor.soArquivo ? null : botaoNaoTrocar
    vista: grade.vista

    fim: [
        Botao {
            id: botaoNaoTrocar
            objectName: seletorDePapel.objectName + "NaoTrocar"
            visible: !seletorDePapel.seletor.soArquivo
            text: qsTr("Não trocar")
            dica: qsTr("Não alterar o papel de parede quando este jogo rodar")
            Accessible.name: dica
            onClicked: seletorDePapel.seletor.naoTrocar()
        }
    ]

    GradeDoSeletor {
        id: grade
        dono: seletorDePapel
        ativa: seletorDePapel.pronto && !seletorDePapel.seletor.ajustando && !seletorDePapel.seletor.soArquivo && vista.count > 0
        colunas: seletorDePapel.colunas
        larguraDaCelula: seletorDePapel.seletor.larguraDaCelula
        alturaDaCelula: seletorDePapel.seletor.alturaDaCelula
        espaco: 18
        raio: 8
        nomeDaMiniatura: qsTr("Papel de parede %1")
    }

    // A segunda etapa: um corte por orientação dos monitores, cada um com a sua barra.
    PaginaDoSeletor {
        id: ajuste
        objectName: seletorDePapel.objectName + "Ajuste"
        ativa: seletorDePapel.seletor.ajustando

        Column {
            anchors.centerIn: parent
            spacing: 12

            Row {
                anchors.horizontalCenter: parent.horizontalCenter
                spacing: 12
                Repeater {
                    model: seletorDePapel.seletor.cortes
                    delegate: Column {
                        id: corte
                        required property int index
                        required property string previa
                        required property real posicao
                        required property bool desliza
                        required property string dica
                        required property int larguraDaPrevia
                        required property int alturaDaPrevia
                        required property string orientacao
                        spacing: 12

                        Image {
                            objectName: seletorDePapel.objectName + "Previa" + corte.index
                            anchors.horizontalCenter: parent.horizontalCenter
                            width: corte.larguraDaPrevia
                            height: corte.alturaDaPrevia
                            source: corte.previa
                            fillMode: Image.PreserveAspectFit
                            cache: false
                        }
                        Text {
                            width: corte.larguraDaPrevia
                            visible: corte.desliza
                            text: corte.dica
                            textFormat: Text.PlainText
                            wrapMode: Text.WordWrap
                            horizontalAlignment: Text.AlignHCenter
                            color: Tema.textoSecundario
                            font { family: Tema.fonte; pixelSize: Tema.legenda }
                        }
                        // O controle deslizante: calha de 10, trecho andado na cor de destaque e marcador branco de 20 com contorno e sombra.
                        Slider {
                            id: barra
                            objectName: seletorDePapel.objectName + "Barra" + corte.index
                            width: corte.larguraDaPrevia
                            visible: corte.desliza
                            from: 0
                            to: 100
                            stepSize: 1
                            value: corte.posicao
                            hoverEnabled: true
                            focusPolicy: Qt.StrongFocus
                            padding: 12
                            Accessible.name: corte.dica
                            onMoved: seletorDePapel.seletor.definirPosicao(corte.index, value)
                            background: Rectangle {
                                x: barra.leftPadding
                                y: barra.topPadding + barra.availableHeight / 2 - height / 2
                                width: barra.availableWidth
                                height: 10
                                radius: 5
                                color: Tema.mistura(barra.hovered || barra.pressed ? 0.20 : 0.15)
                                Rectangle { width: barra.visualPosition * parent.width; height: parent.height; radius: 5; color: Tema.destaque }
                            }
                            handle: Rectangle {
                                x: barra.leftPadding + barra.visualPosition * (barra.availableWidth - width)
                                y: barra.topPadding + barra.availableHeight / 2 - height / 2
                                width: 20
                                height: 20
                                radius: 10
                                color: Qt.tint("#1d1d20", Qt.rgba(1, 1, 1, 0.8))
                                Sombra { camadas: [[0, 0, 1, 0, 0, 6 / 255, 0.10], [2, 4, 0, 0, 0, 6 / 255, 0.20]]; raio: 10 }
                                AnelDeFoco { ativo: barra.visualFocus; raio: 10; afastamento: 0 }
                            }
                        }
                    }
                }
            }

            Row {
                anchors.horizontalCenter: parent.horizontalCenter
                spacing: 12
                Botao {
                    id: botaoVoltar
                    objectName: seletorDePapel.objectName + "Voltar"
                    text: qsTr("Voltar")
                    onClicked: seletorDePapel.seletor.voltar()
                }
                Botao {
                    id: botaoUsar
                    objectName: seletorDePapel.objectName + "Usar"
                    estilo: "sugestao"
                    text: qsTr("Usar esta imagem")
                    onClicked: seletorDePapel.seletor.usarEstaImagem()
                }
            }
        }
    }
}
