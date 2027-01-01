import QtQuick

// O seletor de capa ou de logo do SteamGridDB: só desenha; a busca, as miniaturas e o download são do `seletor`.
SeletorBase {
    id: seletorDeImagens

    property string rotuloDoAtalho
    property string dicaDoAtalho
    property bool atalhoAlterna: false
    // Logo: células de 323x110, uma ou duas por linha. Capa: 200x210, de duas a quatro.
    property bool horizontal: false

    readonly property int larguraDaCelula: horizontal ? 323 : Math.max(140, Math.min(200, Math.floor((larguraDaArea - 36) / 2)))
    readonly property int colunas: Math.max(horizontal ? 1 : 2,
        Math.min(horizontal ? 2 : 4, Math.floor((larguraDaArea - 24 + 12) / ((horizontal ? 323 : 200) + 12))))

    signal atalhoClicado()

    carregando: seletor.buscando && grade.vista.count === 0
    iconeDoVazio: "image-x-generic"
    focoInicial: botaoDoAtalho.enabled ? botaoDoAtalho : campo
    vista: grade.vista

    fim: [
        Botao {
            id: botaoDoAtalho
            objectName: seletorDeImagens.objectName + "Atalho"
            text: seletorDeImagens.rotuloDoAtalho
            checkable: seletorDeImagens.atalhoAlterna
            checked: seletorDeImagens.atalhoAlterna && seletorDeImagens.seletor.animadas
            dica: seletorDeImagens.dicaDoAtalho
            Accessible.name: dica
            onClicked: seletorDeImagens.atalhoClicado()
        }
    ]

    GradeDoSeletor {
        id: grade
        dono: seletorDeImagens
        colunas: seletorDeImagens.colunas
        larguraDaCelula: seletorDeImagens.larguraDaCelula
        alturaDaCelula: seletorDeImagens.horizontal ? 110 : 210
        comSombra: !seletorDeImagens.horizontal
        inteira: seletorDeImagens.horizontal
        nomeDaMiniatura: qsTr("Miniatura %1")
    }
}
