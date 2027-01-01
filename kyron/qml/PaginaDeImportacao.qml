import QtQuick
import QtQuick.Dialogs

Column {
    id: pagina
    objectName: "paginaDeImportacao"

    width: parent ? parent.width : implicitWidth
    spacing: 24

    function escolherPasta() {
        if (carga.item) carga.item.open(); else carga.active = true
    }
    Loader {
        id: carga
        active: false
        sourceComponent: FolderDialog {
            onAccepted: preferencias.escolherPastaDosAtalhos(selectedFolder)
        }
        onLoaded: item.open()
    }

    GrupoDePreferencias {
        objectName: "grupoComportamentoDaImportacao"
        titulo: qsTr("Comportamento")

        InterruptorDaPreferencia { chave: "auto-import"; titulo: qsTr("Importar jogos automaticamente") }
        InterruptorDaPreferencia { chave: "remove-missing"; titulo: qsTr("Remover jogos desinstalados") }
        LinhaDeAcao {
            buscavel: true
            objectName: "linhaDosRemovidos"
            titulo: qsTr("Jogos removidos")
            subtitulo: qsTr("Restaure jogos que saíram da biblioteca ou exclua-os definitivamente.")
            quebraDoSubtitulo: Text.Wrap
            icone: "go-next"
            onAcionada: jogosRemovidos.abrir()
        }
    }

    GrupoDePreferencias {
        objectName: "grupoAtalhos"
        titulo: qsTr("Atalhos")
        descricao: qsTr("Importa atalhos de jogos (.lnk e .url) de uma pasta. Funciona com Steam, Epic, Ubisoft Connect, Xbox/Microsoft Store e outros.")
        separada: true

        // As filhas ficam fora da busca (`buscavel` falso): só as linhas de nível de grupo entram.
        LinhaExpansora {
            buscavel: true
            objectName: "interruptor-shortcuts"
            icone: "shortcuts-source"
            titulo: qsTr("Atalhos")
            checked: preferencias.valores["shortcuts"] === true
            onAlternado: preferencias.definir("shortcuts", checked)

            LinhaDeBotoes {
                objectName: "linhaDaPasta"
                titulo: qsTr("Pasta")
                subtitulo: preferencias.estado.pastaDosAtalhos || ""
                propriedade: true
                ativavel: botaoDaPasta
                Botao {
                    id: botaoDaPasta
                    objectName: "linhaDaPastaBotao"
                    estilo: "plano"
                    icone: "folder"
                    dica: qsTr("Selecionar pasta")
                    onClicked: pagina.escolherPasta()
                }
            }
            LinhaDeAlternancia {
                objectName: "interruptor-shortcuts-recursive"
                titulo: qsTr("Buscar em subpastas")
                checked: preferencias.valores["shortcuts-recursive"] === true
                onAlternado: preferencias.definir("shortcuts-recursive", checked)
            }
        }
    }
}
