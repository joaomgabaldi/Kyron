import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import QtQuick.Window

// "Tempo de jogo": as visões à esquerda; à direita o caminho, o período, os cartões e, conforme o nível, o ranking com
// barras, o gráfico, a grade dos hábitos ou o detalhe do título. Só desenha: o estado é do `tempoDeJogo`
// (kyron/modelos/tempo_de_jogo.py). Nomes de jogos, gêneros e desenvolvedoras são texto de terceiros: PlainText.
FocusScope {
    id: raiz

    signal voltar()

    // Aberta pela página de um jogo do PlayStation, já no detalhe dele: enquanto não se sai dali, voltar é voltar à página.
    property string jogo: ""
    property bool _noJogo: jogo !== ""

    readonly property bool dialogoAberto: dialogoMesclar.aberto || confirmacaoDaMescla.aberto
    readonly property bool comDetalhe: tempoDeJogo.detalhe.chave !== undefined
    readonly property bool emHabitos: tempoDeJogo.visao === "habitos"

    // Trocar de visão, de período ou de nível entra pela mola dos diálogos (massa 1, rigidez 500, amortecimento 0,62): o
    // conteúdo desliza (para o lado ao entrar e ao voltar, de baixo nas outras trocas) e as barras crescem com o `progresso`.
    property real _t: 0
    property real _de: 0
    property int sentido: 0
    readonly property bool animando: relogio.running
    readonly property real progresso: relogio.running ? _de + (1 - _de) * Tema.mola(_t) : 1
    readonly property real opacidade: Math.max(0, Math.min(1, 0.2 + 0.8 * progresso))
    readonly property real deslizeX: sentido !== 0 ? (1 - progresso) * 40 * sentido : 0
    readonly property real deslizeY: sentido === 0 ? (1 - progresso) * 16 : 0
    NumberAnimation { id: relogio; target: raiz; property: "_t"; from: 0; to: 0.45; duration: 450; easing.type: Easing.Linear }
    // Interrompida, recomeça de onde estava, como a dos diálogos.
    function animar(s) {
        _de = relogio.running ? progresso : 0
        sentido = s
        if (Tema.animacoes) relogio.restart()
        else relogio.stop()
    }
    // O que muda o que se vê; o fim da leitura também (as barras crescem quando os números chegam).
    readonly property string _assinatura: tempoDeJogo.carregando ? ""
        : [tempoDeJogo.visao, tempoDeJogo.periodo, tempoDeJogo.rotuloDoPeriodo].concat(tempoDeJogo.caminho).join("\n")
    property int _profundidade: 1
    on_AssinaturaChanged: {
        const profundidade = tempoDeJogo.caminho.length
        animar(profundidade > _profundidade ? 1 : profundidade < _profundidade ? -1 : 0)
        _profundidade = profundidade
        lista.positionViewAtBeginning()  // outra visão, período ou nível começa do topo
        Qt.callLater(manterFoco)
    }
    // Linhas novas (outro período, outro nível) destroem a linha com o foco: ele volta à linha do mesmo jogo ou grupo, se
    // ela continua lá; senão fica na página (o Esc segue valendo) e, se veio do teclado, vai ao primeiro item do nível.
    property bool _focoDoTeclado: false
    property string _chaveComFoco: ""
    property bool _linhaTinhaFoco: false
    property bool _linhaPeloTeclado: false
    // O `mudou` vem antes do `linhasMudaram`: guarda a linha com o foco antes de o ListView trocar as linhas (ao trocar, ele
    // dá o foco à primeira).
    property string _chaveSalva: ""
    property bool _linhaSalva: false
    Connections {
        target: tempoDeJogo
        function onMudou() { raiz._chaveSalva = raiz._chaveComFoco; raiz._linhaSalva = raiz._linhaTinhaFoco }
        function onLinhasMudaram() { Qt.callLater(raiz.manterFoco) }
    }
    Connections {
        target: historico
        function onSessaoExcluida() { tempoDeJogo.recarregar() }
        function onAlterado() { if (!historico.aberto) Qt.callLater(raiz.focoDepoisDoHistorico) }
    }
    // Uma sessão excluída refaz as linhas por baixo do histórico: a que o abriu, para onde o foco voltaria, já não existe.
    function focoDepoisDoHistorico() {
        if (StackView.status !== StackView.Active || dialogoAberto || historico.aberto || !_focoPerdido()) return
        const mesma = tempoDeJogo.linhas.findIndex(l => l.chave === _chaveComFoco)
        if (mesma >= 0) irParaLinha(mesma, _linhaPeloTeclado ? Qt.TabFocusReason : Qt.OtherFocusReason)
        else manterFoco()
    }
    function _focoPerdido() {
        const foco = Window.window ? Window.window.activeFocusItem : null
        if (foco === raiz) return true
        for (let p = foco; p; p = p.parent) if (p === raiz) return false
        return true
    }
    function manterFoco() {
        if (StackView.status !== StackView.Active || dialogoAberto || historico.aberto) return
        // O ListView dá o foco à primeira linha quando as linhas trocam: a linha certa é a do mesmo jogo ou grupo.
        const mesma = _linhaSalva ? tempoDeJogo.linhas.findIndex(l => l.chave === _chaveSalva) : -1
        if (mesma >= 0) {
            irParaLinha(mesma, _linhaPeloTeclado ? Qt.TabFocusReason : Qt.OtherFocusReason)
            return
        }
        if (!_focoPerdido() && !_linhaSalva) return
        if (!_focoDoTeclado) { raiz.forceActiveFocus(); return }
        if (comDetalhe) lista.headerItem.detalhe.focarInicial()
        else if (lista.count > 0) irParaLinha(0)
        else focarConteudo()
    }
    function irParaLinha(indice, motivo) {
        if (indice < 0 || indice >= lista.count) return
        lista.positionViewAtIndex(indice, ListView.Contain)
        const linha = lista.itemAtIndex(indice)
        if (linha) linha.alvo.forceActiveFocus(motivo === undefined ? Qt.TabFocusReason : motivo)
    }

    // Sobe um nível do detalhamento; no primeiro, nada (quem chama sai da página).
    function voltarUmNivel() {
        if (_noJogo || tempoDeJogo.caminho.length <= 1) return false
        tempoDeJogo.voltar()
        return true
    }
    function irAoNivel(indice, porTeclado) {
        _focoDoTeclado = porTeclado
        _noJogo = false
        for (let n = tempoDeJogo.caminho.length - 1; n > indice; --n) tempoDeJogo.voltar()
    }
    function abrirLinha(linha, porTeclado) {
        _focoDoTeclado = porTeclado
        if (linha.temDetalhe) tempoDeJogo.entrar(linha.chave)
        else historico.abrir(linha.chave.slice(3))  // um jogo só do PC: a chave é "pc:<game_id>"
    }

    // A interface que o Aplicativo e o controle esperam de uma página.
    function focarInicial() { visoes.focarSecao(tempoDeJogo.visao) }
    function focarGrade() { focarInicial() }
    function focarConteudo() {
        const primeiro = lista.headerItem ? lista.headerItem.nextItemInFocusChain(true) : null
        if (primeiro && dentroDoConteudo(primeiro)) primeiro.forceActiveFocus(Qt.TabFocusReason)
    }
    function dentroDoConteudo(item) {
        for (let p = item; p; p = p.parent) if (p === lista) return true
        return false
    }
    function mostrarSelecao() {}
    function abrirMenuDoAtual() {}
    function xDoAtual() { return raiz.mapToItem(null, raiz.width / 2, 0).x }
    function abrirDetalhesDoAtual() {
        const foco = Window.window ? Window.window.activeFocusItem : null
        if (foco && foco.click) foco.click()
    }
    // O controle: ↑/↓ trocam de visão na coluna e, fora dela, seguem a ordem do Tab; ← volta às visões e → entra no conteúdo.
    function moverSelecao(dx, dy) {
        const foco = Window.window ? Window.window.activeFocusItem : null
        if (!foco) return false
        if (dx < 0 && dentroDoConteudo(foco)) { focarInicial(); return true }
        if (dx > 0 && !dentroDoConteudo(foco)) { focarConteudo(); return true }
        if (dy === 0) return false
        if (visoes.passar(dy)) return true
        const vizinho = foco.nextItemInFocusChain(dy > 0)
        if (!vizinho || vizinho === foco) return false
        for (let p = vizinho; p; p = p.parent) {
            if (p === raiz) { vizinho.forceActiveFocus(dy > 0 ? Qt.TabFocusReason : Qt.BacktabFocusReason); return true }
        }
        return false
    }

    focus: true
    Keys.onEscapePressed: {
        const foco = Window.window ? Window.window.activeFocusItem : null
        _focoDoTeclado = !!foco && foco.visualFocus === true
        if (!voltarUmNivel()) voltar()
    }
    // A página que sai é destruída depois de a nova abrir: o número impede que ela feche os dados da outra.
    property int _abertura: 0
    Component.onCompleted: _abertura = jogo !== "" ? tempoDeJogo.abrirNoJogo(jogo) : tempoDeJogo.abrir()
    Component.onDestruction: tempoDeJogo.fechar(_abertura)
    // Depois do foco que a própria StackView dá à página ao ativá-la.
    // Focar uma visão a escolhe, e fecharia o detalhe com que a página abriu.
    StackView.onActivated: Qt.callLater(() => {
        if (!Window.window.modalAberto) _noJogo ? raiz.forceActiveFocus() : focarInicial()
    })

    Connections {
        target: raiz.Window.window
        function onActiveFocusItemChanged() {
            const foco = raiz.Window.window.activeFocusItem
            if (!foco) return
            // Os escopos (a página, a lista, a linha) recebem o foco de passagem quando uma linha some: não contam.
            if (foco === raiz || foco === lista || foco.objectName === "linhaDoRanking") return
            raiz._linhaTinhaFoco = foco.objectName === "alvoDoRanking"
        }
    }

    Rectangle { anchors.fill: parent; color: Tema.fundo; z: -1 }

    RowLayout {
        anchors.fill: parent
        spacing: 0

        ListaDeSecoes {
            id: visoes
            objectName: "visoesDoTempoDeJogo"
            Layout.fillHeight: true
            Layout.preferredWidth: Tema.larguraDaLateral(raiz.width)
            soIcones: Tema.lateralSoComIcones(raiz.width)
            titulo: ""
            comBusca: false
            compacta: true
            raio: 0
            secoes: tempoDeJogo.visoes
            secao: tempoDeJogo.visao
            onEscolhida: id => { raiz._noJogo = false; tempoDeJogo.escolherVisao(id) }
            onEntrarNasLinhas: raiz.focarConteudo()
        }

        // A página rola por uma lista só: o que vem antes do ranking é o cabeçalho dela, e as linhas do ranking são criadas
        // só quando estão à vista (uma biblioteca grande tem centenas de jogos).
        ListView {
            id: lista
            objectName: "listaDoTempoDeJogo"
            Layout.fillWidth: true
            Layout.fillHeight: true
            readonly property real larguraDoConteudo: Math.max(0, Math.min(900, width - 48))
            readonly property real margem: Math.round((width - larguraDoConteudo) / 2)
            readonly property real larguraDaBarra: Math.round(Math.min(260, larguraDoConteudo * 0.34))
            readonly property int alturaDaLinha: 51
            boundsBehavior: Flickable.StopAtBounds
            clip: true
            model: tempoDeJogo.linhas
            ScrollBar.vertical: BarraDeRolagem {}
            RolagemDaRoda { alvo: lista }
            RolagemAoFoco { alvo: lista }
            // O cabeçalho muda de altura (aviso, cartões, gráfico): no topo, a lista continua no topo, sem cortar o caminho.
            property bool _noTopo: true
            onContentYChanged: _noTopo = Math.abs(contentY - originY) < 1
            onOriginYChanged: if (_noTopo) positionViewAtBeginning()

            // O cartão atrás das linhas (filho do contentItem, para rolar junto).
            Rectangle {
                parent: lista.contentItem
                z: -1
                x: lista.margem
                width: lista.larguraDoConteudo
                height: lista.count * lista.alturaDaLinha
                visible: lista.count > 0
                radius: 12
                color: Tema.cartao
                opacity: raiz.opacidade
                transform: Translate { x: raiz.deslizeX; y: raiz.deslizeY }
                Sombra { camadas: Tema.sombraCartao; raio: 12 }
            }

            header: Column {
                id: conteudo
                x: lista.margem
                width: lista.larguraDoConteudo
                topPadding: 20
                bottomPadding: 16
                spacing: 16
                readonly property alias detalhe: detalhe

                // Altura fixa: o caminho com botões não empurra o resto ao entrar num nível.
                RowLayout {
                    width: conteudo.width
                    height: 34
                    spacing: 8
                    // Os passos encolhem com reticências, sem passar do conteúdo.
                    RowLayout {
                        objectName: "caminhoDoTempoDeJogo"
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        Layout.alignment: Qt.AlignVCenter
                        spacing: 4
                        Repeater {
                            model: tempoDeJogo.caminho
                            RowLayout {
                                id: passo
                                required property var modelData
                                required property int index
                                readonly property bool ultimo: index === tempoDeJogo.caminho.length - 1
                                Layout.fillWidth: true
                                Layout.maximumWidth: implicitWidth
                                Layout.minimumWidth: Math.min(implicitWidth, ultimo ? 80 : 48)
                                Layout.alignment: Qt.AlignVCenter
                                spacing: 4
                                Icone {
                                    Layout.alignment: Qt.AlignVCenter
                                    visible: passo.index > 0
                                    nome: "pan-end"
                                    opacity: Tema.opacidadeApagado
                                }
                                Botao {
                                    objectName: "caminho-" + passo.index
                                    Layout.fillWidth: true
                                    Layout.maximumWidth: implicitWidth
                                    Layout.alignment: Qt.AlignVCenter
                                    visible: !passo.ultimo
                                    estilo: "plano"
                                    cortarRotulo: true
                                    text: passo.modelData
                                    onClicked: raiz.irAoNivel(passo.index, visualFocus)
                                }
                                Text {
                                    objectName: "tituloDoCaminho"
                                    Layout.fillWidth: true
                                    Layout.maximumWidth: implicitWidth
                                    Layout.alignment: Qt.AlignVCenter
                                    visible: passo.ultimo
                                    leftPadding: passo.index > 0 ? 6 : 0
                                    elide: Text.ElideRight
                                    text: passo.modelData
                                    textFormat: Text.PlainText
                                    color: Tema.texto
                                    font { family: Tema.fonte; pixelSize: Tema.titulo2; weight: Tema.pesoTitulo2 }
                                    Accessible.role: Accessible.Heading
                                    Accessible.name: text
                                }
                            }
                        }
                    }
                }

                // O período: Semana, Mês, Ano e Todo o período, e as setas ‹ › para os anteriores.
                Flow {
                    width: conteudo.width
                    spacing: 12
                    Rectangle {
                        implicitWidth: periodos.implicitWidth + 6
                        implicitHeight: periodos.implicitHeight + 6
                        width: implicitWidth
                        height: implicitHeight
                        radius: 9
                        color: Tema.botao
                        Grid {
                            id: periodos
                            // Numa linha só, se couber; senão, dois por linha.
                            readonly property real numaLinha: {
                                let soma = 6
                                for (let i = 0; i < botoesDoPeriodo.count; ++i) soma += botoesDoPeriodo.itemAt(i) ? botoesDoPeriodo.itemAt(i).implicitWidth : 0
                                return soma
                            }
                            columns: numaLinha <= conteudo.width ? 4 : 2
                            anchors.centerIn: parent
                            Accessible.role: Accessible.Grouping
                            Accessible.name: qsTr("Período")
                            Repeater {
                                id: botoesDoPeriodo
                                model: [
                                    { id: "semana", nome: qsTr("Semana") },
                                    { id: "mes", nome: qsTr("Mês") },
                                    { id: "ano", nome: qsTr("Ano") },
                                    { id: "tudo", nome: qsTr("Todo o período") }
                                ]
                                BotaoDoPeriodo {
                                    required property var modelData
                                    objectName: "periodo-" + modelData.id
                                    text: modelData.nome
                                    checked: tempoDeJogo.periodo === modelData.id
                                    onClicked: tempoDeJogo.escolherPeriodo(modelData.id)
                                }
                            }
                        }
                    }
                    // Em "Todo o período" não há setas, e o rótulo repetiria o botão.
                    Row {
                        height: Math.max(34, rotuloDoPeriodo.implicitHeight)
                        spacing: 4
                        visible: tempoDeJogo.periodo !== "tudo"
                        Botao {
                            objectName: "periodoAnterior"
                            anchors.verticalCenter: parent.verticalCenter
                            estilo: "plano"
                            icone: "go-previous"
                            dica: qsTr("Período anterior")
                            onClicked: tempoDeJogo.deslocar(-1)
                        }
                        TextMetrics { id: periodoNumaLinha; text: rotuloDoPeriodo.text; font: rotuloDoPeriodo.font }
                        Text {
                            id: rotuloDoPeriodo
                            objectName: "rotuloDoPeriodo"
                            anchors.verticalCenter: parent.verticalCenter
                            width: Math.min(Math.ceil(periodoNumaLinha.advanceWidth) + 4, conteudo.width - 2 * 34 - 2 * parent.spacing)
                            leftPadding: 2
                            rightPadding: 2
                            wrapMode: Text.Wrap
                            horizontalAlignment: Text.AlignHCenter
                            text: tempoDeJogo.rotuloDoPeriodo
                            textFormat: Text.PlainText
                            color: Tema.texto
                            font { family: Tema.fonte; pixelSize: Tema.corpo; weight: Tema.pesoForte }
                            Accessible.role: Accessible.StaticText
                            Accessible.name: text
                        }
                        Botao {
                            objectName: "proximoPeriodo"
                            anchors.verticalCenter: parent.verticalCenter
                            enabled: tempoDeJogo.podeAvancar
                            estilo: "plano"
                            icone: "go-next"
                            dica: qsTr("Próximo período")
                            onClicked: tempoDeJogo.deslocar(1)
                        }
                    }
                }

                Item {
                    width: conteudo.width
                    height: 200
                    visible: tempoDeJogo.carregando
                    Girador {
                        objectName: "carregandoTempoDeJogo"
                        anchors.centerIn: parent
                        width: 32
                        height: 32
                        visible: tempoDeJogo.carregando
                        running: visible
                        Accessible.name: qsTr("Carregando")
                    }
                }

                // Tudo o que depende dos números entra junto, pela mola.
                Column {
                    id: corpo
                    width: conteudo.width
                    spacing: 16
                    visible: !tempoDeJogo.carregando
                    opacity: raiz.opacidade
                    transform: Translate { x: raiz.deslizeX; y: raiz.deslizeY }

                    Rectangle {
                        id: avisoDaConta
                        objectName: "avisoDaContaPlaystation"
                        width: corpo.width
                        // Sem largura para o texto ao lado do botão, o botão vai para baixo.
                        readonly property bool empilhado: width < 400
                        height: Math.max(56, textoDoAviso.implicitHeight + 24 + (empilhado ? conectar.height + 10 : 0))
                        visible: !tempoDeJogo.contaConectada && !raiz.emHabitos && !raiz.comDetalhe
                        radius: 12
                        color: Tema.cartao
                        Sombra { camadas: Tema.sombraCartao; raio: 12 }
                        Icone {
                            id: iconeDoAviso
                            anchors { left: parent.left; leftMargin: 14; verticalCenter: textoDoAviso.verticalCenter }
                            nome: "dialog-information"
                            cor: Tema.textoSecundario
                        }
                        Text {
                            id: textoDoAviso
                            objectName: "textoDoAvisoDaConta"
                            x: iconeDoAviso.x + iconeDoAviso.width + 12
                            y: avisoDaConta.empilhado ? 12 : (avisoDaConta.height - height) / 2
                            width: (avisoDaConta.empilhado ? avisoDaConta.width - 2 : conectar.x) - x - 12
                            text: tempoDeJogo.temPlaystation
                                ? qsTr("Conecte a conta PlayStation para atualizar o tempo jogado no PS4 e no PS5.")
                                : qsTr("Conecte a conta PlayStation para incluir o tempo jogado no PS4 e no PS5.")
                            textFormat: Text.PlainText
                            wrapMode: Text.Wrap
                            color: Tema.texto
                            font { family: Tema.fonte; pixelSize: Tema.corpo }
                        }
                        Botao {
                            id: conectar
                            objectName: "botaoConectarPlaystation"
                            x: avisoDaConta.empilhado ? textoDoAviso.x : avisoDaConta.width - width - 11
                            y: avisoDaConta.empilhado ? textoDoAviso.y + textoDoAviso.height + 10 : (avisoDaConta.height - height) / 2
                            text: qsTr("Conectar conta")
                            onClicked: preferencias.abrir("contas")
                        }
                    }

                    // Os dados do PlayStation que não puderam ser lidos, ou que recomeçaram.
                    Text {
                        objectName: "avisoDosDadosPlaystation"
                        width: corpo.width
                        visible: text !== ""
                        text: tempoDeJogo.avisoDosDados
                        textFormat: Text.PlainText
                        wrapMode: Text.Wrap
                        color: Tema.texto
                        font { family: Tema.fonte; pixelSize: Tema.corpo }
                    }

                    // Os cartões: tempo, % do total, jogos, média por sessão e, no Resumo, os mais jogados.
                    Flow {
                        id: cartoes
                        objectName: "cartoesDoTempoDeJogo"
                        width: corpo.width
                        spacing: 12
                        visible: repetidorDosCartoes.count > 0
                        readonly property int colunas: Math.max(1, Math.min(repetidorDosCartoes.count, Math.floor((width + spacing) / (150 + spacing))))
                        readonly property real larguraDoCartao: (width - (colunas - 1) * spacing) / colunas
                        Repeater {
                            id: repetidorDosCartoes
                            objectName: "repetidorDosCartoes"
                            model: tempoDeJogo.cartoes
                            Rectangle {
                                id: cartao
                                required property var modelData
                                readonly property string valor: modelData.valor
                                readonly property bool asterisco: modelData.asterisco
                                width: cartoes.larguraDoCartao
                                height: 74
                                radius: 12
                                color: Tema.cartao
                                Accessible.role: Accessible.StaticText
                                Accessible.name: valor + (asterisco ? "*" : "")
                                Accessible.description: modelData.rotulo
                                Sombra { camadas: Tema.sombraCartao; raio: 12 }
                                // Um número novo chega deslizando um pouco, como o resto do conteúdo.
                                onValorChanged: if (Tema.animacoes) chegada.restart()
                                Column {
                                    id: textosDoCartao
                                    anchors { left: parent.left; right: parent.right; margins: 14; verticalCenter: parent.verticalCenter }
                                    spacing: 2
                                    transform: Translate { id: deslizeDoCartao }
                                    Text {
                                        width: parent.width
                                        elide: Text.ElideRight
                                        text: cartao.valor + (cartao.asterisco ? "*" : "")
                                        textFormat: Text.PlainText
                                        // O nome longo de um jogo diminui antes de ser cortado.
                                        fontSizeMode: Text.HorizontalFit
                                        minimumPixelSize: Tema.titulo4
                                        color: Tema.texto
                                        font { family: Tema.fonte; pixelSize: Tema.titulo1; weight: Tema.pesoTitulo1 }
                                    }
                                    Text {
                                        width: parent.width
                                        elide: Text.ElideRight
                                        text: cartao.modelData.rotulo
                                        textFormat: Text.PlainText
                                        color: Tema.textoSecundario
                                        font { family: Tema.fonte; pixelSize: Tema.legenda + 1 }
                                    }
                                }
                                ParallelAnimation {
                                    id: chegada
                                    NumberAnimation { target: deslizeDoCartao; property: "y"; from: 8; to: 0; duration: Tema.duracaoCurta; easing.type: Easing.OutCubic }
                                    NumberAnimation { target: textosDoCartao; property: "opacity"; from: 0.2; to: 1; duration: Tema.duracaoCurta; easing.type: Easing.OutCubic }
                                }
                            }
                        }
                    }

                    Text {
                        objectName: "notaSemData"
                        width: corpo.width
                        visible: text !== ""
                        text: tempoDeJogo.notaSemData
                        textFormat: Text.PlainText
                        wrapMode: Text.Wrap
                        color: Tema.textoSecundario
                        font { family: Tema.fonte; pixelSize: Tema.legenda + 1 }
                    }

                    GraficoDoTempoDeJogo {
                        width: corpo.width
                        visible: tempoDeJogo.visao === "resumo" && !raiz.comDetalhe && tempoDeJogo.grafico.some(b => b.pc + b.ps > 0)
                        barras: tempoDeJogo.grafico
                        progresso: raiz.progresso
                    }

                    GradeDosHabitos {
                        width: corpo.width
                        visible: raiz.emHabitos
                        habitos: tempoDeJogo.habitos
                        progresso: raiz.progresso
                    }

                    DetalheDoTituloPlaystation {
                        id: detalhe
                        width: corpo.width
                        visible: raiz.comDetalhe
                        dados: tempoDeJogo.detalhe
                        onMesclar: dialogoMesclar.abrir(tempoDeJogo.detalhe.chave)
                        onSeparar: tempoDeJogo.separar(tempoDeJogo.detalhe.chave)
                        onAbrirHistorico: (jogoId, doPlaystation) => historico.abrir(jogoId, doPlaystation)
                    }
                }
            }

            delegate: FocusScope {
                id: linha
                required property var modelData
                required property int index
                readonly property string chave: modelData.chave
                readonly property string nome: modelData.nome
                readonly property string plataforma: modelData.plataforma
                readonly property real fracao: modelData.fracao
                readonly property real fracaoPs: modelData.fracaoPs
                readonly property bool ehPlaystation: modelData.ehPlaystation
                readonly property alias alvo: alvo
                readonly property alias capa: capa
                readonly property alias trilho: trilho
                readonly property alias barra: barra
                readonly property alias barraDoPc: barraDoPc
                readonly property alias barraDaPs: barraDaPs
                objectName: "linhaDoRanking"
                width: lista.width
                height: lista.alturaDaLinha
                opacity: raiz.opacidade
                transform: Translate { x: raiz.deslizeX; y: raiz.deslizeY }

                Item {
                    x: lista.margem
                    width: lista.larguraDoConteudo
                    height: parent.height
                    Rectangle {
                        width: parent.width
                        height: 1
                        visible: linha.index > 0
                        color: Tema.sombraDoCartao
                    }
                    Rectangle {
                        anchors { fill: parent; topMargin: linha.index > 0 ? 1 : 0 }
                        topLeftRadius: linha.index === 0 ? 12 : 0
                        topRightRadius: topLeftRadius
                        bottomLeftRadius: linha.index === lista.count - 1 ? 12 : 0
                        bottomRightRadius: bottomLeftRadius
                        color: alvo.down ? Tema.linhaPressionada : alvo.hovered ? Tema.linhaSobre : "transparent"
                    }
                    IconeDaConquista {
                        id: capa
                        objectName: "capaDoRanking"
                        anchors { left: parent.left; leftMargin: 14; verticalCenter: parent.verticalCenter; verticalCenterOffset: 0.5 }
                        visible: linha.modelData.ehJogo
                        assincrona: true
                        iconeDoLadrilho: "input-gaming"
                        url: linha.modelData.capa
                    }
                    Column {
                        anchors {
                            left: parent.left; leftMargin: capa.visible ? 14 + capa.width + 12 : 14
                            right: direita.left; rightMargin: 12
                            verticalCenter: parent.verticalCenter; verticalCenterOffset: 0.5
                        }
                        spacing: 3
                        Text {
                            width: parent.width
                            elide: Text.ElideRight
                            text: linha.nome
                            textFormat: Text.PlainText
                            color: Tema.texto
                            font { family: Tema.fonte; pixelSize: Tema.corpo }
                        }
                        Text {
                            width: parent.width
                            visible: text !== ""
                            elide: Text.ElideRight
                            text: linha.plataforma
                            textFormat: Text.PlainText
                            color: Tema.textoSecundario
                            font { family: Tema.fonte; pixelSize: Tema.legenda }
                        }
                    }
                    Button {
                        id: alvo
                        focus: true  // o ListView dá o foco à linha atual; dentro dela, ao botão
                        objectName: "alvoDoRanking"
                        anchors.fill: parent
                        focusPolicy: Qt.StrongFocus
                        hoverEnabled: true
                        contentItem: Item {}
                        background: Item {}
                        Accessible.role: Accessible.Button
                        Accessible.name: linha.nome
                        Accessible.description: linha.plataforma !== ""
                            ? qsTr("%1, %2").arg(linha.modelData.texto).arg(linha.plataforma) : linha.modelData.texto
                        Keys.onReturnPressed: click()
                        Keys.onEnterPressed: click()
                        Keys.onUpPressed: linha.index > 0 ? raiz.irParaLinha(linha.index - 1) : raiz.moverSelecao(0, -1)
                        Keys.onDownPressed: raiz.irParaLinha(linha.index + 1)
                        Keys.onLeftPressed: raiz.focarInicial()
                        onActiveFocusChanged: if (activeFocus) {
                            lista.currentIndex = linha.index  // o ListView não destrói a linha atual ao rolar
                            raiz._chaveComFoco = linha.chave
                            raiz._linhaPeloTeclado = visualFocus
                        }
                        onClicked: raiz.abrirLinha(linha.modelData, visualFocus)
                        HoverHandler { cursorShape: Qt.PointingHandCursor }
                        AnelDeFoco {
                            ativo: alvo.visualFocus
                            raioSuperior: linha.index === 0 ? 12 : 0
                            raioInferior: linha.index === lista.count - 1 ? 12 : 0
                            afastamento: -2
                        }
                    }
                    Row {
                        id: direita
                        anchors { right: parent.right; rightMargin: 14; verticalCenter: parent.verticalCenter; verticalCenterOffset: 0.5 }
                        spacing: 12
                        // A barra do PC e a da PlayStation lado a lado (o jogo mesclado tem as duas); na mola a barra pode
                        // passar do alvo, nunca do trilho.
                        Rectangle {
                            id: trilho
                            anchors.verticalCenter: parent.verticalCenter
                            width: lista.larguraDaBarra
                            height: 8
                            radius: 4
                            color: Tema.trilhoDaBarra
                            Item {
                                id: barra
                                readonly property real partePs: linha.fracao > 0 ? width * Math.min(1, linha.fracaoPs / linha.fracao) : 0
                                width: Math.min(trilho.width, trilho.width * linha.fracao * Math.max(0, raiz.progresso))
                                height: parent.height
                                Rectangle {
                                    id: barraDoPc
                                    width: barra.width - barra.partePs
                                    height: parent.height
                                    topLeftRadius: 4
                                    bottomLeftRadius: 4
                                    topRightRadius: barra.partePs > 0 ? 0 : 4
                                    bottomRightRadius: topRightRadius
                                    color: Tema.barraDoPc
                                }
                                Rectangle {
                                    id: barraDaPs
                                    x: barraDoPc.width
                                    width: barra.partePs
                                    height: parent.height
                                    topRightRadius: 4
                                    bottomRightRadius: 4
                                    topLeftRadius: barraDoPc.width > 0 ? 0 : 4
                                    bottomLeftRadius: topLeftRadius
                                    color: Tema.barraDaPlaystation
                                }
                            }
                        }
                        Text {
                            anchors.verticalCenter: parent.verticalCenter
                            width: 84
                            horizontalAlignment: Text.AlignRight
                            elide: Text.ElideLeft
                            text: linha.modelData.texto
                            textFormat: Text.PlainText
                            color: Tema.texto
                            font { family: Tema.fonte; pixelSize: Tema.corpo }
                        }
                        Icone {
                            anchors.verticalCenter: parent.verticalCenter
                            nome: "go-next"
                            opacity: Tema.opacidadeApagado
                        }
                    }
                }
            }

            footer: Item {
                width: lista.width
                height: vazio.visible ? vazio.height + 24 : 24
                EstadoVazio {
                    id: vazio
                    objectName: "tempoDeJogoVazio"
                    x: lista.margem
                    width: lista.larguraDoConteudo
                    height: 320
                    visible: !tempoDeJogo.carregando && !raiz.emHabitos && !raiz.comDetalhe && lista.count === 0
                    icone: "tempo-de-jogo"
                    titulo: qsTr("Nenhum tempo de jogo neste período")
                    descricao: tempoDeJogo.periodo === "tudo" ? qsTr("O tempo dos jogos abertos pelo Kyron aparecerá aqui.")
                        : qsTr("Escolha outro período para ver o tempo de jogo.")
                }
            }
        }
    }

    DialogoMesclarVersoes {
        id: dialogoMesclar
        onRetornoPerdido: lista.headerItem.detalhe.focarInicial()
        onConflito: (item, com, vencedor) => {
            confirmacaoDaMescla.item = item
            confirmacaoDaMescla.com = com
            confirmacaoDaMescla.vencedor = vencedor
            confirmacaoDaMescla.abrir()
            confirmacaoDaMescla.retorno = null  // o foco de antes era do "Mesclar versões", que fechou
        }
    }
    DialogoDeConfirmacao {
        id: confirmacaoDaMescla
        objectName: "confirmacaoDaMescla"
        property string item
        property string com
        property string vencedor
        titulo: qsTr("Mesclar versões?")
        corpo: qsTr("Os dois jogos têm status, nota ou anotação diferentes. Ao mesclar, passam a valer os de %1. O botão \"Separar versões\" devolve os valores de cada um, se nada for editado depois da mescla.")
            .arg(vencedor)
        rotuloConfirmar: qsTr("Mesclar")
        onConfirmado: tempoDeJogo.mesclar(item, com)
        onRetornoPerdido: lista.headerItem.detalhe.focarInicial()
    }
}
