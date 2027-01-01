import QtQuick
import QtQuick.Controls.Basic

Button {
    id: botao

    property string icone
    property string dica
    // O ícone gira (trabalho em andamento).
    property bool girando: false
    property alias balao: balao

    hoverEnabled: true
    focusPolicy: Qt.StrongFocus
    implicitWidth: 34
    implicitHeight: 34
    padding: 0
    Accessible.name: dica
    Keys.onReturnPressed: click()
    Keys.onEnterPressed: click()

    contentItem: Item {
        Icone {
            id: glifo
            anchors.centerIn: parent
            nome: botao.icone
            cor: "white"
            opacity: 0.9
        }
        RotationAnimator {
            objectName: "giroDoBotao"
            target: glifo
            from: 0
            to: 360
            duration: 1200
            loops: Animation.Infinite
            running: botao.girando && Tema.animacoes
            onRunningChanged: if (!running) glifo.rotation = 0
        }
    }
    background: Rectangle {
        radius: width / 2
        color: botao.down ? Qt.rgba(0.25, 0.25, 0.25, 0.65) : botao.hovered ? Qt.rgba(0.15, 0.15, 0.15, 0.65) : Qt.rgba(0, 0, 0, 0.65)
        Behavior on color { ColorAnimation { duration: Tema.duracaoCurta } }
        AnelDeFoco { ativo: botao.visualFocus; raio: parent.radius }
    }

    Dica { id: balao; texto: botao.dica; ativa: botao.hovered; someAoClicar: true }
}
