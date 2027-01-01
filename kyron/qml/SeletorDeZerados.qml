import QtQuick
import QtQuick.Controls.Basic

// "Adicionar a Jogos Zerados": busca na Steam e lista dos desinstalados (ou dos resultados). Nome de jogo e aviso, texto de terceiros, em PlainText.
SeletorBase {
    id: seletorDeZerados
    objectName: "seletorDeZerados"
    prefixoDosObjetos: "zerados"

    property QtObject modelo

    // Quem veio marcar os jogos antigos costuma ter vários: escolhido um, a lista nova fica onde a de antes estava e, pelo teclado, o foco
    // vai à linha que tomou o lugar.
    function escolher(indice, chave, peloTeclado) {
        const vista = lista.vista, y = vista.contentY - vista.originY
        modelo.escolher(chave)
        if (vista.count === 0) { campo.forceActiveFocus(Qt.TabFocusReason); return }
        vista.positionViewAtIndex(Math.min(indice, vista.count - 1), ListView.Contain)
        vista.contentY = vista.originY + Math.max(-vista.topMargin, Math.min(y, vista.contentHeight + vista.bottomMargin - vista.height))
        if (peloTeclado) moverFoco(Math.min(indice, vista.count - 1), 1)
    }

    aberto: !!modelo && modelo.aberto
    largura: 460
    altura: 520
    titulo: qsTr("Adicionar a Jogos Zerados")
    placeholder: qsTr("Buscar na Steam")
    nomeDaBusca: qsTr("Buscar na Steam")
    larguraDoCampo: 10000
    margemDoCampo: 12
    carregando: !!modelo && modelo.estado === "carregando"
    vazio: !!modelo && modelo.estado === "vazio"
    iconeDoVazio: "object-select"
    tituloDoVazio: qsTr("Nenhum jogo disponível")
    descricaoDoVazio: qsTr("Busque um jogo na Steam para adicioná-lo.")
    vista: lista.vista
    onFecharPedido: modelo.fechar()
    // A busca na Steam só começa com Enter (a loja limita as requisições); apagar o campo volta aos desinstalados.
    onBuscaEditada: texto => { modelo.mudouBusca(texto); if (texto.trim() === "") lista.irAoTopo() }
    onBuscaConfirmada: modelo.buscar(campo.text)
    onAbertoChanged: if (aberto) campo.text = ""

    ListaDoSeletor {
        id: lista
        dono: seletorDeZerados
        larguraMaxima: 600
        model: seletorDeZerados.modelo ? seletorDeZerados.modelo.linhas : []
        cabeca: Text {
            objectName: "zeradosAviso"
            width: parent.width
            visible: text !== ""
            text: seletorDeZerados.modelo ? seletorDeZerados.modelo.aviso : ""
            textFormat: Text.PlainText
            wrapMode: Text.Wrap
            color: Tema.textoSecundario
            font { family: Tema.fonte; pixelSize: Tema.corpo }
        }
        delegate: ListaDoSeletor.Linha {
            required property var modelData
            objectName: "zeradosLinha" + index
            titulo: modelData.titulo
            subtitulo: modelData.subtitulo
            icone: modelData.ativa ? "list-add" : ""
            enabled: modelData.ativa
            onAcionada: seletorDeZerados.escolher(index, modelData.chave, botaoDaLinha.visualFocus)
        }
    }
}
