import QtQuick
import QtQuick.Window

// A rolagem acompanha o foco: o item focado dentro do `alvo` (pelo Tab, pelas setas, pelo controle ou por código) fica à
// vista. Vai dentro da lista, como a `RolagemDaRoda`. Numa lista que cria as linhas aos poucos, quem dá o foco cria a linha
// antes (`positionViewAtIndex`).
Item {
    id: rolagem

    property Flickable alvo: null

    // Rola tudo o que há de rolável entre o item e `ate` (inclusive), de dentro para fora, sem passar do começo nem do fim.
    function mostrar(item, ate) {
        const folga = 8
        const limite = ate || alvo
        for (let p = item.parent; p; p = p.parent) {
            if (typeof p.contentY === "number" && typeof p.contentHeight === "number" && p.contentItem) {
                const topo = item.mapToItem(p.contentItem, 0, 0).y, base = topo + item.height
                const minimo = p.originY - p.topMargin
                // O item além do fim: a página acabou de trocar e a altura do conteúdo ainda é a da anterior.
                const maximo = Math.max(minimo, Math.max(p.originY + p.contentHeight + p.bottomMargin, base) - p.height)
                if (topo < p.contentY) p.contentY = Math.max(minimo, topo - folga)
                else if (base > p.contentY + p.height) p.contentY = Math.min(maximo, base - p.height + folga)
            }
            if (p === limite) return
        }
    }

    Connections {
        target: rolagem.alvo ? rolagem.Window.window : null
        function onActiveFocusItemChanged() {
            const foco = rolagem.Window.window ? rolagem.Window.window.activeFocusItem : null
            // Pelo clique ou pela volta à janela, a pessoa já vê o que quer: a lista não sai do lugar sob o ponteiro.
            if (foco && (foco.focusReason === Qt.MouseFocusReason || foco.focusReason === Qt.ActiveWindowFocusReason)) return
            for (let p = foco; p; p = p.parent)
                if (p === rolagem.alvo.contentItem) { rolagem.mostrar(foco); return }
        }
    }
}
