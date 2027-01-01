# jogos_removidos.py
#
# SPDX-License-Identifier: GPL-3.0-or-later

""""Jogos removidos": o que saiu da biblioteca ou de Jogos Zerados, com tudo guardado, para voltar ou ser excluído de vez.

É o único lugar do app que exclui um jogo. Um jogo cujo atalho não está mais na pasta pede outro pela janela de escolher atalho
da restauração (`ContinuacaoDaRestauracao`). Só na thread principal.
"""

import weakref
from datetime import datetime
from pathlib import Path
from typing import Any

from PySide6.QtCore import Property, QObject, Signal, Slot

from kyron import idioma, shared
from kyron.importer.shortcuts_source import atalhos_da_pasta
from kyron.jogo import Jogo
from kyron.modelos.ordem import _url_da_capa  # noqa: PLC2701
from kyron.playstation import versoes
from kyron.store.store import _path_key
from kyron.utils.format_playtime import format_playtime
from kyron.utils.texto import sem_acento_nem_caixa


def _esta_na_lista(jogo: Jogo) -> bool:
    """Também o do PlayStation retirado de um cartão que segue na biblioteca: zerado, ele não aparece em Jogos Zerados."""
    return jogo.em_removidos or (jogo.zerado and versoes.encoberto(jogo))


def removidos() -> list[Jogo]:
    """Em ordem de nome."""
    return sorted((jogo for jogo in shared.store if _esta_na_lista(jogo)), key=lambda jogo: sem_acento_nem_caixa(jogo.name))


def _detalhe(jogo: Jogo) -> str:
    """A plataforma, no PlayStation (o mesmo nome pode estar na lista também pelo PC), o tempo jogado e a data, se houver."""
    partes = [versoes.plataforma_de(jogo).upper()] if jogo.do_playstation else []
    partes.append(format_playtime(versoes.tempo_e_ultima(jogo)[0]))
    if jogo.removido_em:
        partes.append(_("Removido em {}").format(idioma.data_curta(datetime.fromtimestamp(jogo.removido_em))))
    return " · ".join(partes)


def _precisa_de_atalho(jogo: Jogo) -> bool:
    """Sem o atalho na pasta, a importação seguinte tiraria o jogo da biblioteca de novo."""
    if jogo.zerado_removido or jogo.do_playstation:
        return False
    if jogo.source == "imported":
        return not jogo.executable
    if not jogo.shortcut_path:
        return True
    chave = _path_key(jogo.shortcut_path)
    return not any(_path_key(str(caminho)) == chave for caminho in atalhos_da_pasta())


class JogosRemovidos(QObject):
    """O estado do `JanelaDosRemovidos.qml` (contexto `jogosRemovidos`)."""

    alterado = Signal()

    def __init__(self, aplicativo: Any, restauracao: Any, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._aplicativo = aplicativo
        self._restauracao = restauracao
        self._aberto = False
        self._jogos: list[dict[str, str]] = []

    @Property(bool, notify=alterado)
    def aberto(self) -> bool:
        return self._aberto

    @Property("QVariantList", notify=alterado)  # type: ignore[arg-type]
    def jogos(self) -> list[dict[str, str]]:
        return self._jogos

    @Slot()
    def abrir(self) -> None:
        self._aberto = True
        self._reler()

    @Slot()
    def fechar(self) -> None:
        self._aberto = False
        self.alterado.emit()

    def _reler(self) -> None:
        self._jogos = [
            {
                "id": jogo.game_id,
                "nome": jogo.name,
                "detalhe": _detalhe(jogo),
                "capa": _url_da_capa(versoes.capa_de(jogo)[1]),
            }
            for jogo in removidos()
        ]
        self.alterado.emit()

    def _da_lista(self, jogo_id: str) -> Jogo | None:
        """Só um jogo que ainda está em "Jogos removidos": uma importação pode tê-lo trazido de volta com a janela aberta."""
        jogo = shared.store.get(jogo_id)
        return jogo if jogo is not None and _esta_na_lista(jogo) else None

    @Slot(str)
    def restaurar(self, jogo_id: str) -> None:
        if (jogo := self._da_lista(jogo_id)) is None:
            self._reler()
            return
        if not _precisa_de_atalho(jogo):
            jogo.restaurar()
            jogo.save()
            jogo.update()
            self._aplicativo.avisos.adicionar(
                (_("{} devolvido a Jogos Zerados") if jogo.zerado else _("{} restaurado")).format(jogo.name)
            )
            self._reler()
            return
        local = shared.schema.get_string("shortcuts-location")
        if not local or not Path(local).expanduser().is_dir():
            self._aplicativo.pedir_dialogo(
                _("Pasta de atalhos não encontrada"),
                _("Selecione a pasta de atalhos em Preferências > Importação e tente novamente."),
                [],
                lambda: None,
            )
            return
        eu = weakref.ref(self)
        nome = jogo.name

        def voltou() -> None:
            if (modelo := eu()) is None:
                return
            # O jogo pode ter mudado de id ao ser adotado pelo atalho: vale o objeto.
            if not jogo.removed and shared.store.get(jogo.game_id) is jogo:
                modelo._aplicativo.avisos.adicionar(_("{} restaurado").format(nome))  # noqa: SLF001
            modelo._reler()  # noqa: SLF001

        self._restauracao.escolherParaRemovido(jogo_id, voltou)

    @Slot(str)
    def excluir(self, jogo_id: str) -> None:
        if (jogo := self._da_lista(jogo_id)) is None:
            self._reler()
            return
        eu = weakref.ref(self)

        def responder(confirmou: bool) -> None:
            if confirmou and (modelo := eu()) is not None:
                modelo._excluir_de_vez(jogo_id)  # noqa: SLF001

        self._aplicativo.pedir_confirmacao(
            _("Excluir {}?").format(jogo.name),
            _("Tem certeza que deseja excluir este jogo? Esta ação é irreversível."),
            _("Excluir"),
            responder,
            destrutivo=True,
        )

    def _excluir_de_vez(self, jogo_id: str) -> None:
        # De novo: a pergunta ficou na tela, e o jogo pode ter voltado à biblioteca.
        if (jogo := self._da_lista(jogo_id)) is not None:
            nome = jogo.name
            excluiu = shared.store.excluir(jogo)
            self._aplicativo.avisos.adicionar(
                (_("{} excluído") if excluiu else _("Não foi possível excluir {}. Tente novamente.")).format(nome)
            )
        self._reler()
