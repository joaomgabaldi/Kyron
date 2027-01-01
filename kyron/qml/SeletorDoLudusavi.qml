import QtQuick
import QtQuick.Controls.Basic

// O seletor do jogo do Ludusavi: só desenha; a leitura da lista e o filtro são do `seletor`.
SeletorBase {
    id: seletorDoLudusavi

    largura: 480
    altura: 560
    titulo: qsTr("Jogo no Ludusavi")
    placeholder: qsTr("Buscar jogo")
    larguraDoCampo: 10000
    margemDoCampo: 12
    carregando: seletor.carregando
    vazio: seletor.erro || seletor.vazio
    iconeDoVazio: seletor.erro ? "dialog-warning" : "system-search"
    vista: lista.vista
    acimaDaVista: nenhum.botaoDaLinha
    rolado: false  // a lista rola por baixo do "Nenhum", não da busca: a sombra cai dele

    Connections {
        target: seletorDoLudusavi.seletor
        function onEstadoChanged() {
            if (!seletorDoLudusavi.seletor.carregando && seletorDoLudusavi.seletor.busca === "" && seletorDoLudusavi.seletor.indiceAtual >= 0)
                lista.vista.positionViewAtIndex(seletorDoLudusavi.seletor.indiceAtual, ListView.Center)
        }
    }

    faixa: [
        Item {
            width: parent.width
            height: nenhum.height + 6
            SombraDeRolagem { objectName: seletorDoLudusavi.objectName + "Sombra"; ativa: lista.vista.contentY > lista.vista.originY }
            GrupoDeLinhas {
                x: 12
                width: parent.width - 24
                LinhaDeAcao {
                    id: nenhum
                    objectName: seletorDoLudusavi.objectName + "Nenhum"
                    titulo: qsTr("Nenhum (desliga o backup)")
                    Keys.onUpPressed: seletorDoLudusavi.campo.forceActiveFocus(Qt.BacktabFocusReason)
                    Keys.onDownPressed: seletorDoLudusavi.moverFoco(0)
                    onAcionada: seletorDoLudusavi.seletor.escolherNenhum()
                }
            }
        }
    ]

    ListaDoSeletor {
        id: lista
        dono: seletorDoLudusavi
        emCartao: false
        model: seletorDoLudusavi.seletor
        delegate: Button {
            id: linha
            required property int index
            required property string nome
            readonly property bool atual: index === seletorDoLudusavi.seletor.indiceAtual
            objectName: seletorDoLudusavi.objectName + "Linha" + index
            width: lista.vista.width
            implicitHeight: 8 + Tema.alturaDoCorpo + 8
            padding: 0
            hoverEnabled: true
            focusPolicy: Qt.StrongFocus
            Accessible.name: nome
            Accessible.role: Accessible.Button
            Keys.forwardTo: [lista.vista]
            Keys.onReturnPressed: click()
            Keys.onEnterPressed: click()
            onClicked: seletorDoLudusavi.seletor.escolher(index)

            background: Rectangle {
                color: linha.down ? Tema.linhaPressionada : linha.atual ? Tema.mistura(0.10) : linha.hovered ? Tema.linhaSobre : "transparent"
                AnelDeFoco { ativo: linha.visualFocus; raio: 0; afastamento: -2 }
            }
            contentItem: Text {
                leftPadding: 12
                rightPadding: 12
                text: linha.nome
                textFormat: Text.PlainText
                elide: Text.ElideRight
                verticalAlignment: Text.AlignVCenter
                color: Tema.texto
                font { family: Tema.fonte; pixelSize: Tema.corpo }
            }
        }
    }
}
