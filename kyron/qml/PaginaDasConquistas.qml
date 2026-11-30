import QtQuick

Column {
    id: pagina
    objectName: "paginaDasConquistas"

    width: parent ? parent.width : implicitWidth
    spacing: 24

    // A caixa se ajusta à maior das opções, em qualquer idioma.
    readonly property var opcoesDeCanto: [qsTr("Canto superior esquerdo"), qsTr("Canto superior direito"), qsTr("Canto inferior esquerdo"), qsTr("Canto inferior direito")]
    TextMetrics { id: medidaDoCanto0; font { family: Tema.fonte; pixelSize: 14 } text: opcoesDeCanto[0] }
    TextMetrics { id: medidaDoCanto1; font { family: Tema.fonte; pixelSize: 14 } text: opcoesDeCanto[1] }
    TextMetrics { id: medidaDoCanto2; font { family: Tema.fonte; pixelSize: 14 } text: opcoesDeCanto[2] }
    TextMetrics { id: medidaDoCanto3; font { family: Tema.fonte; pixelSize: 14 } text: opcoesDeCanto[3] }
    readonly property real larguraDoMaiorCanto: Math.max(medidaDoCanto0.width, medidaDoCanto1.width, medidaDoCanto2.width, medidaDoCanto3.width)

    GrupoDePreferencias {
        objectName: "grupoDaChaveDaSteam"
        titulo: qsTr("Steam Web API")
        // Texto nosso, com o único link (só http/https chega ao navegador, em `abrirEndereco`).
        descricao: qsTr('Informe a chave da Steam Web API. <a href="https://steamcommunity.com/dev/apikey">Obtenha aqui</a>.')
        descricaoRica: true
        onLinkAcionado: endereco => preferencias.abrirEndereco(endereco)

        LinhaDeTexto {
            buscavel: true
            objectName: "campoDaChaveDaSteam"
            titulo: qsTr("Chave da API")
            text: preferencias.valores["conquistas-chave-steam"] || ""
            onEditado: preferencias.definirTexto("conquistas-chave-steam", text)
        }
    }

    GrupoDePreferencias {
        objectName: "grupoExibicao"
        titulo: qsTr("Exibição")

        InterruptorDaPreferencia {
            chave: "conquistas-mostrar-ocultas"
            titulo: qsTr("Mostrar descrição das conquistas ocultas")
            subtitulo: qsTr("Exibe o nome e a descrição das conquistas ocultas ainda não desbloqueadas")
        }
    }

    GrupoDePreferencias {
        objectName: "grupoDuranteOJogo"
        titulo: qsTr("Durante o jogo")

        InterruptorDaPreferencia {
            chave: "conquistas-aviso"
            titulo: qsTr("Mostrar aviso durante o jogo")
            subtitulo: qsTr("Exibe um aviso por cima do jogo ao desbloquear uma conquista. Nos jogos da Steam, aparece o aviso da própria Steam.")
        }
        InterruptorDaPreferencia {
            chave: "conquistas-aviso-som"
            titulo: qsTr("Tocar som com o aviso")
            subtitulo: qsTr("Reproduz um som quando o aviso aparece")
            enabled: preferencias.estado.avisoAtivo === true
        }
        LinhaDeNumero {
            buscavel: true
            objectName: "linhaDoVolumeDoAviso"
            titulo: qsTr("Volume do som (%)")
            de: 10
            ate: 100
            passo: 5
            pagina: 10
            value: preferencias.valores["conquistas-aviso-som-volume"] || 100
            enabled: preferencias.estado.volumeDoAvisoAtivo === true
            onAlterado: valor => preferencias.definir("conquistas-aviso-som-volume", valor)
        }
        LinhaDeEscolha {
            buscavel: true
            objectName: "linhaDaPosicaoDoAviso"
            titulo: qsTr("Posição do aviso")
            larguraDaCaixa: Math.ceil(larguraDoMaiorCanto) + 70
            model: opcoesDeCanto
            currentIndex: preferencias.estado.posicaoDoAviso || 0 // o estado chega depois de a tela abrir
            enabled: preferencias.estado.avisoAtivo === true
            onEscolhido: indice => preferencias.escolherPosicaoDoAviso(indice)
        }
        LinhaDeBotao {
            buscavel: true
            objectName: "linhaDoExemplo"
            titulo: qsTr("Mostrar um aviso de exemplo")
            onAcionada: preferencias.mostrarAvisoDeExemplo()
        }
    }

    GrupoDePreferencias {
        objectName: "grupoIluminacaoDasConquistas"
        titulo: qsTr("Iluminação")

        InterruptorDaPreferencia {
            chave: "conquistas-iluminacao"
            titulo: qsTr("Piscar a iluminação inteligente")
            subtitulo: qsTr("Os dispositivos piscam ao desbloquear uma conquista")
        }
        LinhaDeCor {
            buscavel: true
            objectName: "linhaDaCorDoAlerta"
            titulo: qsTr("Cor do alerta")
            subtitulo: qsTr("A cor da iluminação inteligente ao desbloquear uma conquista")
            cor: preferencias.fitas.corDoPulso
            padrao: preferencias.fitas.corDoPulsoPadrao
            dicaDaAmostra: qsTr("Escolher a cor do alerta")
            enabled: preferencias.estado.alertaAtivo === true
            onAberta: preferencias.fitas.abrirCorDoPulso()
            onFechada: preferencias.fitas.fecharCorDoPulso()
            onEscolhida: cor => preferencias.fitas.escolherCorDoPulso(cor)
            onVoltar: preferencias.fitas.voltarCorDoPulso()
        }
        LinhaDeEscolha {
            buscavel: true
            objectName: "linhaDoEstiloDoAlerta"
            titulo: qsTr("Estilo do alerta")
            model: [qsTr("Piscar"), qsTr("Respirar"), qsTr("Piscar rápido"), qsTr("Brilho longo")]
            currentIndex: preferencias.fitas.estiloDoPulso
            enabled: preferencias.estado.alertaAtivo === true
            onEscolhido: indice => preferencias.fitas.escolherEstiloDoPulso(indice)
        }
        LinhaDeBotao {
            buscavel: true
            objectName: "linhaDoTesteDoAlerta"
            titulo: qsTr("Testar o alerta")
            enabled: preferencias.estado.alertaAtivo === true
            onAcionada: preferencias.fitas.testarAlerta()
        }
    }
}
