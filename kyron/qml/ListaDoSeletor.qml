import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Window

// A lista dos seletores. Só existem as linhas à vista e as vizinhas: a biblioteca pode ser grande. Em cartão, as linhas são `Linha`, com a
// aparência do `GrupoDeLinhas`; `cabeca` e `pe` são os textos que rolam junto, antes e depois do cartão.
PaginaDoSeletor {
    id: pagina

    required property SeletorBase dono
    property bool emCartao: true
    property real larguraMaxima: 500
    property alias model: lista.model
    property alias delegate: lista.delegate
    property alias cabeca: textosDeCima.data
    property alias pe: textosDeBaixo.data
    readonly property alias vista: lista

    // Uma linha do cartão. As teclas vão à lista pelo botão: o item que recebe o Tab o trata antes de o pai o ver.
    component Linha: LinhaDeAcao {
        required property int index
        primeira: index === 0
        ultima: ListView.view !== null && index === ListView.view.count - 1
        Component.onCompleted: botaoDaLinha.Keys.forwardTo = [ListView.view]
    }

    function irAoTopo() { lista.contentY = lista.originY - lista.topMargin }

    ativa: dono.pronto
    clip: true
    onAtivaChanged: if (ativa && emCartao) irAoTopo()

    RolagemDaRoda { alvo: lista; laterais: pagina }
    RolagemAoFoco { alvo: lista }

    ListView {
        id: lista
        objectName: pagina.dono.prefixoDosObjetos + "Lista"
        width: pagina.emCartao ? Math.min(pagina.larguraMaxima, parent.width - 24) : parent.width
        height: parent.height
        anchors.horizontalCenter: parent.horizontalCenter
        // Os textos ficam nas margens, e não em `header`/`footer`, que contariam na altura do cartão.
        topMargin: pagina.emCartao ? 12 + (textosDeCima.height > 0 ? textosDeCima.height + 12 : 0) : 0
        bottomMargin: pagina.emCartao ? 12 + (textosDeBaixo.height > 0 ? textosDeBaixo.height + 12 : 0) : 0
        reuseItems: true
        highlightFollowsCurrentItem: false
        boundsBehavior: Flickable.StopAtBounds
        ScrollBar.vertical: BarraDeRolagem {
            parent: pagina
            anchors { top: parent.top; bottom: parent.bottom; right: parent.right }
        }

        // Um texto que aparece ou muda de tamanho com a lista no começo não fica escondido acima dela.
        property real _margemDeAntes: 0
        onTopMarginChanged: {
            if (Math.abs(contentY - originY + _margemDeAntes) < 1) pagina.irAoTopo()
            _margemDeAntes = topMargin
        }

        function dentro(item) {
            for (let p = item; p; p = p.parent) if (p === contentItem) return true
            return false
        }
        function indiceDoFoco() {
            for (let p = Window.activeFocusItem; p; p = p.parent) if (p.parent === contentItem) return p.index
            return -1
        }
        // O Tab segue a ordem das linhas, e não a de criação: as reaproveitadas ficam fora de ordem.
        function sair() {
            const foco = Window.activeFocusItem
            let alvo = foco
            do alvo = alvo.nextItemInFocusChain(true); while (alvo !== foco && dentro(alvo))
            alvo.forceActiveFocus(Qt.TabFocusReason)
        }
        Keys.onDownPressed: pagina.dono.moverFoco(indiceDoFoco() + 1, 1)
        Keys.onUpPressed: pagina.dono.moverFoco(indiceDoFoco() - 1, -1)
        Keys.onTabPressed: if (!pagina.dono.moverFoco(indiceDoFoco() + 1, 1)) sair()
        Keys.onBacktabPressed: pagina.dono.moverFoco(indiceDoFoco() - 1, -1)

        Rectangle {
            parent: lista.contentItem
            z: -1
            y: lista.originY
            visible: pagina.emCartao && lista.count > 0
            width: lista.width
            height: lista.contentHeight
            radius: 12
            color: Tema.cartao
            Sombra { camadas: Tema.sombraCartao; raio: 12 }
        }
        Column {
            id: textosDeCima
            parent: lista.contentItem
            y: lista.originY - height - 12
            width: lista.width
            spacing: 12
        }
        Column {
            id: textosDeBaixo
            parent: lista.contentItem
            y: lista.originY + lista.contentHeight + 12
            width: lista.width
        }
    }
}
