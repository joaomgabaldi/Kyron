import QtQuick

// "Mesclar versões": busca entre os jogos do PC e do PlayStation o que é o mesmo do jogo aberto; escolhido, os tempos se
// somam e o status, a nota e a anotação passam a ser um só (`tempoDeJogo.mesclar`). Se isso troca algo preenchido, quem abriu
// pergunta antes (`conflito`). Nome de jogo é texto de terceiros: PlainText.
SeletorBase {
    id: dialogo
    objectName: "dialogoMesclarVersoes"
    prefixoDosObjetos: "mesclar"

    property string chave
    property var candidatos: []
    property bool haMais: false

    // `vencedor`: de quem são os valores que passam a valer.
    signal conflito(string item, string com, string vencedor)

    function buscar(texto) {
        const achados = tempoDeJogo.candidatos(texto)
        candidatos = achados.jogos
        haMais = achados.haMais
        lista.irAoTopo()
    }
    function abrir(chaveDoJogo) {
        chave = chaveDoJogo
        campo.text = ""
        buscar("")
        aberto = true
    }

    largura: 460
    altura: 520
    titulo: qsTr("Mesclar versões")
    larguraDoCampo: 10000
    margemDoCampo: 12
    vazio: candidatos.length === 0
    iconeDoVazio: ""
    tituloDoVazio: qsTr("Nenhum jogo encontrado")
    descricaoDoVazio: qsTr("Busque pelo nome do outro jogo.")
    vista: lista.vista
    onFecharPedido: aberto = false
    onBuscaEditada: texto => buscar(texto)

    component Explicacao: Text {
        width: parent.width
        textFormat: Text.PlainText
        wrapMode: Text.Wrap
        color: Tema.textoSecundario
        font { family: Tema.fonte; pixelSize: Tema.corpo }
    }

    ListaDoSeletor {
        id: lista
        dono: dialogo
        larguraMaxima: Infinity
        model: dialogo.candidatos
        cabeca: [
            Explicacao { text: qsTr("Escolha o jogo que é outra versão deste. O tempo das duas versões passa a ser somado.") },
            Explicacao {
                objectName: "mesclarExplicacao"
                text: qsTr("Se uma delas for do PlayStation, as duas passam a ter o mesmo status, a mesma nota e a mesma anotação. Se forem diferentes, valem os do PC ou, sem versão do PC, os do PS5. Entre dois jogos do PC, só o tempo é somado.")
            }
        ]
        pe: Explicacao {
            objectName: "mesclarHaMais"
            visible: dialogo.haMais
            text: qsTr("Há mais jogos do que os exibidos. Refine a busca para encontrá-los.")
        }
        delegate: ListaDoSeletor.Linha {
            required property var modelData
            objectName: "mesclarLinha" + index
            titulo: modelData.nome
            subtitulo: modelData.plataforma !== "" ? modelData.plataforma : qsTr("PC")
            icone: "list-add"
            onAcionada: {
                const com = modelData.chave, vencedor = tempoDeJogo.conflitoDaMescla(dialogo.chave, com)
                dialogo.aberto = false
                if (vencedor !== "") dialogo.conflito(dialogo.chave, com, vencedor)
                else tempoDeJogo.mesclar(dialogo.chave, com)
            }
        }
    }
}
