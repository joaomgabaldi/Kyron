import QtQuick

// A roda do mouse nas listas rolantes, igual em todas: com os efeitos de animação do Windows, a mola (`RolagemPorMola`); sem
// eles, cada entalhe anda de uma vez `pow(altura visível, 2/3)` pixels (cerca de 78 nas Preferências; o `Flickable` puro anda
// uns 23). Só o mouse: o painel tátil já rola pelo próprio `Flickable`.
Item {
    id: roda

    required property Flickable alvo
    property bool ativa: true
    // A área em volta da lista onde a roda (e o painel tátil) também vale: as laterais de uma grade mais estreita que a página.
    property Item laterais: null

    readonly property real passo: Math.pow(alvo.height, 2 / 3)
    readonly property alias mola: mola
    // O `WheelHandler` segura o giro mesmo sem o aceitar: a lista que cabe inteira o deixa para a de fora.
    readonly property bool cabeRolar: alvo.contentHeight + alvo.topMargin + alvo.bottomMargin > alvo.height

    function rolar(entalhes) {
        const topo = alvo.originY - alvo.topMargin
        const fim = Math.max(topo, alvo.originY + alvo.contentHeight + alvo.bottomMargin - alvo.height)
        if (fim <= topo) return false
        alvo.contentY = Math.max(topo, Math.min(alvo.contentY + entalhes * passo, fim))
        return true
    }
    function girar(event) {
        const entalhes = -event.angleDelta.y / 120
        event.accepted = Tema.animacoes ? mola.empurrar(entalhes) : rolar(entalhes)
    }

    RolagemPorMola { id: mola; objectName: "molaDaRoda"; alvo: roda.alvo; ativa: false }
    WheelHandler {
        parent: roda.alvo
        enabled: roda.ativa && roda.cabeRolar
        acceptedDevices: PointerDevice.Mouse
        acceptedModifiers: Qt.NoModifier
        onWheel: event => roda.girar(event)
    }
    WheelHandler {
        parent: roda.laterais ? roda.laterais : roda
        enabled: roda.ativa && roda.laterais !== null
        acceptedDevices: PointerDevice.Mouse | PointerDevice.TouchPad
        acceptedModifiers: Qt.NoModifier
        onWheel: event => roda.girar(event)
    }
}
