import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import QtQuick.Window

// Os seletores: moldura, cabeçalho com X, busca, os estados (carregando, vazio, baixando) e o foco na vista. O foco inicial é o campo.
// `fim`: os botões do cabeçalho; `faixa`: o que fica entre a busca e a vista; o que for declarado dentro entra na área da vista.
MolduraDoDialogo {
    id: base

    // Quem busca e entrega, com o contrato de `kyron/modelos/seletores.py`. Sem ele (Zerados e "Mesclar versões"), quem herda trata os sinais.
    property QtObject seletor: null
    property string titulo
    property string prefixoDosObjetos: objectName
    property bool comBusca: true
    property string placeholder: qsTr("Buscar jogo…")
    property string nomeDaBusca: qsTr("Buscar jogo")
    // Largura máxima de 450; Ludusavi e Zerados não têm limite e usam margens de 12.
    property real larguraDoCampo: 450
    property real margemDoCampo: 6

    property bool carregando: !!seletor && seletor.buscando === true
    property bool vazio: !!seletor && seletor.vazio === true
    property bool baixando: !!seletor && seletor.baixando === true
    readonly property bool pronto: !carregando && !vazio && !baixando
    property string iconeDoVazio: "system-search"
    property string tituloDoVazio: seletor ? seletor.tituloDoEstado || "" : ""
    property string descricaoDoVazio: seletor ? seletor.descricaoDoEstado || "" : ""

    // A lista (`ListaDoSeletor`) ou a grade (`GradeDoSeletor`), e quem recebe o foco ao subir da primeira linha dela.
    property Flickable vista: null
    property Item acimaDaVista: campoDeBusca
    property bool rolado: !!vista && vista.contentY > vista.originY - vista.topMargin + 1

    property alias fim: cabecalho.fim
    property alias faixa: faixaDoMeio.data
    default property alias paginas: area.data
    readonly property alias larguraDaArea: area.width
    readonly property alias campo: campoDeBusca

    signal buscaEditada(string texto)
    signal buscaConfirmada()

    // Dá o foco à linha `indice` ou, desativada, à próxima no sentido de `passo`; antes da primeira, a quem está acima. Devolve se havia onde.
    function moverFoco(indice, passo) {
        if (indice < 0) { acimaDaVista.forceActiveFocus(Qt.BacktabFocusReason); return true }
        if (!vista || indice >= vista.count) return false
        vista.positionViewAtIndex(indice, ListView.Contain)
        // A primeira e a última vêm com o que há além delas (a margem e os textos da lista).
        const topo = vista.originY - vista.topMargin
        if (indice === 0) vista.contentY = topo
        else if (indice === vista.count - 1)
            vista.contentY = Math.max(topo, vista.originY + vista.contentHeight + vista.bottomMargin - vista.height)
        const item = vista.itemAtIndex(indice)
        if (!item) return false
        if (!item.enabled) return moverFoco(indice + (passo || 1), passo)
        const alvo = item.botaoDaLinha || item
        alvo.forceActiveFocus(Qt.TabFocusReason)
        return true
    }
    // O item atual da vista é o do foco, venha ele das setas, do Tab, do controle ou do clique: a vista não o descarta ao rolar, e o foco
    // não se perde nem passa a outro jogo. Depois do foco: trocado antes, a vista o passaria ao item novo sem o motivo, e o anel não acenderia.
    readonly property Item _focado: Window.activeFocusItem
    on_FocadoChanged: {
        for (let p = _focado; p && vista; p = p.parent)
            if (p.parent === vista.contentItem) { if (typeof p.index === "number") vista.currentIndex = p.index; return }
    }

    aberto: !!seletor && seletor.aberto
    largura: 720
    altura: 620
    focoInicial: comBusca ? campoDeBusca : null
    onFecharPedido: if (seletor) seletor.fechar()
    onBuscaEditada: texto => { if (seletor) seletor.busca = texto }
    onBuscaConfirmada: if (seletor && seletor.buscarAgora) seletor.buscarAgora()

    Binding { target: campoDeBusca; property: "text"; value: base.seletor ? base.seletor.busca : ""; when: base.seletor !== null }

    CabecalhoDoDialogo {
        id: cabecalho
        objetoDoTitulo: base.prefixoDosObjetos + "Titulo"
        titulo: base.titulo
        sombra: base.rolado && !base.comBusca
        onFechar: base.fecharPedido()
    }

    Item {
        Layout.fillWidth: true
        implicitHeight: base.comBusca ? 46 : 0
        visible: base.comBusca
        z: 1

        CampoDeBusca {
            id: campoDeBusca
            objectName: base.prefixoDosObjetos + "Campo"
            x: Math.round((parent.width - width) / 2)
            y: 6
            width: Math.min(base.larguraDoCampo, parent.width - 2 * base.margemDoCampo)
            placeholderText: base.placeholder
            Accessible.name: base.nomeDaBusca
            onTextEdited: base.buscaEditada(text)
            onAccepted: base.buscaConfirmada()
            Keys.onDownPressed: {
                if (base.acimaDaVista !== campoDeBusca) base.acimaDaVista.forceActiveFocus(Qt.TabFocusReason)
                else base.moverFoco(0)
            }
        }
        SombraDeRolagem { ativa: base.rolado }
    }

    Item {
        id: faixaDoMeio
        Layout.fillWidth: true
        implicitHeight: childrenRect.height
        visible: children.length > 0
        z: 1  // a vista rola por baixo dela
    }

    Item {
        id: area
        Layout.fillWidth: true
        Layout.fillHeight: true

        PaginaDoSeletor {
            ativa: base.carregando && !base.vazio
            Girador {
                objectName: base.prefixoDosObjetos + "Carregando"
                anchors.centerIn: parent
                width: 32
                height: 32
                running: parent.visible
            }
        }
        PaginaDoSeletor {
            ativa: base.vazio
            EstadoVazio {
                objectName: base.prefixoDosObjetos + "Vazio"
                anchors.fill: parent
                icone: base.iconeDoVazio
                titulo: base.tituloDoVazio
                descricao: base.descricaoDoVazio
            }
        }
        PaginaDoSeletor {
            ativa: base.baixando
            TelaDeDownload {
                objectName: base.prefixoDosObjetos + "Baixando"
                anchors.centerIn: parent
                progresso: base.baixando ? base.seletor.progresso : -1
                texto: base.baixando ? base.seletor.textoDoProgresso : ""
                nomeDaBarra: base.prefixoDosObjetos + "Barra"
            }
        }
    }
}
