import QtQuick
import QtQuick.Window

// Janela principal sem moldura: o QWindowKit cuida de borda, sombra e snap; a barra é nossa.
JanelaPropria {
    id: janela

    // Mica fica desligado até o usuário validar o visual no Windows dele.
    property bool usarMica: false
    property string tituloDaBarra: title
    // O que for declarado dentro de Principal vai para a área, por cima da barra: um modal cobre a barra; as páginas descem `alturaDoTopo`.
    default property alias conteudo: area.data
    // Botões da página na barra: `inicio` à esquerda, `fim` à direita (cada um chama
    // `agente.setHitTestVisible(item, true)`, senão o QWindowKit trata o clique como arrasto).
    property alias inicio: janela.barra.inicio
    property alias fim: janela.barra.fim
    readonly property int alturaDaBarra: barra.altura
    readonly property int larguraDoBotao: barra.larguraDoBotao
    readonly property int alturaDoTopo: telaCheia ? 0 : barra.altura
    property bool telaCheia: false
    // Com um modal na frente a barra não arrasta nem aciona nada (nem o Snap Layouts do maximizar).
    property bool barraTrancada: false
    // A saída do modal leva ~127 ms: a barra só sobe de novo depois, para não pular sobre o escurecimento.
    property bool _saindo: false
    onBarraTrancadaChanged: {
        _saindo = !barraTrancada && Tema.animacoes
        if (_saindo) fimDaSaida.restart()
    }
    Timer { id: fimDaSaida; interval: 140; onTriggered: janela._saindo = false }
    property bool sombraDaBarra: false
    property bool barraTransparente: false
    property bool lateralNaBarra: false
    property alias fundoDaBarra: janela.barra.fundo

    // A troca de página, igual para todas: a barra inteira (cor, coluna, fundo, botões e título) é da página e anda com ela.
    // A de verdade é sempre a da página a que se vai; a da página que se deixa é uma cópia do último quadro. Entrando, a barra
    // vem com a página, sobre a cópia; voltando, a cópia é que sai com a página, sobre a barra já pronta.
    property bool emTroca: false
    property bool entrando: false
    property real avancoDaTroca: 0
    property int bordaDaPagina: 0   // o x da página de cima
    property int recuoDaPagina: 0   // o x da página de baixo

    // São duas cópias: a que se mostra, parada, e a que acompanha a barra, pronta para a troca seguinte, que pode começar no meio
    // desta. Chamada no começo de toda troca, antes de o próximo quadro mostrar a barra nova.
    property int _copiaMostrada: 0
    property bool _copiaEmDia: false
    property bool _sombraDeAntes: false
    function guardarABarra() {
        _sombraDeAntes = sombraDaBarra
        if (!_copiaEmDia) return  // sem um quadro desde a última, a outra cópia ainda não tem o que mostrar
        _copiaMostrada = 1 - _copiaMostrada
        _copiaEmDia = false
    }
    Connections {
        target: janela
        enabled: !janela._copiaEmDia
        function onAfterAnimating() { janela._copiaEmDia = true }
    }

    color: usarMica ? "transparent" : Tema.fundo
    title: qsTr("Kyron")
    larguraPedida: 1170
    alturaPedida: 795
    larguraMinima: 360
    alturaMinima: 100
    larguraMaxima: 16777215
    alturaMaxima: 16777215
    comContorno: !telaCheia

    // Depois do `setup` e do tamanho, que são da base.
    Component.onCompleted: {
        if (agente && usarMica) agente.setWindowAttribute("mica", true)
        // Antes de mostrar: a janela só aparece desenhada, com as capas; opcional nos testes.
        if (typeof cortinaDaAbertura !== "undefined") cortinaDaAbertura.cobrir(janela)
        // Opcional nos testes: o lugar e o tamanho gravados ao fechar valem depois do inicial.
        const servico = typeof geometria === "undefined" ? null : geometria
        if (servico) servico.restaurar(janela)
    }

    barra {
        objectName: "barraDeTitulo"
        visible: !janela.telaCheia
        enabled: !janela.barraTrancada
        z: janela.barraTrancada || janela._saindo ? 0 : 1
        transform: Translate { x: !janela.emTroca ? 0 : janela.entrando ? janela.bordaDaPagina : janela.recuoDaPagina }
        titulo: janela.tituloDaBarra
        sombra: janela.sombraDaBarra
        transparente: janela.barraTransparente
        comLateral: janela.lateralNaBarra
        emTroca: janela.emTroca
        // Voltando, a sombra desta barra não passa por cima da página que sai.
        sombraCoberta: janela.emTroca && !janela.entrando ? janela.width - janela.bordaDaPagina + janela.recuoDaPagina : 0
    }

    Item {
        objectName: "barraDeAntes"
        x: janela.emTroca && !janela.entrando ? janela.bordaDaPagina : 0
        width: !janela.emTroca ? 0 : janela.entrando ? janela.bordaDaPagina : janela.width - janela.bordaDaPagina
        height: janela.barra.altura
        z: janela.barra.z
        visible: !janela.telaCheia
        enabled: false
        Item {
            anchors.fill: parent
            clip: true
            Repeater {
                model: 2
                ShaderEffectSource {
                    required property int index
                    readonly property bool mostrada: index === janela._copiaMostrada
                    objectName: mostrada ? "copiaDaBarra" : "copiaSeguinteDaBarra"
                    // A seguinte fica fora do recorte: acompanha a barra sem aparecer.
                    x: !mostrada ? parent.width : janela.entrando ? janela.recuoDaPagina : 0
                    width: janela.width
                    height: janela.barra.altura
                    sourceItem: janela.barra
                    live: !mostrada
                }
            }
        }
        // A sombra cai fora da barra, e a cópia não a tem.
        SombraDeRolagem { visible: janela.emTroca; ativa: janela._sombraDeAntes; imediata: true }
    }
    // Sobre as duas barras; a parte da sombra que cai nas páginas é da área.
    SombraDaTransicao {
        objectName: "sombraNaBarra"
        width: parent.width
        height: janela.barra.altura
        z: janela.barra.z
        visible: janela.emTroca && !janela.telaCheia
        borda: janela.bordaDaPagina
        avanco: janela.avancoDaTroca
    }

    Item {
        id: area
        objectName: "areaDaJanela"
        anchors.fill: parent
    }
}
