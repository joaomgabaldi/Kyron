# ligacao_zerado.py
#
# Copyright 2026 joaomgabaldi
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""Liga um jogo de Jogos Zerados ao jogo da biblioteca que tem o mesmo appID.

Um zerado recriado pelo backup (ou reinstalado de outra pasta) não casa com o atalho novo, e a página
ficaria com as duas versões. Quando o jogo da biblioteca ganha o appID da Steam, os dados do zerado passam
para ele e o zerado sai.

Sem zerado, vale o mesmo para um jogo removido ("Jogos removidos"), ou que acaba de perder o atalho, quando o da biblioteca acabou de ser importado: é a
reinstalação que nem o atalho nem o nome reconheceram.

Liga só sem dúvida: exatamente um zerado e um jogo da biblioteca com aquele appID; o resto fica como está,
com uma linha no log.
"""

import logging

from kyron import shared
from kyron.jogo import Jogo
from kyron.playstation import versoes
from kyron.store.managers.async_manager import esperar_gravacoes
from kyron.utils.thread_principal import eh_thread_principal, na_thread_principal
from kyron.utils import game_logo, session_fita, session_wallpaper
from kyron.utils.save_cover import save_cover


def agendar(jogo: Jogo) -> None:
    """Pede a ligação na thread principal; seguro de qualquer thread."""
    na_thread_principal(ligar_zerado, jogo)


def _mover_capa(zerado: Jogo, jogo: Jogo) -> None:
    # A escolhida à mão para o que fica nunca é trocada, nem a que ainda não coube em disco.
    if jogo.capa_manual or jogo.capa_da_sessao is not None:
        return
    # Pela troca de capa normal: invalida as cópias animadas da capa anterior (o nome delas é só o id).
    origem = zerado.get_cover_path()
    if origem is not None:
        save_cover(jogo.game_id, origem)


def mover_escolhas(zerado: Jogo, jogo: Jogo) -> None:
    """Leva a escolha manual do zerado, só se o jogo não tiver uma própria.

    Escolha própria é qualquer decisão travada, não só um arquivo (logo "title", parede "none");
    só ``"auto"`` conta como vazio. Levanta ``OSError`` se algo não foi copiado: o zerado, que sai depois, seria o único a tê-lo.
    """
    esperar_gravacoes()  # um logo ou papel de parede recém-aplicado ainda pode estar a caminho do disco
    if game_logo.logo_choice(zerado) == "manual" and game_logo.logo_choice(jogo) == "auto":
        if (logo := game_logo.cached_logo_path(zerado)) is not None:
            if game_logo.save_manual_logo(jogo.game_id, jogo.name, logo) is None:
                raise OSError("logo não copiado")
    if (
        session_wallpaper.escolha(zerado) == "manual"
        and session_wallpaper.escolha(jogo) == "auto"
        and (parede := session_wallpaper.imagem_escolhida(zerado.game_id)) is not None
    ):
        if session_wallpaper.salvar_escolha(
            jogo.game_id, jogo.name, parede,
            session_wallpaper.posicoes_escolhidas(zerado.game_id),
        ) is None:
            raise OSError("papel de parede não copiado")
    if (cor := session_fita.cor_escolhida(zerado.game_id)) is not None and not (
        session_fita.escolhida(jogo.game_id)
    ):
        session_fita.salvar_cor(jogo.game_id, jogo.name, cor)
        if session_fita.cor_escolhida(jogo.game_id) is None:
            raise OSError("cor da iluminação não copiada")
    elif (
        (brilho := session_fita.brilho_escolhido(zerado.game_id)) is not None
        and session_fita.brilho_gravado(jogo.game_id) is None
    ):
        # O brilho próprio também é escolha do zerado, e o arquivo dele vai embora com a ligação.
        session_fita.salvar_brilho(jogo.game_id, jogo.name, brilho)


# As escolhas por jogo que o registro guarda: as do que sai valem onde a pessoa não mexeu no que fica.
_ESCOLHAS = (
    "run_as_admin", "track_process", "process_executable", "track_updates", "aviso_dos_inis_ligado", "conquistas",
    "ludusavi_nome", "saves_local_desconhecido_avisado", "backup_dos_saves_desligado", "idioma_proprio", "nome_proprio",
    "capa_manual",
)  # fmt: skip


def _somar(zerado: Jogo, jogo: Jogo) -> None:
    jogo.playtime = (jogo.playtime or 0) + (zerado.playtime or 0)
    jogo.last_played = max(jogo.last_played or 0, zerado.last_played or 0)
    versoes.trazer(zerado, jogo)
    for campo in _ESCOLHAS:
        if getattr(jogo, campo) == getattr(Jogo, campo):
            setattr(jogo, campo, getattr(zerado, campo))


def ligar_zerado(jogo: Jogo) -> bool:
    """Liga ``jogo`` ao zerado de mesmo appID ou, recém-importado, ao removido. True: ligou."""
    assert eh_thread_principal(), "ligar_zerado toca a store e a fila de avisos"
    appid = getattr(jogo, "steam_appid", None)
    # Os do PlayStation ficam de fora dos dois lados: têm o appID da versão de PC, mas são outro registro.
    if not appid or jogo.removed or jogo.blacklisted or jogo.do_playstation:
        return False

    do_pc = [g for g in shared.store if g.steam_appid == appid and not g.do_playstation]
    zerados = [g for g in do_pc if g.zerado]
    vivos = [g for g in do_pc if not g.removed and not g.blacklisted]
    removido = None
    no_lugar = [g for g in vivos if not shared.store.sumiu(g)]
    if not zerados and no_lugar == [jogo] and jogo.shortcut_path and jogo.added == shared.import_time:
        removido = shared.store.candidato_removido(jogo, appid, so_appid=True)
    if removido is None and (len(zerados) != 1 or vivos != [jogo]):
        logging.info(
            "Sem ligação de zerado para o appID %s: %d zerado(s), %d jogo(s) na biblioteca",
            appid, len(zerados), len(vivos),
        )
        return False
    zerado = removido or zerados[0]

    # Antes da junção, que apaga os arquivos do zerado: a capa escolhida à mão não se refaz. Sem ela, os dois ficam.
    try:
        mover_escolhas(zerado, jogo)
        _mover_capa(zerado, jogo)  # por último: se as escolhas falham, a capa do jogo fica
    except OSError as erro:
        logging.warning("Ligação de %s adiada: arquivos não copiados: %s", jogo.name, erro)
        return False

    # Grava o jogo antes de apagar o zerado. O `jogo_excluido` da store fecha a página de detalhes dele; aberta, uma ação ali reviveria o arquivo apagado.
    if not shared.store.absorver(zerado, jogo, lambda: _somar(zerado, jogo)):
        logging.warning("Ligação de %s desfeita: não foi possível gravar", jogo.name)
        return False
    jogo.update()

    if removido is None and shared.aplicativo is not None:
        # Texto puro: a fila de avisos não interpreta markup.
        shared.aplicativo.avisos.adicionar(
            _("Os dados de {} em Jogos Zerados foram transferidos para a biblioteca").format(
                jogo.name
            )
        )
    return True
