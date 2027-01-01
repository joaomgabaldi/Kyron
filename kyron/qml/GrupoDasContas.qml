import QtQuick

// O grupo "Contas" (Microsoft, Epic, EA e PlayStation), só desenha: o estado é do `contas` (kyron/modelos/contas.py). O nome da
// conta é texto de terceiros: PlainText.
Column {
    id: grupo
    objectName: "grupoDasContas"

    property var contas
    property bool comCabecalho: true

    width: parent ? parent.width : implicitWidth
    spacing: 6

    Text {
        objectName: "tituloDoGrupoDasContas"
        visible: grupo.comCabecalho
        width: parent.width
        text: grupo.contas.titulo
        textFormat: Text.PlainText
        color: Tema.texto
        font { family: Tema.fonte; pixelSize: Tema.corpo; weight: Tema.pesoForte }
        Accessible.role: Accessible.Heading
        Accessible.name: text
    }
    Text {
        objectName: "descricaoDoGrupoDasContas"
        visible: grupo.comCabecalho
        width: parent.width
        bottomPadding: 6
        text: grupo.contas.descricao
        textFormat: Text.PlainText
        wrapMode: Text.Wrap
        color: Tema.textoSecundario
        font { family: Tema.fonte; pixelSize: Tema.corpo }
    }

    component LinhaDaConta: LinhaDeBotoes {
        id: linha
        property string chave
        property var dados
        objectName: "conta_" + chave
        titulo: dados.titulo
        subtitulo: dados.subtitulo
        buscavel: true
        signal clicado()

        Botao {
            objectName: "botaoDaConta_" + linha.chave
            text: linha.dados.botao
            Accessible.name: linha.dados.botao + ", " + linha.dados.titulo
            onClicked: linha.clicado()
        }
    }

    GrupoDeLinhas {
        width: parent.width
        LinhaDaConta { chave: "microsoft"; dados: grupo.contas.microsoft; onClicado: grupo.contas.clicarMicrosoft() }
        LinhaDaConta { chave: "epic"; dados: grupo.contas.epic; onClicado: grupo.contas.clicarEpic() }
        LinhaDaConta { chave: "ea"; dados: grupo.contas.ea; onClicado: grupo.contas.clicarEa() }
        LinhaDaConta { chave: "playstation"; dados: grupo.contas.playstation; onClicado: grupo.contas.clicarPlaystation() }
    }
}
