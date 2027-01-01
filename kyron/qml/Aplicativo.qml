import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Shapes

// A janela do app: as páginas da biblioteca, os botões da barra e as camadas de aviso e confirmação.
Principal {
    id: janela

    // Lido aqui e não nos Avisos: lá o nome da propriedade é o mesmo.
    readonly property QtObject ligacao: ponte
    readonly property QtObject servicoDeAtualizacao: typeof atualizador === "undefined" ? null : atualizador
    readonly property QtObject servicoDoSobre: typeof sobre === "undefined" ? null : sobre
    readonly property bool sobreAberto: servicoDoSobre !== null && servicoDoSobre.aberto
    readonly property QtObject servicoDeZerados: typeof zeradosManuais === "undefined" ? null : zeradosManuais
    readonly property bool zeradosAberto: servicoDeZerados !== null && servicoDeZerados.aberto
    readonly property QtObject servicoDosRemovidos: typeof jogosRemovidos === "undefined" ? null : jogosRemovidos
    readonly property bool removidosAberto: servicoDosRemovidos !== null && servicoDosRemovidos.aberto
    // Sem cortina (os arneses de teste) os diálogos grandes nascem com a janela, como sempre.
    readonly property bool comCortina: typeof cortinaDaAbertura !== "undefined"
    readonly property bool aberturaTerminou: !comCortina || cortinaDaAbertura.revelada
    readonly property QtObject servicoDeNovidades: typeof novidades === "undefined" ? null : novidades
    // A página em que se está. Na volta, já é a de destino: a que sai continua na pilha só até o fim do deslize.
    readonly property Item paginaDaVez: _destino ? _destino : pilha.depth === 0 ? todos : pilha.currentItem
    readonly property string paginaAtual: ({
        paginaDoJogo: "jogo", paginaDasNovidades: "novidades", paginaDoTempoDeJogo: "tempoDeJogo", paginaDeZerados: "zerados"
    })[paginaDaVez ? paginaDaVez.objectName : ""] || "todos"

    // Quem estava no diálogo de edição volta a ele; sem ele criado, o foco vai à grade.
    function devolverFocoDaEdicao() {
        if (carregadorDaEdicao.item) carregadorDaEdicao.item.devolverFoco()
        else paginaDoControle.focarGrade()
    }

    function abrirDetalhes(jogoId) { abrirDetalhesDe(jogoId, false) }
    function abrirDetalhesDe(jogoId, anotar) {
        if (paginaAtual === "jogo") return
        // Antes de mostrar o jogo novo: o fim da saída esquece o que estava na página.
        if (_destino) _terminarTroca()
        if (detalhes.mostrarNaVista(jogoId, filtros.vista)) empurrar(paginaDoJogo, { anotarAoEntrar: anotar })
    }
    function voltarPeloTeclado() {
        // Subir um nível dentro do "Tempo de jogo" não sai da página: a biblioteca não é marcada.
        if (paginaAtual === "tempoDeJogo" && paginaDaVez.voltarUmNivel()) return
        const abaixo = _paginaAbaixo()
        if (abaixo.marcarTeclado) abaixo.marcarTeclado()
        voltar()
    }
    function voltar() {
        // No "Tempo de jogo", voltar sobe um nível do detalhamento antes de sair da página.
        if (paginaAtual === "tempoDeJogo" && paginaDaVez.voltarUmNivel()) return
        if (paginaAtual !== "todos") _voltarPara(_paginaAbaixo())
    }

    // A troca de página é uma só, para toda página e todo caminho. As transições do `StackView` ficam de fora: ele não anima o
    // primeiro `push` nem o `clear`, e o `x` dos `XAnimator` não se lê no meio do caminho. Aqui um `avanco` só (0: a página de
    // cima fora da janela; 1: no lugar) move a página de cima, a de baixo, a barra e a sombra. Na volta, a página só deixa a
    // pilha no fim.
    property Item _cima: null      // a que entra ou sai
    property Item _deBaixo: null   // a da pilha que aparece embaixo; a biblioteca não conta: fica parada sob a pilha
    property Item _destino: null   // na volta, a página a que se vai

    function _paginaAbaixo() {
        let i = pilha.depth - 1
        while (i >= 0 && pilha.get(i) !== paginaDaVez) --i
        while (--i >= 0) if (pilha.get(i).descartada !== true) return pilha.get(i)
        return todos
    }
    // Os modelos são um só por página: a página coberta cujo modelo passou a outra (ou se esvaziou) não mostraria mais o que
    // era, e a volta passa por cima dela.
    function _descartar(nome) {
        for (let i = 0; i < pilha.depth; ++i) if (pilha.get(i).objectName === nome) pilha.get(i).descartada = true
    }
    function empurrar(componente, propriedades) {
        _terminarTroca()
        const antes = pilha.currentItem
        guardarABarra()
        entrando = true
        emTroca = true
        _cima = pilha.push(componente, propriedades || {}, StackView.Immediate)
        _deBaixo = antes
        if (antes) antes.visible = true
        _deslizar(0, 1)
    }
    // `pagina`: uma da pilha ou a biblioteca. No meio de uma entrada, volta de onde a página está; no meio de outra volta, a
    // página a que se ia passa a sair, também de onde está.
    function _voltarPara(pagina) {
        const cima = paginaDaVez
        if (pagina === cima) return
        for (const p of [_cima, _deBaixo]) if (p && p !== cima && p !== pagina) p.visible = false
        guardarABarra()
        entrando = false
        emTroca = true
        _cima = cima
        _deBaixo = pagina === todos ? null : pagina
        if (_deBaixo) _deBaixo.visible = true
        _destino = pagina
        // O foco sai já da página que se deixa: uma tecla durante o deslize não pode acionar nada nela.
        if (_deBaixo && !modalAberto) _deBaixo.forceActiveFocus()
        _deslizar(1 - cima.x / Math.max(1, pilha.width), 0)
    }
    function _deslizar(de, para) {
        deslize.stop()
        avancoDaTroca = de
        _andar()
        if (!Tema.animacoes) { _terminarTroca(); return }
        deslize.from = de
        deslize.to = para
        deslize.start()
    }
    function _andar() {
        if (!emTroca || !_cima) return
        bordaDaPagina = Math.round(pilha.width * (1 - avancoDaTroca))
        recuoDaPagina = _deBaixo ? Math.round(-pilha.width / 4 * avancoDaTroca) : 0
        _cima.x = bordaDaPagina
        if (_deBaixo) _deBaixo.x = recuoDaPagina
    }
    function _terminarTroca() {
        deslize.stop()
        if (!emTroca) return
        const destino = _destino
        if (_cima) _cima.x = 0
        if (_deBaixo) {
            _deBaixo.x = 0
            _deBaixo.visible = _deBaixo === destino
        }
        if (destino) {
            // Quem estava na página que sai (um diálogo dela que devolveu o foco) não o deixa perdido.
            const foco = activeFocusItem
            const focoPerdido = destino === todos && (!foco || foco === contentItem || descende(foco, pilha))
            let sai = pilha.depth - 1
            for (; sai >= 0 && pilha.get(sai) !== destino; --sai)
                if (pilha.get(sai).objectName === "paginaDoJogo" && destino.objectName !== "paginaDoJogo") detalhes.esquecer()
            if (destino === todos) pilha.clear(StackView.Immediate)
            else pilha.pop(destino, StackView.Immediate)
            _destino = null
            if (focoPerdido && !modalAberto) todos.focarGrade()
        }
        _cima = null
        _deBaixo = null
        emTroca = false
        entrando = false
    }
    onAvancoDaTrocaChanged: _andar()
    NumberAnimation {
        id: deslize
        objectName: "deslizeDaPagina"
        target: janela
        property: "avancoDaTroca"
        duration: Tema.duracaoDaPagina
        easing.type: Easing.OutCubic
        onFinished: janela._terminarTroca()
    }

    // O menu da barra abre abaixo dos 47 px dela, fora da área de arrasto do QWindowKit.
    function baseDaBarra(botao) { return botao.height + (alturaDaBarra - botao.height) / 2 }

    telaCheia: bigPicture.visivel || sessao.emAndamento
    barraTrancada: modalAberto

    tituloDaBarra: paginaAtual === "todos" ? qsTr("Todos os jogos") : paginaAtual === "zerados" ? qsTr("Jogos Zerados")
        : paginaAtual === "novidades" ? qsTr("Novidades") : paginaAtual === "tempoDeJogo" ? qsTr("Tempo de jogo") : detalhes.nome

    // Depois do setup do QWindowKit (Principal.qml), que roda no onCompleted da base.
    Component.onCompleted: visible = true

    sombraDaBarra: !!paginaDoControle && paginaDoControle.rolado === true
    barraTransparente: paginaAtual === "jogo"
    lateralNaBarra: paginaAtual === "tempoDeJogo"
    fundoDaBarra: [
        Rectangle { width: parent.width; height: parent.height; visible: janela.barraTransparente; color: "black" },
        Image {
            width: parent.width
            height: janela.height
            visible: janela.barraTransparente && detalhes.fundo !== ""
            source: visible ? detalhes.fundo : ""
            fillMode: Image.Stretch
            asynchronous: false
            opacity: detalhes.opacidadeDoFundo
        }
    ]

    function capturarNaPagina(event) {
        if (paginaDoControle && typeof paginaDoControle.capturar === "function" && paginaDoControle.capturar(event))
            event.accepted = true
    }
    component BotaoDoApp: BotaoDaBarra {
        Keys.onPressed: event => janela.capturarNaPagina(event)
    }

    readonly property bool podeVoltarPorAtalho: paginaAtual !== "todos" && !modalAberto && !bigPicture.visivel
        && !sessao.emAndamento
    Shortcut {
        sequences: ["Alt+Left", "Back"]
        enabled: janela.podeVoltarPorAtalho
        onActivated: janela.voltarPeloTeclado()
    }
    TapHandler {
        acceptedButtons: Qt.BackButton
        enabled: janela.podeVoltarPorAtalho
        onTapped: janela.voltar()
    }

    inicio: [
        BotaoDoApp {
            id: botaoAdicionar
            objectName: "botaoAdicionar"
            visible: janela.paginaAtual === "todos"
            icone: "list-add"
            dica: qsTr("Adicionar jogo")
            // O "+" toma o lugar da seta: o segundo clique de um clique duplo em Voltar cai aqui.
            onClicked: if (Date.now() - botaoVoltar.clicadoEm > Application.styleHints.mouseDoubleClickInterval)
                menuDeAdicionar.opened ? menuDeAdicionar.close() : menuDeAdicionar.open()
            menuAberto: menuDeAdicionar.opened
            MenuDoTema {
                id: menuDeAdicionar
                objectName: "menuDeAdicionar"
                fechamento: Popup.CloseOnEscape | Popup.CloseOnPressOutsideParent
                y: janela.baseDaBarra(parent)
                setaEm: parent.width / 2
                ItemDoMenu { objectName: "itemAdicionarJogo"; text: qsTr("Adicionar jogo"); enabled: !aplicativo.importando; onTriggered: edicao.adicionar() }
                SeparadorDoMenu {}
                ItemDoMenu { text: qsTr("Importar"); enabled: !aplicativo.importando; onTriggered: aplicativo.importar() }
            }
        },
        BotaoDoApp {
            id: botaoVoltar
            objectName: "botaoVoltar"
            visible: janela.paginaAtual !== "todos"
            icone: "go-previous"
            dica: qsTr("Voltar")
            // Só o mouse: no teclado e no controle não há clique duplo.
            property real clicadoEm: 0
            PointHandler { onActiveChanged: if (active) botaoVoltar.clicadoEm = Date.now() }
            onClicked: janela.voltar()
        },
        BotaoDoApp {
            id: botaoAdicionarZerado
            objectName: "botaoAdicionarZerado"
            visible: janela.paginaAtual === "zerados" && janela.servicoDeZerados !== null
            icone: "list-add"
            dica: qsTr("Adicionar a Jogos Zerados")
            onClicked: janela.servicoDeZerados.abrir()
        }
    ]

    fim: [
        BotaoDoApp {
            id: botaoMenu
            objectName: "botaoMenu"
            visible: janela.paginaAtual === "todos" || janela.paginaAtual === "zerados"
            icone: "open-menu"
            dica: qsTr("Menu principal")
            onClicked: menuPrincipal.opened ? menuPrincipal.close() : menuPrincipal.open()
            menuAberto: menuPrincipal.opened
            MenuPrincipal {
                id: menuPrincipal
                objectName: "menuPrincipal"
                fechamento: Popup.CloseOnEscape | Popup.CloseOnPressOutsideParent
                servicoDoSobre: janela.servicoDoSobre
                y: janela.baseDaBarra(parent)
                x: parent.width - width
                setaEm: width - parent.width / 2
            }
        },
        BotaoDoApp {
            id: botaoAtualizar
            objectName: "botaoAtualizarNovidades"
            visible: janela.paginaAtual === "novidades"
            icone: "view-refresh"
            dica: qsTr("Atualizar")
            onClicked: janela.servicoDeNovidades.atualizar()
        },
        BotaoDoApp {
            id: botaoTempoDeJogo
            objectName: "botaoTempoDeJogo"
            visible: janela.paginaAtual === "todos"
            icone: "tempo-de-jogo"
            dica: qsTr("Tempo de jogo")
            onClicked: janela.empurrar(paginaDoTempoDeJogo)
        },
        BotaoDoApp {
            id: botaoZerados
            objectName: "botaoZerados"
            visible: janela.paginaAtual === "todos"
            icone: "trofeu"
            dica: qsTr("Jogos Zerados")
            onClicked: janela.empurrar(zerados)
        },
        BotaoDoApp {
            id: botaoNovidades
            objectName: "botaoNovidades"
            visible: janela.paginaAtual === "todos" && janela.servicoDeNovidades !== null && janela.servicoDeNovidades.visivel
            icone: "novidades"
            tamanhoDoIcone: 20
            selo: janela.servicoDeNovidades !== null && janela.servicoDeNovidades.naoVistas
            dica: qsTr("Novidades")
            onClicked: { janela.servicoDeNovidades.abrir(); janela.empurrar(paginaDasNovidades) }
        },
        BotaoDoApp {
            id: botaoBigPicture
            indisponivel: !bigPicture.disponivel
            objectName: "botaoBigPicture"
            visible: janela.paginaAtual === "todos"
            icone: "video-display"
            dica: bigPicture.disponivel ? qsTr("Big Picture") : qsTr("Requer uma placa de vídeo com aceleração 3D.")
            onClicked: bigPicture.entrar()
        },
        BotaoDoApp {
            id: botaoBusca
            objectName: "botaoBusca"
            visible: janela.paginaAtual === "todos"
            icone: "system-search"
            dica: qsTr("Buscar")
            checkable: true
            checked: todos.buscaAberta
            onClicked: todos.alternarBusca()
        }
    ]

    onPaginaAtualChanged: if (paginaAtual === "todos" && !modalAberto) todos.focarGrade()

    // A ordem das camadas, de baixo para cima: páginas < Big Picture < sessão < diálogos < avisos. Páginas, Big Picture e sessão
    // têm `z` 0 e valem pela ordem deste arquivo; os diálogos têm `z` 10 (o do `MolduraDoDialogo`, e o dos `Loader` que os
    // criam) e, entre si, também valem pela ordem do arquivo; os avisos, com as confirmações, têm `z` 20.
    PaginaDaBiblioteca {
        id: todos
        objectName: "pagina"
        anchors { fill: parent; topMargin: janela.alturaDoTopo }
        pagina: paginaTodos
        comBusca: true
        ativa: janela.paginaAtual === "todos" && !bigPicture.visivel && !sessao.emAndamento
        enabled: !camadaDeAvisos.dialogoAberto && !edicao.aberto && !historico.aberto && !conquistasDoJogo.aberto && !preferencias.aberto && !saves.aberto && !restauracao.aberta && !janela.sobreAberto && !janela.zeradosAberto && !bigPicture.visivel && !sessao.emAndamento
        onAbrirDetalhes: id => janela.abrirDetalhes(id)
        onEditar: id => edicao.abrir(id)
    }

    StackView {
        id: pilha
        objectName: "pilha"
        anchors { fill: parent; topMargin: janela.alturaDoTopo }
        visible: depth > 0
        // A biblioteca fica fora da pilha, embaixo dela: a pilha não a esconde como esconde as próprias páginas.
        // O botão Voltar do mouse passa, para o `TapHandler` da janela.
        background: BloqueioDoFundo { acceptedButtons: Qt.AllButtons & ~Qt.BackButton }
        // Durante a troca nenhuma das duas páginas recebe o clique: o botão sairia de baixo do ponteiro.
        BloqueioDoFundo { z: 1; visible: janela.emTroca; acceptedButtons: Qt.AllButtons & ~Qt.BackButton }
        onWidthChanged: janela._andar()
        enabled: !camadaDeAvisos.dialogoAberto && !edicao.aberto && !historico.aberto && !conquistasDoJogo.aberto && !preferencias.aberto && !saves.aberto && !restauracao.aberta && !janela.sobreAberto && !janela.zeradosAberto && !bigPicture.visivel && !sessao.emAndamento
    }

    SombraDaTransicao {
        objectName: "sombraDaTransicao"
        anchors { fill: parent; topMargin: janela.alturaDoTopo }
        visible: janela.emTroca
        borda: janela.bordaDaPagina
        avanco: janela.avancoDaTroca
    }

    Component {
        id: zerados
        PaginaDaBiblioteca {
            objectName: "paginaDeZerados"
            pagina: paginaZerados
            ativa: visible && !bigPicture.visivel && !sessao.emAndamento
            onAbrirDetalhes: id => janela.abrirDetalhes(id)
            onEditar: id => edicao.abrir(id)
            onVoltar: janela.voltarPeloTeclado()
            StackView.onActivated: if (!janela.modalAberto) focarGrade()
            Rectangle { anchors.fill: parent; color: Tema.fundo; z: -1 }
        }
    }

    Component {
        id: paginaDasNovidades
        PaginaDasNovidades {
            objectName: "paginaDasNovidades"
            onVoltar: janela.voltar()
        }
    }

    Component {
        id: paginaDoTempoDeJogo
        PaginaDoTempoDeJogo {
            objectName: "paginaDoTempoDeJogo"
            property bool descartada: false
            onVoltar: janela.voltarPeloTeclado()
        }
    }

    Component {
        id: paginaDoJogo
        PaginaDoJogo {
            objectName: "paginaDoJogo"
            property bool descartada: false
            placeholder: paginaTodos.placeholder
            onVoltar: janela.voltarPeloTeclado()
            onJogar: detalhes.jogar()
            onEditar: edicao.abrir(detalhes.jogoId)
            onRemover: detalhes.remover()
            onAtualizacaoConfirmada: detalhes.confirmarAtualizacao()
            // As sessões do console não são sessões de verdade: o detalhe delas é o do "Tempo de jogo".
            onAbrirHistorico: detalhes.versao === "pc" ? historico.abrir(detalhes.jogoId)
                : janela.empurrar(paginaDoTempoDeJogo, { jogo: detalhes.jogoId })
        }
    }

    Connections {
        target: detalhes
        function onSair() {
            if (janela.paginaAtual === "jogo") janela.voltar()
            else janela._descartar("paginaDoJogo")  // coberta pelo "Tempo de jogo": voltar a ela não mostraria nada
        }
    }

    BotaoDasTarefas {
        id: botaoDasTarefas
        anchors.fill: parent
        pagina: janela.paginaAtual
        modalAberto: janela.modalAberto
        emBigPicture: bigPicture.visivel
        emSessao: sessao.emAndamento
    }

    Loader {
        objectName: "carregadorDasTarefas"
        active: painelDasTarefas.aberta
        sourceComponent: Component { JanelaDasTarefas { alvo: botaoDasTarefas.alvo; semAgente: janela.semAgente } }
    }

    Item {
        id: baseDoAviso
        anchors.fill: parent
    }

    // O `aberto` do diálogo é declarado com binding, mas a primeira atribuição do `Loader` (`onPedidoChanged`) o desfaz: daí em diante o `Loader` é o dono.
    // Os três diálogos grandes nascem depois de a janela aparecer; um pedido antes disso os cria na hora.
    Loader {
        id: carregadorDaEdicao
        anchors.fill: parent
        z: 10
        readonly property bool pedido: edicao.aberto
        onPedidoChanged: if (item) item.aberto = pedido
        asynchronous: janela.comCortina && !edicao.aberto
        active: janela.aberturaTerminou || edicao.aberto
        sourceComponent: DialogoDeEdicao {
            onRetornoPerdido: janela.paginaDoControle.focarGrade()
        }
    }

    DialogoDoHistorico {
        id: dialogoDoHistorico
    }

    DialogoDeConquistas {
        id: dialogoDeConquistas
    }

    Loader {
        id: carregadorDasPreferencias
        anchors.fill: parent
        z: 10
        readonly property bool pedido: preferencias.aberto
        onPedidoChanged: if (item) item.aberto = pedido
        asynchronous: janela.comCortina && !preferencias.aberto
        active: janela.aberturaTerminou || preferencias.aberto
        sourceComponent: DialogoDePreferencias {
            avisoAberto: camadaDeAvisos.dialogoAberto || janela.removidosAberto
            onRetornoPerdido: edicao.aberto ? janela.devolverFocoDaEdicao() : janela.paginaDoControle.focarGrade()
        }
    }

    DialogoDeVersoes {
        id: dialogoDeVersoes
        onRetornoPerdido: janela.paginaDoControle.focarGrade()
    }

    Loader {
        id: carregadorDoSobre
        anchors.fill: parent
        z: 10
        readonly property bool pedido: janela.sobreAberto
        onPedidoChanged: if (item) item.aberto = pedido
        asynchronous: janela.comCortina && !janela.sobreAberto
        active: janela.aberturaTerminou || janela.sobreAberto
        sourceComponent: DialogoSobre {
            modelo: janela.servicoDoSobre
            avisoAberto: camadaDeAvisos.dialogoAberto
            onRetornoPerdido: janela.paginaDoControle.focarGrade()
        }
    }

    SeletorDeZerados {
        id: seletorDeZerados
        modelo: janela.servicoDeZerados
        onRetornoPerdido: janela.paginaDoControle.focarGrade()
    }

    DialogoDaPastaDeAtalhos {
        id: dialogoDaPasta
    }
    JanelaDosPendentes {
        id: janelaDosPendentes
        enabled: !restauracao.escolhaAberta && !restauracao.conflitoAberto
        onRetornoPerdido: janela.paginaDoControle.focarGrade()
    }
    JanelaDosRemovidos {
        id: janelaDosRemovidos
        modelo: janela.servicoDosRemovidos
        enabled: !restauracao.escolhaAberta && !restauracao.conflitoAberto && !restauracao.listaTravada
        onRetornoPerdido: janela.paginaDoControle.focarGrade()
    }
    function focarDepoisDaEscolha() {
        if (restauracao.pendentesAbertos) janelaDosPendentes.focarInicial()
        else if (removidosAberto) janelaDosRemovidos.focarInicial()
        else paginaDoControle.focarGrade()
    }
    EscolhaDoAtalho {
        id: escolhaDoAtalho
        onRetornoPerdido: janela.focarDepoisDaEscolha()
    }
    DadosDoJogo {
        id: dadosDoJogo
        onRetornoPerdido: janela.focarDepoisDaEscolha()
    }

    SeletorDeImagens {
        id: seletorDeCapa
        objectName: "seletorDeCapa"
        seletor: edicao.seletorDeCapa
        titulo: qsTr("Escolher capa")
        rotuloDoAtalho: qsTr("Animadas")
        dicaDoAtalho: qsTr("Mostrar capas animadas")
        atalhoAlterna: true
        onAtalhoClicado: seletor.animadas = !seletor.animadas
        onRetornoPerdido: janela.devolverFocoDaEdicao()
    }
    SeletorDeImagens {
        id: seletorDeLogo
        objectName: "seletorDeLogo"
        seletor: edicao.seletorDeLogo
        titulo: qsTr("Escolher logo")
        rotuloDoAtalho: qsTr("Usar o título")
        dicaDoAtalho: qsTr("Não usar logo neste jogo")
        horizontal: true
        onAtalhoClicado: seletor.usarTitulo()
        onRetornoPerdido: janela.devolverFocoDaEdicao()
    }

    SeletorDePapelDeParede {
        id: seletorDePapel
        objectName: "seletorDePapel"
        seletor: edicao.seletorDePapelDeParede
        onRetornoPerdido: janela.devolverFocoDaEdicao()
    }

    SeletorDaSteam {
        id: seletorDaSteam
        objectName: "seletorDaSteam"
        seletor: edicao.seletorDaSteam
        onRetornoPerdido: janela.devolverFocoDaEdicao()
    }
    SeletorDoLudusavi {
        id: seletorDoLudusavi
        objectName: "seletorDoLudusavi"
        seletor: edicao.seletorDoLudusavi
        onRetornoPerdido: janela.devolverFocoDaEdicao()
    }

    BigPicture {
        id: camadaDoBigPicture
        anchors.fill: parent
        visible: bigPicture.visivel
        animarPasso: bigPicture.animacoes
        sessaoEmAndamento: sessao.emAndamento
        enabled: !camadaDeAvisos.dialogoAberto && (!sessao.emAndamento || (bigPicture.visivel && bigPicture.etapa === "sessao"))
        onVisibleChanged: if (visible) forceActiveFocus()
        onEnabledChanged: if (enabled && visible) forceActiveFocus()
    }

    Connections {
        target: bigPicture
        function onSaiu(jogoId) { todos.focarJogo(jogoId) }
    }

    property bool _bigPictureVisto: false
    Connections {
        target: bigPicture
        function onAlterado() {
            const visivel = bigPicture.visivel
            if (visivel && !janela._bigPictureVisto) {
                menuPrincipal.close()
                menuDeAdicionar.close()
                todos.fecharMenuDoJogo()
            }
            janela._bigPictureVisto = visivel
        }
    }

    CamadaDaSessao {
        id: camadaDaSessao
        anchors.fill: parent
        // A etapa da sessão do Big Picture tem a própria tela; em qualquer outra a camada normal cobre.
        visible: sessao.emAndamento && !janela.sessaoNoBigPicture
    }

    onClosing: (fechar) => fechar.accepted = painelDasTarefas.principalFechando()

    Loader {
        objectName: "carregadorDaJanelaManual"
        active: sessao.janelaManual && !janela.sessaoNoBigPicture
        sourceComponent: Component { JanelaDaSessao { semAgente: janela.semAgente } }
    }

    Avisos {
        id: camadaDeAvisos
        objectName: "camadaDeAvisos"
        z: 20
        onRetornoPerdido: janela.paginaDoControle.focarGrade()
        anchors.fill: parent
        ponte: janela.ligacao
        fila: aplicativo.avisos
        app: aplicativo
        atualizador: janela.servicoDeAtualizacao
        lugarDoAviso: janela.removidosAberto ? janelaDosRemovidos.cartao
            : preferencias.aberto && carregadorDasPreferencias.item ? carregadorDasPreferencias.item.cartao
            : janela.sobreAberto && carregadorDoSobre.item ? carregadorDoSobre.item.cartao : janela.telaCheia ? null : baseDoAviso
    }

    DropArea {
        id: alvoDeSoltar
        objectName: "alvoDeSoltar"
        anchors.fill: parent
        // A lista do `modalAberto`, à mão: ligado nele, a ordem dos bindings muda e o foco que volta das Preferências não
        // acha o botão do menu.
        enabled: !camadaDeAvisos.dialogoAberto && !edicao.aberto && !historico.aberto && !conquistasDoJogo.aberto && !preferencias.aberto && !saves.aberto && !restauracao.aberta && !janela.sobreAberto && !janela.zeradosAberto
            && !(janela.paginaDoControle && janela.paginaDoControle.dialogoAberto === true)
        onEntered: (arrasto) => arrasto.accepted = arrasto.hasUrls
        onDropped: (soltou) => {
            if (soltou.hasUrls) aplicativo.soltar(soltou.urls)
        }
    }

    Rectangle {
        id: avisoDeSoltar
        objectName: "avisoDeSoltar"
        anchors.fill: parent
        color: Qt.alpha(Tema.fundo, 0.88)
        opacity: alvoDeSoltar.containsDrag ? 1 : 0
        visible: opacity > 0
        Behavior on opacity { NumberAnimation { duration: Tema.duracaoRapida } }

        Item {
            id: moldura
            anchors.centerIn: parent
            width: Math.min(420, avisoDeSoltar.width - 48)
            height: coluna.implicitHeight + 88
            Shape {
                anchors.fill: parent
                ShapePath {
                    strokeColor: Qt.alpha(Tema.texto, Tema.texto.a * 0.45)
                    strokeWidth: 2
                    strokeStyle: ShapePath.DashLine
                    dashPattern: [3, 3]
                    fillColor: "transparent"
                    PathRectangle { x: 1; y: 1; width: moldura.width - 2; height: moldura.height - 2; radius: 15 }
                }
            }
            Column {
                id: coluna
                anchors { centerIn: parent }
                spacing: 14
                Icone {
                    anchors.horizontalCenter: parent.horizontalCenter
                    nome: "folder-download"
                    tamanho: 40
                    cor: Tema.texto
                    opacity: 0.8
                }
                Text {
                    anchors.horizontalCenter: parent.horizontalCenter
                    text: qsTr("Solte aqui para importar")
                    textFormat: Text.PlainText
                    color: Qt.alpha(Tema.texto, Tema.texto.a * 0.8)
                    font { family: Tema.fonte; pixelSize: Tema.titulo3; weight: Tema.pesoTitulo3 }
                }
            }
        }
    }

    Connections {
        target: sessao
        function onAnotarPedido(jogoId) {
            if (janela._destino) janela._terminarTroca()
            for (let i = pilha.depth - 1; i >= 0; --i) {
                const pagina = pilha.get(i)
                if (pagina.objectName !== "paginaDoJogo" || pagina.descartada || !detalhes.mostraOJogo(jogoId)) continue
                janela._voltarPara(pagina)
                pagina.anotar()
                return
            }
            // A página de outro jogo passa a ser a deste: as duas mostrariam o mesmo modelo.
            if (janela.paginaAtual === "jogo") {
                if (detalhes.mostrarNaVista(jogoId, filtros.vista)) janela.paginaDaVez.anotar()
                return
            }
            janela._descartar("paginaDoJogo")
            janela._descartar("paginaDoTempoDeJogo")
            janela.abrirDetalhesDe(jogoId, true)
        }
    }

    Connections {
        target: janela.ligacao
        function onSairDaFrente() { sessao.minimizar() }
    }

    readonly property var paginaDoControle: paginaDaVez
    readonly property bool modalAberto: camadaDeAvisos.dialogoAberto || edicao.aberto || historico.aberto || conquistasDoJogo.aberto || preferencias.aberto || saves.aberto || restauracao.aberta || sobreAberto || zeradosAberto
        || (paginaDoControle !== null && paginaDoControle.dialogoAberto === true)
    // Todo menu e balão põe o foco em si, na camada dos popups, e é dela que o controle anda: pelo foco, nenhum fica esquecido. As
    // dicas não têm foco.
    readonly property bool popupAberto: modalAberto || descende(activeFocusItem, Overlay.overlay)
    property bool ponteiroEscondido: false
    property point posicaoDoPonteiro

    readonly property var botoesDaBarra: [botaoAdicionar, botaoVoltar, botaoAdicionarZerado, botaoTempoDeJogo, botaoZerados, botaoNovidades, botaoAtualizar, botaoBigPicture, botaoBusca, botaoMenu]
    function botaoFocado() {
        for (var i = 0; i < botoesDaBarra.length; ++i)
            if (botoesDaBarra[i].activeFocus) return botoesDaBarra[i]
        return null
    }
    function botaoPerto(x, exceto, sentido) {
        var melhor = null, distancia = 1e9
        for (var i = 0; i < botoesDaBarra.length; ++i) {
            var b = botoesDaBarra[i]
            if (!b.visible || !b.enabled || b.indisponivel === true || b === exceto) continue
            var dx = b.mapToItem(null, b.width / 2, 0).x - x
            if (sentido && dx * sentido <= 0) continue
            var d = Math.abs(dx)
            if (d < distancia) { distancia = d; melhor = b }
        }
        return melhor
    }
    function focarBotao(b) { b.forceActiveFocus(Qt.TabFocusReason) }

    function teclaDoPasso(dx, dy) {
        return dy < 0 ? Qt.Key_Up : dy > 0 ? Qt.Key_Down : dx < 0 ? Qt.Key_Left : Qt.Key_Right
    }

    function escopoDoFoco(foco) {
        for (var p = foco; p; p = p.parent) {
            if (typeof p.dentro === "function" && typeof p.focarInicial === "function") return p
            if (p.parent === Overlay.overlay) return p
        }
        return null
    }
    function descende(item, raiz) {
        for (var p = item; p; p = p.parent)
            if (p === raiz) return true
        return false
    }
    function ehEditor(item) {
        return typeof item.cursorPosition === "number" || typeof item.stepSize === "number"
            || (item.popup !== undefined && typeof item.currentIndex === "number")
    }
    function vizinhoNaDirecao(foco, escopo, dx, dy) {
        var c0 = foco.mapToItem(null, foco.width / 2, foco.height / 2)
        var r0 = foco.mapToItem(null, 0, 0)
        var melhor = null, nota = 1e9, atual = foco
        for (var i = 0; i < 500; ++i) {
            atual = atual.nextItemInFocusChain(true)
            if (!atual || atual === foco) break
            if (!atual.visible || !atual.enabled || !descende(atual, escopo)) continue
            // O candidato tem de se cruzar com o foco no eixo perpendicular, senão o toque lateral saltaria para outra
            // altura do diálogo.
            var r = atual.mapToItem(null, 0, 0)
            var cruza = dx !== 0 ? r.y < r0.y + foco.height && r.y + atual.height > r0.y
                                 : r.x < r0.x + foco.width && r.x + atual.width > r0.x
            if (!cruza) continue
            var c = atual.mapToItem(null, atual.width / 2, atual.height / 2)
            var adiante = (c.x - c0.x) * dx + (c.y - c0.y) * dy
            if (adiante < 1) continue
            var n = adiante + 2 * (dx !== 0 ? Math.abs(c.y - c0.y) : Math.abs(c.x - c0.x))
            if (n < nota) { nota = n; melhor = atual }
        }
        return melhor
    }
    // Para os rolantes sem a própria `RolagemAoFoco`.
    RolagemAoFoco { id: rolagemDosPopups }
    function realcadoEm(raiz) {
        for (var i = 0; i < raiz.children.length; ++i) {
            var filho = raiz.children[i]
            if (filho.highlighted === true) return filho
            var dentro = realcadoEm(filho)
            if (dentro) return dentro
        }
        return null
    }
    function situacaoDoPasso(escopo) {
        var foco = janela.activeFocusItem
        var rolagem = 0
        for (var p = foco; p; p = p.parent)
            if (typeof p.contentY === "number") { rolagem = p.contentY; break }
        return [foco, escopo && escopo.parent === Overlay.overlay ? realcadoEm(escopo) : null, rolagem,
                foco && typeof foco.currentIndex === "number" ? foco.currentIndex : -1,
                foco && typeof foco.highlightedIndex === "number" ? foco.highlightedIndex : -1]
    }
    function passoNosPopups(dx, dy) {
        var foco = janela.activeFocusItem
        var escopo = foco ? escopoDoFoco(foco) : null
        // No menu recém-aberto o foco é o menu inteiro, e a vizinhança, medida do meio dele, pularia os primeiros itens.
        if (foco && foco.parent === Overlay.overlay && teclarPasso(escopo, dx, dy)) return true
        var listaAberta = !!foco && foco.popup !== undefined && foco.popup.visible === true
        // `setasProprias`: o item anda por conta própria (a lista de seções das Preferências tem uma parada só no Tab,
        // então a vizinhança espacial pularia os itens).
        if (escopo && !listaAberta && !(foco && foco.setasProprias === true)) {
            var vizinho = vizinhoNaDirecao(foco, escopo, dx, dy)
            if (vizinho) {
                vizinho.forceActiveFocus(Qt.TabFocusReason)
                rolagemDosPopups.mostrar(vizinho, escopo)
                return true
            }
            if (ehEditor(foco)) return false
        }
        return teclarPasso(escopo, dx, dy)
    }
    function teclarPasso(escopo, dx, dy) {
        var antes = situacaoDoPasso(escopo)
        controle.teclar(teclaDoPasso(dx, dy))
        var depois = situacaoDoPasso(escopo)
        for (var i = 0; i < antes.length; ++i)
            if (antes[i] !== depois[i]) return true
        return false
    }

    readonly property bool sessaoNoBigPicture: bigPicture.visivel && bigPicture.etapa === "sessao"
    readonly property bool bigPictureNaFrente: bigPicture.visivel || bigPicture.ocupada

    Binding { target: controle; property: "modoBigPicture"; value: bigPicture.visivel && !janela.popupAberto }

    Connections {
        target: controle
        enabled: !sessao.emAndamento || (bigPicture.visivel && bigPicture.etapa === "sessao")
        function onMover(dx, dy) {
            if (janela.popupAberto) {
                if (janela.passoNosPopups(dx, dy)) controle.passar()
                else controle.bater()
                return
            }
            if (janela.bigPictureNaFrente) {
                if (bigPicture.etapa !== "carrossel" || bigPicture.ocupada || dx === 0) return
                if (bigPicture.mover(dx)) controle.trocarCapa()
                else controle.bater()
                return
            }
            var focado = janela.botaoFocado()
            if (focado) {
                var x = focado.mapToItem(null, focado.width / 2, 0).x
                if (dy > 0) {
                    janela.paginaDoControle.mostrarSelecao()
                    janela.paginaDoControle.focarGrade()
                    controle.passar()
                } else if (dx !== 0) {
                    var vizinho = janela.botaoPerto(x, focado, dx)
                    if (vizinho) { janela.focarBotao(vizinho); controle.passar() }
                    else controle.bater()
                } else controle.bater()
            } else if (janela.paginaDoControle) {
                if (janela.paginaDoControle.moverSelecao(dx, dy)) {
                    controle.passar()
                } else if (dy < 0) {
                    var botao = janela.botaoPerto(janela.paginaDoControle.xDoAtual(), null, 0)
                    if (botao) { janela.focarBotao(botao); controle.passar() }
                    else controle.bater()
                } else controle.bater()
            }
        }
        function onPular(delta) {
            if (janela.popupAberto || !janela.bigPictureNaFrente || bigPicture.etapa !== "carrossel" || bigPicture.ocupada) return
            if (bigPicture.mover(delta)) controle.saltar()
            else controle.bater()
        }
        function onConectado() {
            bigPicture.controleConectado(janela.paginaAtual === "todos" && !janela.modalAberto)
        }
        function onPresente() {
            if (janela.bigPictureNaFrente) return
            if (!janela.popupAberto && janela.paginaDoControle && janela.paginaDoControle.mostrarSelecao() === true)
                controle.passar()
        }
        function onAtivar() {
            if (janela.popupAberto) {
                var foco = janela.activeFocusItem
                if (!foco || typeof foco.lineCount !== "number") controle.teclar(Qt.Key_Return)
                return
            }
            // Na sessão a página está ocupada, mas o A precisa chegar ao "Já terminei de jogar".
            if (janela.bigPictureNaFrente) { if (bigPicture.etapa === "sessao" || !bigPicture.ocupada) bigPicture.ativar(); return }
            var focado = janela.botaoFocado()
            if (focado) focado.click()
            else if (janela.paginaDoControle) janela.paginaDoControle.abrirDetalhesDoAtual()
        }
        function onVoltar() {
            if (janela.popupAberto) { controle.teclar(Qt.Key_Escape); return }
            if (janela.bigPictureNaFrente) { if (!bigPicture.ocupada) bigPicture.voltar(); return }
            if (janela.paginaAtual !== "todos") janela.voltar()
            else if (todos.buscaAberta) todos.buscaAberta = false
        }
        function onMenuPrincipal() {
            if (!janela.bigPictureNaFrente && !janela.popupAberto && (janela.paginaAtual === "todos" || janela.paginaAtual === "zerados"))
                menuPrincipal.open()
        }
        function onMenuDoJogo() { if (!janela.bigPictureNaFrente && !janela.popupAberto && janela.paginaDoControle) janela.paginaDoControle.abrirMenuDoAtual() }
        function onBuscar() { if (!janela.bigPictureNaFrente && !janela.popupAberto && janela.paginaAtual === "todos") todos.alternarBusca() }
        function onUsado() {
            janela.posicaoDoPonteiro = ponteiro.point.position
            janela.ponteiroEscondido = true
        }
    }

    HoverHandler {
        id: ponteiro
        cursorShape: janela.ponteiroEscondido ? Qt.BlankCursor : Qt.ArrowCursor
        onPointChanged: {
            if (!janela.ponteiroEscondido) return
            var p = point.position
            if (Math.abs(p.x - janela.posicaoDoPonteiro.x) > 1 || Math.abs(p.y - janela.posicaoDoPonteiro.y) > 1)
                janela.ponteiroEscondido = false
        }
    }
}
