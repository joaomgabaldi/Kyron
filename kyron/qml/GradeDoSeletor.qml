import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Effects

// A grade de miniaturas das capas, dos logos e dos papéis de parede.
PaginaDoSeletor {
    id: pagina

    required property SeletorBase dono
    property int colunas: 1
    property int larguraDaCelula
    property int alturaDaCelula
    property int espaco: 12
    property real raio: 12
    property bool comSombra: false
    // Inteira e sem ampliar, sobre o fundo escuro dos logos.
    property bool inteira: false
    property string nomeDaMiniatura
    readonly property alias vista: grade

    ativa: dono.pronto && grade.count > 0

    RolagemDaRoda { alvo: grade; laterais: pagina }
    RolagemAoFoco { alvo: grade }

    GridView {
        id: grade
        objectName: pagina.dono.prefixoDosObjetos + "Grade"
        width: pagina.colunas * cellWidth
        height: parent.height
        anchors.horizontalCenter: parent.horizontalCenter
        topMargin: 6
        bottomMargin: 6
        model: pagina.dono.seletor
        clip: true
        highlightFollowsCurrentItem: false
        boundsBehavior: Flickable.StopAtBounds
        cellWidth: pagina.larguraDaCelula + pagina.espaco
        cellHeight: pagina.alturaDaCelula + pagina.espaco
        ScrollBar.vertical: BarraDeRolagem {
            objectName: pagina.dono.prefixoDosObjetos + "Rolagem"
            parent: pagina
            anchors { top: parent.top; bottom: parent.bottom; right: parent.right }
        }

        // `FocusScope`: o foco que `moverFoco` dá à célula desce ao botão, com o anel e o Enter.
        delegate: FocusScope {
            id: celula
            required property int index
            required property string miniatura
            required property bool animada
            required property string copiaAnimada
            width: grade.cellWidth
            height: grade.cellHeight

            Button {
                id: botao
                objectName: pagina.dono.prefixoDosObjetos + "Miniatura" + celula.index
                anchors.centerIn: parent
                width: pagina.larguraDaCelula
                height: pagina.alturaDaCelula
                padding: 0
                hoverEnabled: false
                focus: true
                focusPolicy: Qt.StrongFocus
                Accessible.name: pagina.nomeDaMiniatura.arg(celula.index + 1)
                Accessible.role: Accessible.Button
                Keys.onReturnPressed: click()
                Keys.onEnterPressed: click()
                Keys.onRightPressed: pagina.dono.moverFoco(celula.index + 1)
                Keys.onLeftPressed: pagina.dono.moverFoco(celula.index - 1)
                Keys.onDownPressed: pagina.dono.moverFoco(celula.index + pagina.colunas)
                Keys.onUpPressed: pagina.dono.moverFoco(celula.index - pagina.colunas)
                onClicked: pagina.dono.seletor.escolher(celula.index)

                // O logo ganha fundo escuro (preto a 55%): a maioria dos logos é branca sobre transparência.
                background: Item {
                    Sombra { visible: pagina.comSombra; camadas: Tema.sombraCartao; raio: pagina.raio }
                    Rectangle {
                        anchors.fill: parent
                        visible: pagina.inteira
                        radius: pagina.raio
                        color: Qt.rgba(0, 0, 0, 0.55)
                    }
                    AnelDeFoco { ativo: botao.visualFocus; raio: pagina.raio; afastamento: 0 }
                }
                contentItem: Item {
                    Item {
                        id: mascara
                        anchors.fill: parent
                        visible: false
                        layer.enabled: true
                        Rectangle { anchors.fill: parent; radius: pagina.raio }
                    }
                    Item {
                        anchors.fill: parent
                        visible: !pagina.inteira
                        layer.enabled: visible
                        layer.effect: MultiEffect {
                            maskEnabled: true
                            maskSource: mascara
                            maskThresholdMin: 0.5
                            maskSpreadAtMin: 1.0
                        }
                        Image {
                            anchors.fill: parent
                            source: pagina.inteira ? "" : celula.miniatura
                            // Decodifica no máximo o dobro da célula (sem ampliar o que é menor).
                            sourceSize: Qt.size(pagina.larguraDaCelula * 2, pagina.alturaDaCelula * 2)
                            fillMode: Image.PreserveAspectCrop
                            asynchronous: true
                            cache: false
                        }
                        Loader {
                            anchors.fill: parent
                            // Só a cópia reduzida toca; a original (até 200 MB) fica só como primeiro quadro.
                            active: celula.animada && celula.copiaAnimada !== ""
                            sourceComponent: AnimatedImage {
                                source: celula.copiaAnimada
                                fillMode: Image.PreserveAspectCrop
                                cache: false
                            }
                        }
                    }
                    Image {
                        anchors.centerIn: parent
                        visible: pagina.inteira
                        sourceSize: Qt.size(pagina.larguraDaCelula * 2, pagina.alturaDaCelula * 2)
                        width: Math.min(implicitWidth, parent.width - 24)
                        height: Math.min(implicitHeight, parent.height - 24)
                        source: pagina.inteira ? celula.miniatura : ""
                        fillMode: Image.PreserveAspectFit
                        asynchronous: true
                        cache: false
                    }
                }
            }
        }
    }
}
