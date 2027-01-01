import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Window

LinhaDoGrupo {
    id: linha

    property alias model: caixa.model
    property alias currentIndex: caixa.currentIndex
    property int larguraDaCaixa: 180

    readonly property real larguraDoPopover: caixa.popup.width

    signal escolhido(int indice)

    reservaADireita: Math.min(valor.implicitWidth, width * 0.6) + 22
    sobre: caixa.hovered || caixa.popup.visible
    pressionada: caixa.down
    foco: caixa.visualFocus

    ComboBox {
        id: caixa
        objectName: linha.objectName + "Caixa"
        anchors.fill: parent
        focusPolicy: Qt.StrongFocus
        hoverEnabled: true
        Accessible.name: linha.titulo
        onActivated: indice => linha.escolhido(indice)
        // O A do controle (e o Enter) abre a lista, e o soltar da mesma tecla é engolido: o `ComboBox` o leria como
        // "escolher o realçado" e a fecharia.
        property bool _abertaPelaTecla: false
        readonly property var _teclasDeAbrir: [Qt.Key_Return, Qt.Key_Enter]
        Keys.onPressed: event => {
            if (_teclasDeAbrir.includes(event.key) && !popup.visible) { popup.open(); _abertaPelaTecla = true; event.accepted = true }
        }
        Keys.onReleased: event => {
            if (_abertaPelaTecla && _teclasDeAbrir.includes(event.key)) { _abertaPelaTecla = false; event.accepted = true }
        }

        leftPadding: linha.width - linha.reservaADireita - 14
        rightPadding: 36
        contentItem: Text {
            id: valor
            text: caixa.displayText
            textFormat: Text.PlainText
            elide: Text.ElideRight
            horizontalAlignment: Text.AlignRight
            verticalAlignment: Text.AlignVCenter
            color: Tema.texto
            font { family: Tema.fonte; pixelSize: Tema.corpo }
        }
        indicator: Icone {
            x: caixa.width - width - 14
            y: (caixa.height - height) / 2
            nome: "pan-down"
        }
        background: Item {}
        delegate: ItemDelegate {
            id: opcao
            required property var modelData
            required property int index
            width: caixa.popup.width - 2 * caixa.popup.padding
            Accessible.name: modelData
            implicitWidth: textoDaOpcao.implicitWidth + 12 + 12 + 22
            implicitHeight: 32
            highlighted: caixa.highlightedIndex === index
            // O `ComboBox` puxa a lista para mostrar inteira a opção sob o ponteiro: com a roda girando, isso a pararia na borda.
            hoverEnabled: !roda.mola.correndo
            contentItem: Text {
                id: textoDaOpcao
                text: opcao.modelData
                textFormat: Text.PlainText
                elide: Text.ElideRight
                verticalAlignment: Text.AlignVCenter
                color: Tema.texto
                font { family: Tema.fonte; pixelSize: Tema.corpo }
            }
            leftPadding: 12
            rightPadding: 34
            Icone {
                anchors { right: parent.right; rightMargin: 12; verticalCenter: parent.verticalCenter }
                visible: caixa.currentIndex === opcao.index
                nome: "object-select"
            }
            background: Rectangle {
                radius: 9
                color: opcao.down ? Tema.menuPressionado : opcao.highlighted ? Tema.menuSobre : "transparent"
            }
        }
        // O popover cresce até o maior texto; medido a cada abertura (os delegados só existem aberto).
        property real larguraDoMaior: 0
        function medirOpcoes() {
            let maior = 0
            for (let i = 0; i < count; ++i) {
                medida.text = textAt(i)
                maior = Math.max(maior, medida.advanceWidth)
            }
            larguraDoMaior = maior + 12 + 12 + 22
        }
        TextMetrics { id: medida; font { family: Tema.fonte; pixelSize: Tema.corpo } }
        // O leitor de tela fica no foco, que não sai da caixa: a opção realçada é anunciada.
        onHighlighted: indice => Accessible.announce(textAt(indice))
        // A lista ocupa no máximo o maior dos dois vãos da janela, abaixo ou acima da caixa, e rola.
        property real espacoDaLista: 0
        function medirEspaco() {
            const topo = mapToItem(null, 0, 0).y
            espacoDaLista = Math.max(topo, Window.height - topo - height) - 2 - 6
        }
        popup: Popup {
            onAboutToShow: { caixa.medirOpcoes(); caixa.medirEspaco() }
            // `Center`: o item atual à vista, com os vizinhos dos dois lados.
            onOpened: lista.positionViewAtIndex(caixa.highlightedIndex, ListView.Center)
            width: Math.max(linha.larguraDaCaixa, Math.min(caixa.larguraDoMaior + 2 * padding, linha.width))
            x: caixa.width - width - 6
            y: caixa.height + 2
            height: Math.min(contentItem.implicitHeight + 2 * padding, caixa.espacoDaLista)
            padding: 6
            popupType: Popup.Item
            contentItem: ListView {
                id: lista
                clip: true
                implicitHeight: contentHeight
                model: caixa.popup.visible ? caixa.delegateModel : null
                currentIndex: caixa.highlightedIndex
                highlightMoveDuration: 0
                boundsBehavior: Flickable.StopAtBounds
                ScrollBar.vertical: BarraDeRolagem {}
                RolagemDaRoda { id: roda; alvo: lista }
                RolagemAoFoco { alvo: lista }
            }
            background: Rectangle {
                radius: 15
                color: Tema.popover
                Sombra { camadas: Tema.sombraPopover; raio: 15 }
            }
        }
    }
}
