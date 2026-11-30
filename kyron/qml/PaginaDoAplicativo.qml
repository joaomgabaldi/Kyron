import QtQuick

Column {
    id: pagina
    objectName: "paginaDoAplicativo"

    readonly property QtObject servicoDeAtualizacao: typeof atualizador === "undefined" ? null : atualizador

    width: parent ? parent.width : implicitWidth
    spacing: 24

    GrupoDePreferencias {
        objectName: "grupoAtualizacoes"
        titulo: qsTr("Atualizações")

        LinhaDeBotoes {
            buscavel: true
            objectName: "linhaBuscarAtualizacoes"
            titulo: qsTr("Buscar atualizações")
            subtitulo: qsTr("Versão atual: %1").arg(pagina.servicoDeAtualizacao ? pagina.servicoDeAtualizacao.versao : "")

            Botao {
                objectName: "linhaBuscarAtualizacoesBotao"
                text: qsTr("Buscar")
                enabled: !pagina.servicoDeAtualizacao || !pagina.servicoDeAtualizacao.buscando
                onClicked: {
                    if (pagina.servicoDeAtualizacao) pagina.servicoDeAtualizacao.buscarAgora()
                    else aplicativo.avisar(qsTr("Não foi possível buscar atualizações"))
                }
            }
        }
    }

    GrupoDePreferencias {
        objectName: "grupoZonaDePerigo"
        titulo: qsTr("Zona de perigo")
        separada: true

        LinhaDeBotao {
            buscavel: true
            objectName: "linhaRedefinir"
            titulo: qsTr("Redefinir Kyron")
            destrutivo: true
            onAcionada: preferencias.backup.redefinir()
        }
    }
}
