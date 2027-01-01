# edicao.py
#
# Copyright 2022-2024 kramo
# Copyright 2026 joaomgabaldi
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""A regra da edição de um jogo, sem tela: `Formulario`, `validar` e `aplicar`. Roda na thread principal."""

import dataclasses
import logging
import re
import threading
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from queue import Empty, SimpleQueue
from time import time
from typing import Any, Callable, Literal, Optional

from PIL import Image, UnidentifiedImageError

from kyron import shared
from kyron.conquistas import fontes, historico
from kyron.emuladores import aplicacao, idiomas, ini
from kyron.emuladores import varredura as varredura_dos_inis
from kyron.errors.friendly_error import FriendlyError
from kyron.jogo import STATUS_LABELS, Jogo
from kyron.store.managers.async_manager import esperar_gravacoes, rodar_na_gravacao
from kyron.store.managers.sgdb_manager import SgdbManager
from kyron.utils import capa_video, copias_animadas, game_logo, session_fita, session_wallpaper
from kyron.utils.download import MAX_IMAGE_BYTES
from kyron.utils.game_folder import CLIENTES_DE_LOJA, pasta_do_jogo
from kyron.utils.imagem import ImagemInvalida, conferir
from kyron.utils.ligacao_zerado import ligar_zerado
from kyron.utils.run_executable import aumid_from_command
from kyron.utils.save_cover import _temporario, composite_cover, convert_cover, save_cover  # noqa: PLC2701
from kyron.utils.steam import STEAM_METADATA_VERSION, exibir_data_de_lancamento, format_release_date
from kyron.utils.thread_principal import na_thread_principal

# Os valores gravados do seletor de status: "" ("Sem status") e as chaves de STATUS_LABELS.
STATUS_VALUES = ("", *STATUS_LABELS)
# Os do suporte a controle: None é "não informado".
CONTROLLER_VALUES = (None, "full", "partial")
# As imagens que o app abre, do seletor de arquivo à conferência: as que o Pillow lê, menos as que ele só identifica ou que
# dependem de outro programa.
_NAO_SAO_IMAGENS = {"BUFR", "EPS", "GRIB", "HDF5", "IPTC", "MPEG", "PALM", "PDF"}
SUFIXOS_DE_IMAGEM = tuple(sorted(s for s, formato in Image.registered_extensions().items() if formato not in _NAO_SAO_IMAGENS))

CONTROLLER_LABELS = {None: _("Não informada"), "full": _("Total"), "partial": _("Parcial")}


@dataclass
class Escolha:
    """Uma decisão de logo ou papel de parede tomada na tela, gravada só no Aplicar.

    ``modo``: ``"auto"`` (voltar ao automático), ``"manual"`` (o ``arquivo``), ``"title"`` (logo: mostrar o título) ou
    ``"none"`` (parede: não trocar). ``temporario``: cópia recebida de um seletor, apagada depois de gravada.
    """

    modo: Literal["auto", "manual", "title", "none"]
    arquivo: Optional[Path] = None
    posicoes: session_wallpaper.Posicoes = field(default_factory=session_wallpaper.Posicoes)
    temporario: bool = False


@dataclass
class Formulario:
    nome: str = ""
    desenvolvedora: str = ""
    publicadora: str = ""
    lancamento: str = ""
    genero: str = ""
    controle: Optional[str] = None
    status: str = ""
    nota: int = 0
    executavel: str = ""
    admin: bool = False
    rastrear_processo: bool = False
    executavel_do_processo: str = ""
    notificar_atualizacoes: bool = False
    # O "Adicionar" já vem com as conquistas ligadas.
    conquistas: bool = True
    appid: str = ""
    # Idioma (código da Steam) e nome do jogador só deste jogo; "" = o padrão do Kyron.
    idioma_proprio: str = ""
    nome_proprio: str = ""
    # None = não mexeu; "" = "Nenhum" (desliga o backup dos saves).
    ludusavi_escolhido: Optional[str] = None
    # O que a última busca trouxe; chave ausente (ou None) deixa o valor gravado.
    buscado: dict = field(default_factory=dict)
    # A capa que a tela mostra: a do jogo ao abrir; com ``capa_mudou``, a provisória ou None (excluída).
    capa: Optional[Path] = None
    capa_mudou: bool = False
    logo: Optional[Escolha] = None
    papel_de_parede: Optional[Escolha] = None
    # A cor da fita (`session_fita.Cor`): a que a linha mostrou ao abrir e a que está na tela; ``None`` em ``fita_mostrada``: sem fita.
    fita_mostrada: Optional[session_fita.Cor] = None
    fita_na_tela: Optional[session_fita.Cor] = None
    # "Voltar ao automático" pedido: só o Aplicar apaga a escolha gravada.
    fita_redefinir: bool = False
    # O formulário como a tela o mostrou ao abrir: o que chega ao jogo com ela aberta (uma busca, a varredura) só perde para o que a
    # pessoa mudou.
    ao_abrir: Optional["Formulario"] = None

    def mudou(self, *campos: str) -> bool:
        return self.ao_abrir is None or any(getattr(self, campo) != getattr(self.ao_abrir, campo) for campo in campos)

    @classmethod
    def do_jogo(cls, jogo: Optional[Jogo]) -> "Formulario":
        if jogo is None:
            return cls()
        form = cls(
            nome=jogo.name,
            desenvolvedora=jogo.developer or "",
            publicadora=jogo.publisher or "",
            lancamento=exibir_data_de_lancamento(jogo.release_date) or "",
            genero=jogo.genre or "",
            # Um valor que ninguém reconhece (arquivo editado à mão) abre como "não informado" / "Sem status".
            controle=jogo.controller_support if jogo.controller_support in CONTROLLER_VALUES else None,
            status=jogo.status if jogo.status in STATUS_VALUES else "",
            nota=jogo.stars,
            executavel=jogo.executable,
            admin=jogo.run_as_admin,
            rastrear_processo=jogo.track_process,
            executavel_do_processo=jogo.process_executable or exe_name_from_command(jogo.executable),
            notificar_atualizacoes=jogo.track_updates,
            conquistas=jogo.conquistas,
            appid=str(jogo.steam_appid or ""),
            idioma_proprio=jogo.idioma_proprio,
            nome_proprio=jogo.nome_proprio,
            capa=jogo.get_cover_path(),
        )
        form.ao_abrir = dataclasses.replace(form)
        return form


@dataclass
class Resultado:
    jogo: Optional[Jogo]
    fechar_sem_gravar: bool = False
    sair_dos_detalhes: bool = False


def exe_name_from_command(command: str) -> str:
    """O nome do .exe do jogo num comando, ou "" quando não há (Steam/Epic/UWP); prefere um .exe entre aspas, depois um solto."""
    if not command:
        return ""

    candidates = re.findall(r'"([^"]*\.exe)"', command, re.IGNORECASE)
    if not candidates:
        ignored = {"explorer.exe", "cmd.exe", "start.exe"}
        candidates = [
            token
            for token in re.findall(r"\S+\.exe", command, re.IGNORECASE)
            if Path(token.strip('"')).name.casefold() not in ignored
        ]
    nomes = [Path(candidate.strip('"')).name for candidate in candidates]
    # O programa da loja segue aberto depois do jogo: não serve para contar o tempo.
    nomes = [nome for nome in nomes if nome.casefold() not in CLIENTES_DE_LOJA]
    return nomes[-1] if nomes else ""


def empacotado(executavel: str) -> bool:
    return bool(aumid_from_command(executavel))


def acompanha_sem_nome(executavel: str) -> bool:
    """O jogo já é acompanhado sem o nome do executável (pela identidade do pacote ou pela pasta de instalação)? Lê o disco."""
    return empacotado(executavel) or bool(pasta_do_jogo(executavel))


def appid_aceito(texto: str) -> bool:
    return texto == "" or (texto.isascii() and texto.isdigit())


def _rastrear(form: Formulario) -> bool:
    # Desligado com as linhas escondidas: um valor antigo não pode barrar a validação por um switch que não se vê.
    return form.rastrear_processo and not acompanha_sem_nome(form.executavel)


def titulo_do_erro(adicionando: bool) -> str:
    return _("Não foi possível adicionar o jogo") if adicionando else _("Não foi possível aplicar as alterações")


def validar(form: Formulario, jogo: Optional[Jogo]) -> Optional[str]:
    """A primeira mensagem de erro, na ordem do Aplicar; None se o formulário vale."""
    if not form.nome.strip():
        return _("O título do jogo não pode ficar vazio.")
    if not form.executavel.strip() and (jogo is None or not (jogo.removed or jogo.do_playstation)):
        return _("O executável não pode ficar vazio.")
    lancamento = form.lancamento.strip()
    if lancamento and not format_release_date(lancamento):
        return _("A data de lançamento informada é inválida. Utilize o formato 2/set./2026.")
    if not appid_aceito(form.appid.strip()):
        return _("O AppID da Steam deve conter apenas números.")
    if _rastrear(form) and not form.executavel_do_processo.strip():
        return _("Informe o nome do executável para rastrear o tempo de jogo.")
    return None


def _descartar(caminho: Path) -> None:
    try:
        caminho.unlink(missing_ok=True)
    except OSError as error:
        logging.info("Could not remove the staged file %s: %s", caminho, error)


def descartar_provisoria(caminho: Path) -> None:
    # Abandona antes: uma provisória presa (antivírus) não pode deixar a geração das cópias dela na fila.
    copias_animadas.abandonar(caminho)
    _descartar(caminho)


def conferir_logo(arquivo: Path) -> bool:
    """O logo escolhido de um arquivo pode ser mostrado? Lê o arquivo inteiro: fora da thread principal."""
    if arquivo.suffix.lower() not in game_logo.IMAGE_SUFFIXES:
        return False
    try:
        if arquivo.stat().st_size > MAX_IMAGE_BYTES:
            return False
        return max(conferir(arquivo.read_bytes())) <= game_logo.MAX_SOURCE_DIMENSION
    except (OSError, ImagemInvalida) as erro:
        logging.warning("The chosen logo could not be read: %s", erro)
        return False


def preparar_capa(arquivo: Path) -> Optional[Path]:
    """Uma imagem escolhida vira a provisória da capa (temporário em %TEMP%), ou None se ilegível. Fora da thread principal."""
    try:
        with Image.open(arquivo) as imagem:
            if getattr(imagem, "is_animated", False):
                return convert_cover(arquivo)
    except UnidentifiedImageError:
        pass
    except Exception:  # noqa: BLE001  # um arquivo truncado ou grande demais cai no `composite_cover` abaixo
        logging.info("Could not probe the chosen cover", exc_info=True)
    intermediaria = _temporario(".png")
    try:
        composite_cover(arquivo).save(intermediaria, "PNG")
        return convert_cover(intermediaria)
    except Exception:  # noqa: BLE001  # só esta thread devolve o contador de ocupado: não pode morrer
        logging.exception("Could not prepare the chosen cover")
        return None
    finally:
        intermediaria.unlink(missing_ok=True)


def preparar_capa_de_video(arquivo: Path) -> tuple[Optional[Path], str]:
    """O vídeo escolhido vira a provisória (WebP animado) e as cópias dela, ou ``(None, erro)``.

    Fora da thread principal. O ffmpeg só existe no instalador (ou no PATH).
    """
    if capa_video.executavel() is None:
        return None, _("O arquivo não pôde ser lido como vídeo.")
    try:
        # As cópias da grade e dos detalhes saem junto: a prévia toca assim que a capa aparece.
        capa = capa_video.converter(
            arquivo,
            lambda destino: [
                (copias_animadas.caminho_para(destino, tamanho), tamanho) for tamanho in copias_animadas.tamanhos()
            ],
        )
    except capa_video.VideoFalhou as erro:
        return None, str(erro)
    except Exception:  # noqa: BLE001
        logging.exception("Could not convert the chosen video")
        return None, _("O arquivo não pôde ser lido como vídeo.")
    return capa, ""


def estado_do_logo(form: Formulario, jogo: Optional[Jogo]) -> str:
    """``auto``, ``manual`` ou ``title``: a escolha da tela, ou a gravada."""
    if form.logo is not None:
        return form.logo.modo
    return game_logo.logo_choice(jogo) if jogo else "auto"


def estado_do_papel(form: Formulario, jogo: Optional[Jogo]) -> str:
    """``auto``, ``manual`` ou ``none``: a escolha da tela, ou a gravada."""
    if form.papel_de_parede is not None:
        return form.papel_de_parede.modo
    return session_wallpaper.escolha(jogo) if jogo else "auto"


# O seletor arredonda a cor: diferenças menores que isto são a mesma cor, e `aplicar_fita` não pode ler a deriva como escolha.
FOLGA_MATIZ = 2
FOLGA_SATURACAO = 10


def mesmo_tom(uma: session_fita.Cor, outra: session_fita.Cor) -> bool:
    """Matiz e saturação, sem o brilho. A distância de matiz é circular: 359 e 0 são vizinhos."""
    distancia = abs(uma.matiz - outra.matiz) % 360
    return min(distancia, 360 - distancia) <= FOLGA_MATIZ and abs(uma.saturacao - outra.saturacao) <= FOLGA_SATURACAO


def aplicar_fita(form: Formulario, jogo: Jogo) -> None:
    """Grava a cor da fita só quando ela é escolha de verdade: quem abriu a tela só para renomear não pediu cor, e gravar
    a marcaria como "escolhida à mão" para sempre.
    """
    # Sem fita configurada a linha nem é preenchida: apagar a cor que o jogo já tem seria perdê-la; a redefinição pedida passa.
    mostrada, na_tela = form.fita_mostrada, form.fita_na_tela
    if mostrada is None or na_tela is None:
        if form.fita_redefinir:
            session_fita.redefinir(jogo.game_id)
        return
    # Contra o que a linha mostrou, não contra o automático de agora (um jogo novo ganha a capa neste Aplicar); cor e brilho separados.
    escolha_nova = not mesmo_tom(na_tela, mostrada)
    brilho_novo = na_tela.brilho != mostrada.brilho
    if escolha_nova:
        # Uma cor escolhida depois do "voltar ao automático" cancela a redefinição: vale a que está na tela.
        session_fita.salvar_cor(jogo.game_id, jogo.name, na_tela)
    elif form.fita_redefinir:
        session_fita.redefinir(jogo.game_id)
        if brilho_novo:
            session_fita.salvar_brilho(jogo.game_id, jogo.name, na_tela.brilho)
    elif session_fita.escolhida(jogo.game_id):
        # Nada mudou, mas a escolha é regravada: ela guarda o nome do jogo, e o que vale é o deste Aplicar.
        session_fita.salvar_cor(jogo.game_id, jogo.name, na_tela)
    elif brilho_novo:
        session_fita.salvar_brilho(jogo.game_id, jogo.name, na_tela.brilho)


def _aplicar_logo(game_id: str, nome: str, escolha: Escolha) -> None:
    """Grava a decisão do logo, presa ao nome final (o desta mesma gravação)."""
    if escolha.modo == "manual" and escolha.arquivo:
        if game_logo.save_manual_logo(game_id, nome, escolha.arquivo) is None:
            raise OSError("o logo escolhido não foi guardado")
    elif escolha.modo == "title":
        game_logo.use_title_instead(game_id, nome)
    else:
        game_logo.reset_logo(game_id)


def _aplicar_papel_de_parede(game_id: str, nome: str, escolha: Escolha) -> None:
    """Como a do logo: a escolha automática é reaberta quando o jogo é renomeado."""
    if escolha.modo == "manual" and escolha.arquivo:
        if session_wallpaper.salvar_escolha(game_id, nome, escolha.arquivo, escolha.posicoes) is None:
            raise OSError("o papel de parede escolhido não foi guardado")
    elif escolha.modo == "none":
        session_wallpaper.nao_trocar(game_id, nome)
    else:
        session_wallpaper.redefinir(game_id)


def _avisar_que_nao_salvou(mensagem: str, nome: str) -> None:
    if shared.aplicativo is not None:
        shared.aplicativo.avisos.adicionar(mensagem.format(nome))


def _aplicar_escolha(
    gravar: Callable[[str, str, Escolha], None], game_id: str, nome: str, escolha: Optional[Escolha], mensagem: str
) -> None:
    """A imagem que não pôde ser trocada (arquivo preso, disco cheio) não interrompe o resto do Aplicar: a pessoa é avisada."""
    if escolha is None:
        return
    try:
        gravar(game_id, nome, escolha)
    except OSError:
        logging.warning("Could not apply the image choice for %s", game_id, exc_info=True)
        na_thread_principal(_avisar_que_nao_salvou, mensagem, nome)
    if escolha.temporario and escolha.arquivo:
        _descartar(escolha.arquivo)


# A última capa pedida de cada jogo que ainda não chegou ao disco, e se a que está lá foi escolhida à mão. Só na thread principal.
_capas_a_gravar: dict[str, tuple[Formulario, bool]] = {}
# O que as imagens gravadas deixam para a thread principal, na ordem. No fechamento o laço já não entrega nada: `encerrar` termina.
_voltas: "SimpleQueue[Callable[[], None]]" = SimpleQueue()


def _na_volta(funcao: Callable[..., None], *args: Any) -> None:
    _voltas.put(partial(funcao, *args))
    na_thread_principal(_proxima_volta)


def _proxima_volta() -> None:
    try:
        volta = _voltas.get_nowait()
    except Empty:
        return  # `encerrar` já a fez
    volta()


def encerrar() -> None:
    """O app está fechando: espera as imagens e termina cada Aplicar (a marca da capa que falhou, a ligação com o zerado)."""
    esperar_gravacoes()
    while not _voltas.empty():
        _proxima_volta()


def _gravar_imagens(form: Formulario, game_id: str, nome: str, ao_terminar: Callable[[], None]) -> None:
    """A capa, o logo e o papel de parede do Aplicar: podem ter centenas de MB, e rodam na fila das gravações, que o fechamento
    do app espera. Pelo id, e não pelo `Jogo`: um objeto do Qt não pode ter o último dono numa thread de trabalho.
    """
    try:
        # Excluído enquanto esperava a vez: a imagem gravada depois ficaria sem dono.
        existe = game_id in shared.store.games_by_id
        if form.capa_mudou:
            gravou = False
            try:
                if existe:
                    save_cover(game_id, form.capa)
                    gravou = True
            except Exception as error:  # noqa: BLE001
                # Uma capa animada antiga presa pelo Windows recusa o `replace` (WinError 5): o resto da edição é salvo; a provisória fica.
                logging.warning("Could not save the cover: %s", error)
            # Depois da recarga que o `save_cover` agenda (mesma fila): até lá a capa ainda é lida da provisória.
            _na_volta(_capa_tentada, game_id, form, gravou)
        if not existe:
            for escolha in (form.logo, form.papel_de_parede):
                if escolha is not None and escolha.temporario and escolha.arquivo:
                    _descartar(escolha.arquivo)
            return
        _aplicar_escolha(_aplicar_logo, game_id, nome, form.logo, _("Não foi possível salvar o logo de {}."))
        _aplicar_escolha(
            _aplicar_papel_de_parede, game_id, nome, form.papel_de_parede, _("Não foi possível salvar o papel de parede de {}.")
        )
    except Exception:  # noqa: BLE001  # a fila guardaria a falha calada
        logging.exception("Could not save the images of %s", game_id)
    finally:
        _na_volta(ao_terminar)


def _capa_tentada(game_id: str, form: Formulario, gravou: bool) -> None:
    ultima, manual_no_disco = _capas_a_gravar.pop(game_id)
    if gravou:
        manual_no_disco = form.capa is not None
    jogo = shared.store.get(game_id)
    if ultima is not form:
        # A pessoa já aplicou outra, que está na fila: a marca e a capa da sessão são dela.
        _capas_a_gravar[game_id] = (ultima, manual_no_disco)
        if jogo is not None:
            jogo.capa_da_sessao = ultima.capa  # o `save_cover` desta a limpou
            jogo.update()
    elif not gravou and jogo is not None and not jogo.excluido:
        jogo.capa_da_sessao = form.capa
        jogo.capa_manual = manual_no_disco
        jogo.save()
        _avisar_que_nao_salvou(_("Não foi possível salvar a capa de {}."), jogo.name)
        return
    elif jogo is not None:
        jogo.capa_da_sessao = None
    if form.capa is not None:
        descartar_provisoria(form.capa)


def _appid_era_a_fonte(jogo: Jogo) -> bool:
    """As conquistas guardadas vieram do appID (Steam, ou fonte nenhuma)? Nas lojas com conta e na Ubisoft vêm da conta ou do launcher."""
    fonte = fontes.gravada(jogo)
    return fonte is None or fonte.tipo == fontes.STEAM


def _capa_do_sgdb_chegou(jogo: Jogo, manager: Any) -> None:
    jogo.set_loading(-1)
    jogo.update()
    for error in manager.collect_errors():
        # Só o erro amigável (a chave do SteamGridDB recusada) é dito à pessoa.
        if isinstance(error, FriendlyError) and shared.aplicativo is not None:
            shared.aplicativo.pedir_dialogo(error.title, error.subtitle, [], lambda: None, preferencias="metadados")


def saiu_da_store(jogo: Optional[Jogo]) -> bool:
    """Um zerado que a store soltou com a tela aberta: aplicar não pode gravá-lo de novo. Vale antes da validação."""
    return jogo is not None and jogo.removed and shared.store.get(jogo.game_id) is not jogo


def _aplicar_inis_em_thread(jogo: Jogo) -> None:
    """O idioma e o nome do jogo valem já: a gravação nos .ini toca o disco, então sai da thread principal.

    Com os .ini por procurar (jogo novo, executável trocado), procura antes e adota o AppID deles.
    """
    procurar = jogo.inis is None

    def tarefa() -> None:
        try:
            if procurar:
                varredura_dos_inis.procurar_jogo(jogo)
            else:
                aplicacao.aplicar_no_jogo(jogo)
        except Exception:  # noqa: BLE001
            logging.exception("Falha ao aplicar o idioma e o nome em %s", jogo.name)

    threading.Thread(target=tarefa, name="aplicar-inis-da-edicao", daemon=True).start()


def aplicar(form: Formulario, jogo: Optional[Jogo], appid_inicial: str) -> Resultado:
    """Grava o formulário no jogo (ou cria o jogo, com ``jogo=None``); ``appid_inicial`` é o AppID que o campo mostrava ao abrir.

    Formulário inválido levanta `ValueError` sem gravar nada.
    """
    if saiu_da_store(jogo):
        return Resultado(jogo, fechar_sem_gravar=True)
    if (erro := validar(form, jogo)) is not None:
        raise ValueError(erro)

    era_zerado = bool(jogo and jogo.zerado)
    appid_digitado = form.appid.strip()
    buscado = form.buscado

    # Só depois de todas as validações: uma falha com o jogo novo já criado o deixaria pela metade.
    if jogo is None:
        jogo = Jogo(
            {
                "game_id": shared.store.proximo_id_importado(),
                "source": "imported",
                "added": int(time()),
                "executable": "",
            }
        )

    if form.mudou("nome"):
        jogo.name = form.nome.strip()
    if form.mudou("desenvolvedora"):
        jogo.developer = form.desenvolvedora or None
    if form.mudou("publicadora"):
        jogo.publisher = form.publicadora or None
    if form.mudou("lancamento"):
        jogo.release_date = format_release_date(form.lancamento.strip())
    if form.mudou("genero"):
        jogo.genre = form.genero.strip() or None
    if form.mudou("controle"):
        jogo.controller_support = form.controle
    if form.mudou("status"):
        jogo.definir_status(form.status)
    if form.mudou("nota"):
        jogo.rating = form.nota
    for chave in ("metacritic", "gamepad_recommended", "description", "steam_review", "steam_idioma"):
        if buscado.get(chave) is not None:
            setattr(jogo, chave, buscado[chave])

    appid_anterior = jogo.steam_appid
    appid_buscado = buscado.get("steam_appid")
    # O campo manda: depois da busca o que está nele (inclusive de volta ao antigo, ou vazio) é a palavra final.
    appid_final = appid_digitado if appid_digitado != appid_inicial or appid_buscado is not None else None
    if appid_final is not None:
        jogo.steam_appid = appid_final or None
        if appid_digitado != appid_inicial:
            jogo.appid_manual = bool(appid_final)  # escrito à mão: os .ini não o trocam mais
        if appid_buscado == appid_final:
            # A busca é a mesma da importação: o jogo fica em dia e o "só o que falta" não volta a ele.
            jogo.steam_checked = STEAM_METADATA_VERSION
        if str(jogo.steam_appid or "") != str(appid_anterior or ""):
            # O nome no Ludusavi veio do appID antigo: o próximo backup o procura de novo, e o aviso de local desconhecido pode reaparecer.
            jogo.ludusavi_nome = ""
            jogo.saves_local_desconhecido_avisado = False
            jogo.idiomas_steam = None  # os do AppID anterior não valem
        if appid_buscado == appid_final and buscado.get("idiomas_steam") is not None:
            jogo.idiomas_steam = buscado["idiomas_steam"]
    # Depois do appID: o jogo escolhido à mão ganha do zeramento causado por ele.
    if form.ludusavi_escolhido is not None:
        jogo.ludusavi_nome = form.ludusavi_escolhido
        jogo.backup_dos_saves_desligado = not form.ludusavi_escolhido
    if hltb := buscado.get("hltb"):
        # Só as chaves que a busca devolveu: um jogo só com a história principal mantém as outras duas estimativas.
        jogo.update_values(dict(hltb))
    # No removido e no do PlayStation o campo fica escondido: o que chegar nele não foi escolha de ninguém.
    executavel_mudou = (
        form.mudou("executavel")
        and form.executavel.strip() != (jogo.executable or "")
        and not (jogo.removed or jogo.do_playstation)
    )
    if executavel_mudou:
        jogo.executable = form.executavel.strip()
        jogo.inis = None  # os da pasta antiga não valem: procurados de novo no fim
    if form.mudou("admin"):
        jogo.run_as_admin = form.admin
    if form.mudou("rastrear_processo", "executavel_do_processo", "executavel"):
        jogo.track_process = _rastrear(form)
        jogo.process_executable = form.executavel_do_processo.strip()

    # Desligar o aviso apaga o pendente (religado, começa limpo); acabar de ligar decide se o feed é lido agora.
    notificar = form.notificar_atualizacoes if form.mudou("notificar_atualizacoes") else jogo.track_updates
    acabou_de_ligar = notificar and not jogo.track_updates
    if not notificar:
        jogo.update_available_ts = 0
        jogo.update_url = ""
    jogo.track_updates = notificar
    conquistas_antes = jogo.conquistas
    if form.mudou("conquistas"):
        jogo.conquistas = form.conquistas
    proprios_antes = (jogo.idioma_proprio, jogo.nome_proprio)
    if form.mudou("idioma_proprio") and (form.idioma_proprio == "" or form.idioma_proprio in idiomas.IDIOMAS):
        jogo.idioma_proprio = form.idioma_proprio
    # Nome fora da regra não é gravado; o resto da edição segue.
    if form.mudou("nome_proprio") and ini.nome_aceito(form.nome_proprio):
        jogo.nome_proprio = form.nome_proprio.strip()

    capa_manual_antes = jogo.capa_manual
    if form.capa_mudou:
        # Antes de a capa ir para o disco: uma busca automática que termine no meio já encontra a marca.
        jogo.capa_manual = form.capa is not None
        # A tela mostra a nova desde já, sem esperar o disco.
        jogo.capa_da_sessao = form.capa

    # Antes das imagens: nada do que aconteça a elas desfaz o que foi digitado.
    shared.store.add_game(jogo, {}, run_pipeline=False)
    # À mão, durante uma importação: o "Desfazer" dela não pode levá-lo embora.
    shared.store.new_game_ids.discard(jogo.game_id)
    jogo.save()

    aplicar_fita(form, jogo)

    appid_mudou = str(jogo.steam_appid or "") != str(appid_anterior or "")
    if appid_anterior and appid_mudou and _appid_era_a_fonte(jogo):
        # O appID antigo estava errado: as conquistas guardadas eram de outro jogo.
        historico.apagar(jogo.game_id)

    if acabou_de_ligar and shared.aplicativo is not None:
        if (verificador := getattr(shared.aplicativo, "verificador_de_atualizacoes", None)) is not None:
            verificador.check_async()

    concluir = partial(
        _concluir,
        jogo.game_id,
        appid_mudou=appid_mudou,
        reler_conquistas=appid_mudou or executavel_mudou or not conquistas_antes,
        reler_inis=proprios_antes != (jogo.idioma_proprio, jogo.nome_proprio),
        capa_removida=form.capa_mudou and form.capa is None,
    )

    if form.capa_mudou or form.logo is not None or form.papel_de_parede is not None:
        if form.capa_mudou:
            # As cópias animadas que a tela segura abertas (grade e página de detalhes) travariam o `replace`.
            copias_animadas.soltar(jogo.game_id)
            _pendente, manual_no_disco = _capas_a_gravar.get(jogo.game_id, (None, capa_manual_antes))
            _capas_a_gravar[jogo.game_id] = (form, manual_no_disco)
        jogo.update()
        rodar_na_gravacao(_gravar_imagens, form, jogo.game_id, jogo.name, concluir)
    else:
        concluir()

    return Resultado(jogo, sair_dos_detalhes=era_zerado and jogo.removed and not jogo.zerado)


def _concluir(game_id: str, appid_mudou: bool, reler_conquistas: bool, reler_inis: bool, capa_removida: bool) -> None:
    """O fim do Aplicar, que depende de as imagens já estarem no lugar. Na thread principal."""
    if (jogo := shared.store.get(game_id)) is None or jogo.excluido:
        return  # excluído enquanto elas eram gravadas
    jogo.update()

    if jogo.steam_appid and appid_mudou:
        ligar_zerado(jogo)

    # O cartão de conquistas da página não segue o `update`: o interruptor e o histórico apagado pedem a refeita.
    if shared.conquistas is not None:
        shared.conquistas.mudou(jogo.game_id)

    if jogo.conquistas and reler_conquistas:
        if (varredura := getattr(shared.aplicativo, "varredura_conquistas", None)) is not None:
            varredura.varrer_jogo(jogo)

    if jogo.inis is None or reler_inis:
        _aplicar_inis_em_thread(jogo)

    if (capa_removida or jogo.get_cover_path() is None) and (sgdb := shared.store.managers.get(SgdbManager)) is not None:
        jogo.set_loading(1)
        sgdb.reset_cancellable()
        sgdb.process_game(jogo, {}, lambda manager: _capa_do_sgdb_chegou(jogo, manager))
