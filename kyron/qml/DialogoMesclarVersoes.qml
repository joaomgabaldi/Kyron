import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts

// "Mesclar versões": busca entre os jogos do PC e do PlayStation o que é o mesmo do jogo aberto; escolhido, os tempos se
// somam e o status, a nota e a anotação passam a ser um só (`tempoDeJogo.mesclar`). Se isso troca algo preenchido, quem abriu
// pergunta antes (`conflito`). Nome de jogo é texto de terceiros: PlainText.
SeletorBase {
    id: dialogo
    objectName: "dialogoMesclarVersoes"
    prefixoDosObjetos: "mesclar"

    property string chave
    property var candidatos: []

    // `vencedor`: de quem são os valores que passam a valer.
    signal conflito(string item, string com, string vencedor)

    function abrir(chaveDoJogo) {
        chave = chaveDoJogo
        campo.text = ""
        candidatos = tempoDeJogo.candidatos("")
        aberto = true
    }
    function moverFoco(indice) {
        if (indice < 0) { campo.forceActiveFocus(Qt.BacktabFocusReason); return }
        const linha = linhas.itemAt(indice)
        if (!linha) return
        const topo = linha.mapToItem(lista.contentItem, 0, 0).y
        if (topo < lista.contentY) lista.contentY = Math.max(0, topo - 12)
        else if (topo + linha.height > lista.contentY + lista.height) lista.contentY = topo + linha.height - lista.height + 12
        linha.botaoDaLinha.forceActiveFocus(Qt.TabFocusReason)
    }

    largura: 460
    altura: 520
    titulo: qsTr("Mesclar versões")
    larguraDoCampo: 10000
    margemDoCampo: 12
    rolado: lista.contentY > 0
    onFecharPedido: aberto = false
    onBuscaEditada: texto => candidatos = tempoDeJogo.candidatos(texto)
    onSetaParaBaixo: moverFoco(0)

    Item {
        Layout.fillWidth: true
        Layout.fillHeight: true

        EstadoVazio {
            objectName: "mesclarVazio"
            anchors.fill: parent
            visible: dialogo.candidatos.length === 0
            titulo: qsTr("Nenhum jogo encontrado")
            descricao: qsTr("Busque pelo nome do outro jogo.")
        }

        Flickable {
            id: lista
            objectName: "mesclarLista"
            anchors.fill: parent
            visible: dialogo.candidatos.length > 0
            contentWidth: width
            contentHeight: conteudo.height + 24
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            ScrollBar.vertical: BarraDeRolagem {}
            RolagemPorMola { alvo: lista; ativa: Tema.animacoes }
            RolagemDaRoda { alvo: lista; ativa: !Tema.animacoes }

            Column {
                id: conteudo
                x: (lista.width - width) / 2
                y: 12
                width: lista.width - 24
                spacing: 12

                component Explicacao: Text {
                    width: conteudo.width
                    textFormat: Text.PlainText
                    wrapMode: Text.Wrap
                    color: Tema.textoSecundario
                    font { family: Tema.fonte; pixelSize: Tema.corpo }
                }
                Explicacao { text: qsTr("Escolha o jogo que é outra versão deste. O tempo das duas versões passa a ser somado.") }
                Explicacao {
                    objectName: "mesclarExplicacao"
                    text: qsTr("Se uma delas for do PlayStation, as duas passam a ter o mesmo status, a mesma nota e a mesma anotação. Se forem diferentes, valem os do PC ou, sem versão do PC, os do PS5. Entre dois jogos do PC, só o tempo é somado.")
                }
                GrupoDeLinhas {
                    width: parent.width
                    Repeater {
                        id: linhas
                        model: dialogo.candidatos
                        delegate: LinhaDeAcao {
                            required property int index
                            required property var modelData
                            objectName: "mesclarLinha" + index
                            titulo: modelData.nome
                            subtitulo: modelData.plataforma !== "" ? modelData.plataforma : qsTr("PC")
                            icone: "list-add"
                            Keys.onDownPressed: dialogo.moverFoco(index + 1)
                            Keys.onUpPressed: dialogo.moverFoco(index - 1)
                            onAcionada: {
                                const com = modelData.chave, vencedor = tempoDeJogo.conflitoDaMescla(dialogo.chave, com)
                                dialogo.aberto = false
                                if (vencedor !== "") dialogo.conflito(dialogo.chave, com, vencedor)
                                else tempoDeJogo.mesclar(dialogo.chave, com)
                            }
                        }
                    }
                }
            }
        }
    }
}
