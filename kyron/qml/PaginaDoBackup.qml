import QtQuick
import QtCore
import QtQuick.Dialogs

Column {
    id: pagina
    objectName: "paginaDoBackup"

    readonly property bool saves: preferencias.estado.savesDisponiveis === true

    width: parent ? parent.width : implicitWidth
    spacing: 24

    // Criados só ao clicar: os seletores nativos não precisam existir antes. Sem título próprio: o Windows mostra o padrão dele.
    function abrir(carga) {
        if (carga.item) carga.item.open(); else carga.active = true
    }
    // O nome do dia na pasta Documentos (um nome solto abriria o seletor na pasta do aplicativo), relido a cada abertura.
    function sugestaoDoBackup() {
        return StandardPaths.writableLocation(StandardPaths.DocumentsLocation) + "/" + preferencias.backup.nomeDoArquivo
    }
    function abrirSalvar() {
        if (cargaDoSalvar.item) cargaDoSalvar.item.selectedFile = sugestaoDoBackup()
        abrir(cargaDoSalvar)
    }
    Loader {
        id: cargaDoSalvar
        active: false
        visible: false  // sem isto o `Column` soma um espaço vazio por Loader
        sourceComponent: FileDialog {
            fileMode: FileDialog.SaveFile
            nameFilters: [qsTr("Backup do Kyron (*.zip)")]
            selectedFile: pagina.sugestaoDoBackup()
            onAccepted: preferencias.backup.exportar(selectedFile)
        }
        onLoaded: item.open()
    }
    Loader {
        id: cargaDoAbrir
        active: false
        visible: false  // sem isto o `Column` soma um espaço vazio por Loader
        sourceComponent: FileDialog {
            fileMode: FileDialog.OpenFile
            nameFilters: [qsTr("Backup do Kyron (*.zip)")]
            onAccepted: preferencias.backup.importar(selectedFile)
        }
        onLoaded: item.open()
    }
    Loader {
        id: cargaDaPasta
        active: false
        visible: false  // sem isto o `Column` soma um espaço vazio por Loader
        sourceComponent: FolderDialog {
            onAccepted: preferencias.backup.escolherPastaDosSaves(selectedFolder)
        }
        onLoaded: item.open()
    }

    // Dito antes de exportar, e não depois.
    readonly property string avisoDasChaves: qsTr("O arquivo contém chaves de acesso a serviços e aos dispositivos de iluminação. Não o compartilhe.")

    GrupoDePreferencias {
        objectName: "grupoDaBibliotecaNoBackup"
        titulo: qsTr("Biblioteca")
        separada: true
        descricao: (pagina.saves
            ? qsTr("Salve em um arquivo .zip a biblioteca completa, as cópias dos saves dos jogos e todas as configurações. A restauração substitui a biblioteca, as configurações e as cópias dos saves pelas do backup. Para devolver os saves aos jogos, use “Restaurar saves de todos os jogos”.")
            : qsTr("Salve em um arquivo .zip a biblioteca completa e todas as configurações. A restauração substitui a biblioteca e as configurações atuais pelas do backup.")) + "\n" + pagina.avisoDasChaves

        LinhaDeBotao {
            buscavel: true
            objectName: "linhaExportarBackup"
            titulo: qsTr("Exportar para arquivo")
            onAcionada: pagina.abrirSalvar()
        }
        LinhaDeBotao {
            buscavel: true
            objectName: "linhaImportarBackup"
            titulo: qsTr("Importar de arquivo")
            onAcionada: pagina.abrir(cargaDoAbrir)
        }
    }

    GrupoDePreferencias {
        objectName: "grupoDasCopias"

        LinhaDeAcao {
            buscavel: true
            objectName: "linhaDasCopias"
            titulo: qsTr("Cópias da biblioteca")
            subtitulo: qsTr("Criadas automaticamente antes de cada importação que altera a biblioteca. Não incluem imagens.")
            quebraDoSubtitulo: Text.Wrap
            icone: preferencias.backup.copiasAbertas ? "pan-up" : "pan-down"
            onAcionada: preferencias.backup.alternarCopias()
        }
        LinhaDoGrupo {
            objectName: "semCopias"
            aparece: preferencias.backup.copiasAbertas && preferencias.backup.copias.length === 0
            titulo: qsTr("Nenhuma cópia disponível.")
        }
        Repeater {
            model: preferencias.backup.copias
            delegate: LinhaDeBotoes {
                id: copia
                required property var modelData
                objectName: "copia-" + modelData.nome
                titulo: modelData.quando
                subtitulo: modelData.jogos
                Botao {
                    objectName: "botaoRestaurarCopia"
                    text: qsTr("Restaurar")
                    Accessible.description: copia.modelData.quando
                    onClicked: preferencias.backup.restaurarCopia(copia.modelData.nome)
                }
            }
        }
    }

    GrupoDePreferencias {
        objectName: "grupoSaves"
        titulo: qsTr("Saves")

        LinhaDeBotoes {
            buscavel: true
            aparece: pagina.saves
            objectName: "linhaPastaDosSaves"
            titulo: qsTr("Pasta dos saves")
            subtitulo: preferencias.backup.pastaDosSaves
            quebraDoSubtitulo: Text.WrapAnywhere
            enabled: !preferencias.backup.trocandoPasta

            Botao {
                objectName: "linhaPastaDosSavesBotaoSecundario"
                text: qsTr("Usar a padrão")
                enabled: !preferencias.backup.pastaPadrao
                onClicked: preferencias.backup.usarPastaPadrao()
            }
            Botao {
                objectName: "linhaPastaDosSavesBotao"
                text: qsTr("Escolher")
                onClicked: pagina.abrir(cargaDaPasta)
            }
        }
        LinhaDeBotao {
            buscavel: true
            aparece: pagina.saves
            objectName: "linhaRestaurarSaves"
            titulo: qsTr("Restaurar saves de todos os jogos")
            onAcionada: preferencias.backup.restaurarTodos()
        }
    }
}
