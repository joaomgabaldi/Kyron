import QtQuick

Column {
    id: pagina
    objectName: "paginaDoControle"

    // Sem 3D o Big Picture não abre: as duas linhas dele dizem por quê no lugar do subtítulo.
    readonly property string sem3d: preferencias.estado.subtituloSem3d || ""

    width: parent ? parent.width : implicitWidth
    spacing: 24

    GrupoDePreferencias {
        objectName: "grupoControle"
        titulo: qsTr("Controle")

        InterruptorDaPreferencia {
            chave: "gamepad"
            titulo: qsTr("Usar controle Xbox")
            subtitulo: qsTr("Permite navegar no aplicativo com um controle")
        }
        InterruptorDaPreferencia {
            chave: "gamepad-rumble"
            titulo: qsTr("Vibração")
            subtitulo: qsTr("Vibra ao mover a seleção, ao chegar ao fim da lista e ao iniciar um jogo")
            enabled: preferencias.estado.rumbleAtivo === true
        }
    }

    GrupoDePreferencias {
        objectName: "grupoBigPicture"
        titulo: qsTr("Big Picture")

        InterruptorDaPreferencia {
            chave: "big-picture-ao-conectar"
            titulo: qsTr("Abrir o Big Picture ao conectar um controle")
            subtitulo: pagina.sem3d !== "" ? pagina.sem3d : qsTr("Abre o Big Picture ao iniciar o aplicativo com um controle conectado ou ao conectar um controle na biblioteca")
            enabled: preferencias.estado.bigPictureAtivo === true
        }
        InterruptorDaPreferencia {
            chave: "big-picture-som"
            titulo: qsTr("Som ao trocar de capa")
            subtitulo: pagina.sem3d !== "" ? pagina.sem3d : qsTr("Toca um clique curto a cada capa no Big Picture")
            enabled: preferencias.estado.somDoBigPictureAtivo === true
        }
    }
}
