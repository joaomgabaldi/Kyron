import QtQuick
import QtQuick.Window

// A base de toda janela do app: sem a moldura do Windows, com a barra própria (`barra`) e o contorno, preparada pelo
// QWindowKit. Quem herda dá o tamanho em `larguraPedida` e `alturaPedida`; os limites são esse mesmo tamanho (janela fixa), a não
// ser que dê outros. Ligadas ao conteúdo, e não ao `height`: o limite lido de volta travaria a janela na altura de antes.
Window {
    id: propria

    // Os testes rodam sem a ponte do QWindowKit (qwk_ponte.dll): sem agente, a barra é só um desenho.
    property bool semAgente: false
    readonly property QtObject agente: carga.item
    // Só depois do `setup`: o QWindowKit falha ao registrar itens antes dele.
    property bool agentePronto: false
    property real larguraPedida: 360
    property real alturaPedida: 200
    property real larguraMinima: larguraPedida
    property real larguraMaxima: larguraPedida
    property real alturaMinima: alturaPedida
    property real alturaMaxima: alturaPedida
    property bool comContorno: true
    property alias barra: barraPropria

    width: larguraPedida
    height: alturaPedida
    minimumWidth: larguraMinima
    maximumWidth: larguraMaxima
    minimumHeight: alturaMinima
    maximumHeight: alturaMaxima
    color: Tema.fundo

    // Tamanho e limites de novo depois do `setup`, que os sobrescreve.
    Component.onCompleted: {
        if (agente) {
            agente.setup(propria)
            agente.setWindowAttribute("dark-mode", true)
            barraPropria.ligarAgente()
            agentePronto = true
        }
        width = Qt.binding(() => larguraPedida)
        height = Qt.binding(() => alturaPedida)
        minimumWidth = Qt.binding(() => larguraMinima)
        maximumWidth = Qt.binding(() => larguraMaxima)
        minimumHeight = Qt.binding(() => alturaMinima)
        maximumHeight = Qt.binding(() => alturaMaxima)
    }

    Loader {
        id: carga
        active: !propria.semAgente
        source: "AgenteDaJanela.qml"
    }

    BarraDeTitulo {
        id: barraPropria
        anchors { top: parent.top; left: parent.left; right: parent.right }
        janela: propria
        agente: propria.agente
        titulo: propria.title
    }

    Rectangle {
        objectName: "contornoDaJanela"
        anchors.fill: parent
        z: 1000
        enabled: false
        visible: propria.comContorno && propria.visibility === Window.Windowed
        radius: 8
        color: "transparent"
        border { width: 1; color: Tema.contorno }
    }
}
