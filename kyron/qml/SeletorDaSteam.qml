import QtQuick

// O seletor do jogo da Steam: só desenha; a busca e a escolha são do `seletor`.
SeletorBase {
    id: seletorDaSteam

    largura: 560
    altura: 520
    titulo: qsTr("Escolher jogo na Steam")
    vista: lista.vista

    ListaDoSeletor {
        id: lista
        dono: seletorDaSteam
        model: seletorDaSteam.seletor
        delegate: ListaDoSeletor.Linha {
            required property string nome
            required property string appid
            required property string ano
            objectName: seletorDaSteam.objectName + "Linha" + index
            titulo: nome
            subtitulo: ano !== "" ? qsTr("ID na Steam: %1 (%2)").arg(appid).arg(ano) : qsTr("ID na Steam: %1").arg(appid)
            icone: "go-next"
            dica: ""
            onAcionada: seletorDaSteam.seletor.escolher(index)
        }
    }
}
