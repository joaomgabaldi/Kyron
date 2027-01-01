import QtQuick

// A janela "Jogando {nome}" da sessão manual: sem moldura, com a barra própria, tamanho fixo. Posta pelo Python.
JanelaPropria {
    id: raiz
    objectName: "janelaDaSessao"

    property bool _posta: false

    title: sessao.tituloDaJanela
    larguraPedida: 360
    alturaPedida: 200
    barra { objectName: "barraDaJanelaDaSessao"; comMaximizar: false }
    transientParent: null
    flags: Qt.Window
    visible: true

    // O retângulo da janela só vale depois do primeiro quadro e da moldura removida.
    onFrameSwapped: {
        if (_posta) return
        _posta = true
        sessao.posicionarJanelaManual(raiz)
    }
    onClosing: sessao.janelaManualFechada()

    Botao {
        id: botao
        objectName: "botaoTermineiDaJanela"
        anchors { horizontalCenter: parent.horizontalCenter; verticalCenter: parent.verticalCenter; verticalCenterOffset: barra.altura / 2 }
        focus: true
        estilo: "sugestao"
        pilula: true
        text: qsTr("Já terminei de jogar")
        onClicked: sessao.janelaManualFechada()
    }
}
