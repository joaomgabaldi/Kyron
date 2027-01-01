import QtQuick
import QtQuick.Window

// A janela "Tarefas em andamento": de topo, sem moldura, não modal; posta pelo Python acima do botão (`alvo`), depois do
// primeiro quadro. `painelDasTarefas` vem do contexto.
JanelaPropria {
    id: raiz
    objectName: "janelaDasTarefas"

    property Item alvo: null
    property bool pronta: false

    property real larguraDoConteudo: 0
    larguraPedida: Math.max(360, larguraDoConteudo + 48)

    title: qsTr("Tarefas em andamento")
    alturaPedida: Math.max(barra.altura + conteudo.implicitHeight, aviso.aberto ? aviso._alturaPedida + 2 * aviso.margemV : 0)
    barra { objectName: "barraDasTarefas"; comMaximizar: false }
    opacity: pronta ? 1 : 0
    transientParent: null
    flags: Qt.Window
    visible: true

    function medir() {
        var maior = 0
        for (var i = 0; i < repetidor.count; ++i) {
            var bloco = repetidor.itemAt(i)
            if (bloco) maior = Math.max(maior, bloco.larguraDoNome)
        }
        larguraDoConteudo = maior
    }

    onFrameSwapped: {
        if (pronta) return
        if (alvo) {
            var ponto = alvo.mapToGlobal(0, 0)
            painelDasTarefas.posicionar(raiz, ponto.x, ponto.y, alvo.width, alvo.height)
        }
        pronta = true
    }
    // Com a principal escondida, fechar esta encerra o app; com o aviso aberto, libera o erro inesperado já (se o
    // fechamento for recusado, o `onDispensado` nunca viria).
    onClosing: { painelDasTarefas.avisoFechado(); painelDasTarefas.janelaFechada() }

    Connections {
        target: painelDasTarefas
        function onFrente() {
            if (raiz.visibility === Window.Minimized) raiz.showNormal()
            raiz.raise()
            raiz.requestActivate()
        }
        function onAvisoPedido(titulo, corpo) {
            aviso.abrir(titulo, corpo, [], "")
            raiz.raise()
            raiz.requestActivate()
        }
    }

    Item {
        anchors.fill: parent
        focus: true
        Keys.onEscapePressed: raiz.close()
    }

    Column {
        id: conteudo
        x: 24
        y: barra.altura
        width: parent.width - 48
        topPadding: 12
        bottomPadding: 24
        spacing: 18

        Repeater {
            id: repetidor
            model: painelDasTarefas.lista
            onItemAdded: raiz.medir()
            onItemRemoved: raiz.medir()
            delegate: Column {
                id: bloco
                required property string nome
                required property int feitos
                required property int total
                width: conteudo.width
                spacing: 6
                readonly property real larguraDoNome: nomeDaTarefa.implicitWidth

                Text {
                    id: nomeDaTarefa
                    objectName: "nomeDaTarefa"
                    readonly property bool textoPuro: textFormat === Text.PlainText
                    width: parent.width
                    text: bloco.nome
                    textFormat: Text.PlainText
                    wrapMode: Text.NoWrap
                    onImplicitWidthChanged: raiz.medir()
                    color: Tema.texto
                    font { family: Tema.fonte; pixelSize: Tema.corpo; weight: Tema.pesoForte }
                }
                Text {
                    objectName: "contagemDaTarefa"
                    text: qsTr("%1 de %2").arg(bloco.feitos).arg(bloco.total)
                    textFormat: Text.PlainText
                    color: Tema.textoSecundario
                    font { family: Tema.fonte; pixelSize: Tema.corpo }
                }
                BarraDeProgresso {
                    objectName: "barraDaTarefa"
                    width: parent.width
                    value: bloco.total > 0 ? bloco.feitos / bloco.total : 0
                    Accessible.name: bloco.nome
                    Accessible.role: Accessible.ProgressBar
                    readonly property string nomeAcessivel: Accessible.name
                    readonly property string papelAcessivel: Accessible.role === Accessible.ProgressBar ? "ProgressBar" : ""
                }
            }
        }

        Text {
            objectName: "avisoDeVazio"
            width: parent.width
            horizontalAlignment: Text.AlignHCenter
            visible: painelDasTarefas.quantas === 0
            text: qsTr("Nenhuma tarefa em andamento")
            textFormat: Text.PlainText
            color: Tema.textoSecundario
            font { family: Tema.fonte; pixelSize: Tema.corpo }
        }
    }

    DialogoDeAviso {
        id: aviso
        objectName: "avisoNaJanelaDasTarefas"
        onDispensado: painelDasTarefas.avisoFechado()
    }
}
