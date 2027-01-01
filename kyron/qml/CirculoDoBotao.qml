import QtQuick

// O círculo com o ícone no meio, nas cores de um botão redondo: só o desenho, sem clique nem foco.
Rectangle {
    id: circulo

    property string icone
    property bool sobre: false
    property bool apertado: false
    property int tamanho: 24

    width: tamanho
    height: tamanho
    radius: tamanho / 2
    color: apertado ? Tema.pressionado : sobre ? Tema.botaoSobre : Tema.botao
    Behavior on color { ColorAnimation { duration: Tema.duracaoCurta } }
    Icone { anchors.centerIn: parent; nome: circulo.icone }
}
