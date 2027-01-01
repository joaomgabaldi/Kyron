"""A passada de abertura: lê as conquistas de cada jogo e guarda no histórico.

Adaptada do `preSearchAchievements` do Hydra Launcher (hydralauncher/hydra, MIT, `src/main/services/achievements/`): uma vez por execução, em segundo plano, em "Tarefas em andamento". Entram os jogos da biblioteca e os de Jogos Zerados (as pastas do AppData sobrevivem à desinstalação).

Duas passadas. A primeira decide a fonte de cada jogo (`fontes.do_jogo`) e lê o disco (emuladores, `.spool` e catálogo da Ubisoft); a gravação volta à thread principal, que confere se o jogo ainda está na store (senão um jogo excluído no meio ganharia de volta o arquivo recém-apagado). A segunda vai à rede: renova o catálogo da Steam e lê as contas das lojas (Xbox, Epic, EA); com o catálogo da loja em dia (7 dias), pede só as desbloqueadas. Sem conexão, os jogos seguintes ficam só com cache e arquivo. Uma loja que responde mal não para as outras: ela só é deixada de lado depois de três falhas seguidas, e quem falhou vai para o fim da fila na abertura seguinte. Jogo sem fonte não vai à rede.

O jogo desinstalado e o da loja com a conta desconectada continuam com a fonte gravada: o disco não diz mais de onde vinham as conquistas, e sem ela o cartão sumiria.

A fonte de uma loja com conta só é gravada na segunda passada. A primeira leitura de uma fonte (conta recém-conectada, por exemplo) não conta no aviso, senão as conquistas antigas da conta apareceriam como novas.

Ao fim da primeira passada sai um aviso só com o que entrou desde a abertura anterior (jogado fora do app); as novas das contas, que só chegam pela rede, saem num aviso próprio no fim da segunda. A primeira varredura de um jogo não conta. Na Steam e na Ubisoft (hora confiável), conquista com data anterior à varredura anterior também não: foi ganha em outro aparelho e só chegou porque o arquivo nasceu quando o jogo rodou aqui (mesmo critério e margem do vigia).
"""

import json
import logging
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from kyron import shared
from kyron.conquistas import arquivos, catalogo, contas, fontes, formatos, historico, sessao
from kyron.conquistas.cliente_da_loja import FalhaDeRede, LojaIndisponivel
from kyron.conquistas.fontes import Fonte
from kyron.conquistas.ubisoft import locais as ubisoft_locais, pacote as ubisoft_pacote, spool as ubisoft_spool
from kyron.conquistas.vigia import MARGEM_DA_STEAM
from kyron.modelos import tarefas
from kyron.utils.gravar_atomico import gravar_atomico
from kyron.utils.ler_json import ler_json
from kyron.utils.thread_principal import na_thread_principal
from kyron.utils.passada_agendada import PassadaAgendada

_ULTIMA_VARREDURA = "conquistas-ultima-varredura"

# No cache das conquistas, de uma abertura para a outra: os jogos cuja leitura na loja falhou (da falha mais antiga à mais nova) e, dos que não puderam ser lidos no disco, desde quando contam as conquistas novas.
_FALHARAM = "varredura-falhas.json"
_ATRASADOS = "varredura-atrasados.json"
# Daí em diante o problema é da loja, não do título.
_FALHAS_SEGUIDAS = 3

_ATRASO_INICIAL = 10
_ESPERA_IMPORTACAO = 30


def participa(game: Any) -> bool:
    # Os troféus são da sincronização da PSN; aqui o jogo ficaria sem fonte, e a gravada seria esquecida.
    if getattr(game, "do_playstation", False):
        return False
    if not getattr(game, "conquistas", True):
        return False
    if game.blacklisted:
        return False
    return not game.removed or game.zerado


def _filtrar(games: list[Any], filtro: Callable[[Any], bool]) -> list[Any]:
    passaram = []
    for game in games:
        try:
            if filtro(game):
                passaram.append(game)
        except Exception:  # pylint: disable=broad-exception-caught
            logging.warning("Falha ao filtrar %s para a varredura de conquistas", game.name, exc_info=True)
    return passaram


@dataclass
class Leitura:
    """O que os arquivos de um jogo trazem (primeira passada)."""

    game: Any
    # O appID que a leitura usou (vazio fora da Steam): o jogo pode ter o appID corrigido durante a leitura, e a leitura velha não vale para o novo.
    appid: str
    desbloqueios: list[formatos.Desbloqueio] = field(default_factory=list)
    # Falso na varredura de um jogo só: não entra no aviso final.
    avisar: bool = True
    fonte: Optional[Fonte] = None
    # O executável que gerou a fonte: se for editado até a entrega, a leitura é descartada.
    executavel: str = ""
    # Ubisoft: a conta do `.spool` lido (None = nenhum `.spool` agora).
    conta: Optional[str] = None
    catalogo_mudou: bool = False
    # Falso quando o arquivo existia mas não pôde ser lido agora: nada é gravado.
    valida: bool = True
    # Falso quando um dos arquivos do jogo não pôde ser lido agora: os outros valem.
    completa: bool = True


@dataclass
class LeituraDaConta:
    """O que a conta de uma loja trouxe para um jogo (segunda passada)."""

    game: Any
    fonte: Fonte
    desbloqueios: list[formatos.Desbloqueio] = field(default_factory=list)
    # Falso na varredura de um jogo só: não entra no aviso das contas.
    avisar: bool = True
    # O executável que gerou a fonte: se editado até a entrega, a leitura é descartada.
    executavel: str = ""
    # De quem são: se a pessoa trocar de conta até a entrega, a leitura é descartada (o histórico só soma).
    conta: Optional[str] = None


@dataclass
class Catalogacao:
    """O que a renovação do catálogo de um jogo trouxe (segunda passada)."""

    game: Any
    appid: str
    chave_recusada: bool = False
    # Veio um catálogo (novo ou do cache): o cartão do jogo aberto pode ter de aparecer mesmo sem conquista nova.
    mudou: bool = False
    falha: Optional[FalhaDeRede] = None
    # Falso na varredura de um jogo só: não avisa da chave.
    avisar: bool = True


def _ler_da_ubisoft(game: Any, fonte: Fonte, executavel: str) -> Leitura:
    """Trabalho de thread: o catálogo do ZIP (refeito se mudou) e o `.spool`. Só disco."""
    _catalogo, refeito = ubisoft_pacote.obter(fonte.id)
    achado = ubisoft_locais.spool(fonte.id)
    if achado is None:
        return Leitura(game, "", [], fonte=fonte, executavel=executavel, catalogo_mudou=refeito)
    caminho, conta = achado
    lidos = ubisoft_spool.ler_ou_none(caminho)
    if lidos is None:
        # O launcher gravando no mesmo instante, por exemplo: a próxima varredura lê.
        return Leitura(game, "", [], fonte=fonte, executavel=executavel, catalogo_mudou=refeito, valida=False)
    return Leitura(
        game, "", lidos, fonte=fonte, executavel=executavel, conta=conta, catalogo_mudou=refeito
    )


def ler_jogo(game: Any) -> Leitura:
    """Trabalho de thread: decide a fonte e lê o que está no disco (Steam/emulador, Ubisoft). Só disco."""
    executavel = getattr(game, "executable", "") or ""
    fonte = fontes.do_jogo(game)
    if fonte is None:
        gravada = fontes.gravada(game)
        if gravada is not None and (not fontes.ativa(gravada) or fontes.desinstalado(game)):
            fonte = gravada
    if fonte is not None and fonte.tipo == fontes.UBISOFT:
        return _ler_da_ubisoft(game, fonte, executavel)
    if fonte is None or fonte.tipo != fontes.STEAM:
        return Leitura(game, "", [], fonte=fonte, executavel=executavel)
    leitura = Leitura(game, fonte.id, fonte=fonte, executavel=executavel)
    for achado in arquivos.arquivos_do_jogo(fonte.id, game.executable):
        lidos = formatos.ler_ou_none(achado.caminho, achado.formato)
        if lidos is None:
            leitura.completa = False
        else:
            leitura.desbloqueios.extend(lidos)
    return leitura


def ler_da_conta(
    game: Any, fonte: Fonte, executavel: Optional[str] = None, catalogo_guardado: bool = False
) -> tuple[Optional[LeituraDaConta], Optional[FalhaDeRede]]:
    """Trabalho de thread, com rede: o id da fonte (se faltar) e a leitura da conta; ``executavel`` é o da primeira passada. Devolve ``(leitura, falha)``.

    ``catalogo_guardado``: na passada da abertura, o catálogo em dia não é baixado de novo."""
    if executavel is None:
        executavel = getattr(game, "executable", "") or ""
    loja = contas.da_fonte(fonte)
    conta = loja.id_da_conta() if loja is not None else None
    if loja is None or conta is None:
        return None, None
    try:
        id_ = fonte.id or loja.resolver(game, fonte)
        if not id_:
            return None, None
        if catalogo_guardado:
            desbloqueios = _desbloqueadas(loja, game, id_)
        else:
            leitura = loja.ler(id_)
            desbloqueios = None if leitura is None else leitura.desbloqueios
    except FalhaDeRede as falha:
        return None, falha
    # Trocada no meio da leitura, não se sabe de qual das contas é a resposta.
    if desbloqueios is None or loja.id_da_conta() != conta:
        return None, None
    return LeituraDaConta(game, Fonte(fonte.tipo, id_), desbloqueios, executavel=executavel, conta=conta), None


def _desbloqueadas(loja: Any, game: Any, id_: str) -> Optional[list[formatos.Desbloqueio]]:
    """As da conta, pedindo o catálogo só se o guardado venceu ou não tem o texto de uma delas."""
    cat = catalogo.em_dia(loja.chave_do_catalogo(id_))
    if cat is not None:
        lidas = loja.desbloqueadas(id_) if cat.conquistas else []
        if lidas is None:
            return None
        conhecidas, guardadas = cat.por_nome(), historico.ler(game.game_id) or {}
        novas = [nome for lida in lidas if (nome := lida.nome.strip().upper()) not in guardadas]
        # O texto de uma oculta pode só vir depois do desbloqueio.
        if all(nome in conhecidas and not conhecidas[nome].oculta for nome in novas):
            return lidas
    leitura = loja.ler(id_)
    return None if leitura is None else leitura.desbloqueios


def renovar_catalogo(game: Any, rede: bool = True, usar_chave: bool = True) -> Catalogacao:
    """Trabalho de thread: renova o catálogo, que pode ir à rede. Não grava."""
    appid = str(game.steam_appid)
    renovacao = catalogo.obter(appid, game.executable, rede=rede, usar_chave=usar_chave)
    return Catalogacao(
        game,
        appid,
        renovacao.chave_recusada,
        mudou=renovacao.catalogo is not None,
        falha=renovacao.falha,
    )


def mensagem(novas_por_jogo: list[tuple[str, int]]) -> Optional[str]:
    com_novas = [(nome, novas) for nome, novas in novas_por_jogo if novas > 0]
    if not com_novas:
        return None
    total = sum(novas for _nome, novas in com_novas)
    if len(com_novas) == 1:
        return ngettext("{} nova conquista em {}", "{} novas conquistas em {}", total).format(
            total, com_novas[0][0]
        )
    return _("{} novas conquistas em {} jogos").format(total, len(com_novas))


def _aviso(texto: str) -> None:
    if shared.aplicativo is not None:
        shared.aplicativo.avisos.adicionar(texto)


class _Rede:
    """O que a segunda passada já sabe da conexão e de cada loja."""

    def __init__(self) -> None:
        self._conexao = True
        self._seguidas: dict[str, int] = {}

    def vale(self, tipo: str) -> bool:
        return self._conexao and self._seguidas.get(tipo, 0) < _FALHAS_SEGUIDAS

    def anotar(self, tipo: str, falha: Optional[FalhaDeRede]) -> bool:
        """Registra o resultado de um jogo; devolve se a falha pode ser só dele."""
        if falha is None:
            self._seguidas[tipo] = 0
        elif type(falha) is FalhaDeRede:
            self._conexao = False
            logging.info("Sem conexão para as conquistas; o resto da passada fica só com o disco")
        elif isinstance(falha, LojaIndisponivel):
            self._seguidas[tipo] = _FALHAS_SEGUIDAS
        else:
            self._seguidas[tipo] = self._seguidas.get(tipo, 0) + 1
            return True
        return False


def _ler_anotacao(nome: str, vazia: Any) -> Any:
    """O que a abertura anterior anotou; ausente, ilegível ou de outro tipo é ``vazia``."""
    try:
        dados = ler_json(shared.conquistas_cache_dir / nome)
    except FileNotFoundError:
        return vazia
    except (OSError, ValueError, RecursionError) as erro:
        logging.info("%s ilegível (%s)", nome, type(erro).__name__)
        return vazia
    return dados if isinstance(dados, type(vazia)) else vazia


def _gravar_anotacao(nome: str, dados: Any, antes: Any) -> None:
    if dados == antes:
        return
    try:
        gravar_atomico(shared.conquistas_cache_dir / nome, json.dumps(dados))
    except (OSError, ValueError) as erro:
        logging.warning("%s não gravado: %s", nome, type(erro).__name__)


class VarreduraConquistas(PassadaAgendada):

    atraso_inicial = _ATRASO_INICIAL
    espera_da_importacao = _ESPERA_IMPORTACAO

    def __init__(self) -> None:
        super().__init__()
        # Um aviso de chave recusada por execução, não um por jogo.
        self._avisou_chave = False
        self._novas: list[tuple[str, int]] = []
        self._novas_da_conta: list[tuple[str, int]] = []
        # Quando começou a varredura anterior que foi até o fim (0 = nenhuma), lido no começo de cada passada com aviso.
        self._desde = 0
        # Jogo → a varredura anterior que vale para ele: o da abertura passada e o desta.
        self._atrasados: dict[str, Any] = {}
        self._atrasados_agora: dict[str, Any] = {}

    def run_async(self) -> None:
        if self._stopped:
            return
        # Retrato tirado na thread principal: a store muda durante importações.
        games = [game for game in shared.store if participa(game)]
        if not games:
            return
        if not self._reservar():
            return
        threading.Thread(
            target=self._worker, args=(games, self._generation), daemon=True
        ).start()

    def varrer_jogo(self, game: Any) -> None:
        """Um jogo só, sem aviso (appID corrigido, interruptor religado, fim de sessão)."""
        self.varrer_jogos([game])

    def varrer_jogos(self, games: Any, filtro: Optional[Callable[[Any], bool]] = None) -> None:
        """Alguns jogos, numa thread só e sem aviso (jogos recém-importados).

        Não grava a data da varredura nem conta como a passada da abertura. ``filtro``: critério extra que pode ler o disco do jogo, por isso aplicado na thread da varredura.
        """
        jogos = [game for game in games if participa(game)]
        if not jogos:
            return
        threading.Thread(
            target=self._worker, args=(jogos, self._generation, False, filtro), daemon=True
        ).start()


    def _worker(
        self,
        games: list[Any],
        geracao: int,
        avisar: bool = True,
        filtro: Optional[Callable[[Any], bool]] = None,
    ) -> None:
        """Duas passadas. A dos arquivos vem primeiro e só toca o disco: grava o histórico e avisa sem esperar a Steam. A da rede (catálogo da Steam, contas Xbox, Epic, EA) vem depois."""
        tarefa = None
        concluiu = False
        try:
            if filtro is not None:
                games = _filtrar(games, filtro)
            if avisar:
                inicio = int(time.time())
                historico.juntar_pendentes()
                # Na fila antes de qualquer `_entregar` desta passada (a fila serve na ordem de entrada).
                na_thread_principal(self._comecar_aviso)
                tarefa = tarefas.comecar(_("Conquistas"), 2 * len(games))
            lidas: dict[str, tuple[Optional[Fonte], str]] = {}
            leu_tudo = self._passada_dos_arquivos(games, geracao, avisar, tarefa, lidas)
            if avisar:
                concluiu = True
                na_thread_principal(self._concluir, inicio if leu_tudo else None)
            self._passada_da_rede(games, geracao, avisar, tarefa, lidas)
        finally:
            if tarefa is not None:
                tarefa.terminar()
            if avisar:
                self._liberar()
                if not concluiu:
                    na_thread_principal(self._concluir)
                # Depois de todo `_entregar_da_conta` desta passada (ordem da fila).
                na_thread_principal(self._concluir_da_conta)

    def _passada_dos_arquivos(
        self,
        games: list[Any],
        geracao: int,
        avisar: bool,
        tarefa: Optional[Any],
        lidas: dict[str, tuple[Optional[Fonte], str]],
    ) -> bool:
        """Lê os arquivos de cada jogo e anota em ``lidas`` a fonte (e o executável); devolve se foi até o fim sem ser parada."""
        for feitos, game in enumerate(games):
            if tarefa is not None:
                tarefa.atualizar(feitos)
            if self._deve_parar(geracao):
                return False
            try:
                leitura = ler_jogo(game)
            except Exception:  # pylint: disable=broad-exception-caught
                logging.warning("Falha ao ler as conquistas de %s", game.name, exc_info=True)
                if avisar:
                    na_thread_principal(self._atrasar, game.game_id)
                continue
            leitura.avisar = avisar
            lidas[game.game_id] = (leitura.fonte, leitura.executavel)
            na_thread_principal(self._entregar, leitura)
        return True

    def _passada_da_rede(
        self,
        games: list[Any],
        geracao: int,
        avisar: bool,
        tarefa: Optional[Any],
        lidas: dict[str, tuple[Optional[Fonte], str]],
    ) -> None:
        rede = _Rede()
        usar_chave = True
        antes = _ler_anotacao(_FALHARAM, []) if avisar else []
        # Quem falhou por último, por último: os que sempre falham não prendem os outros.
        vez = {game_id: n for n, game_id in enumerate(antes) if isinstance(game_id, str)}
        falharam = dict.fromkeys(vez)
        for feitos, game in enumerate(sorted(games, key=lambda game: vez.get(game.game_id, -1)), start=len(games)):
            if tarefa is not None:
                tarefa.atualizar(feitos)
            if self._deve_parar(geracao):
                break
            fonte, executavel = lidas.get(game.game_id, (None, ""))
            if fonte is None:
                continue
            loja = contas.da_fonte(fonte)
            if loja is not None:
                if not rede.vale(fonte.tipo) or not loja.conectada():
                    continue
                falha = self._ler_da_conta(game, fonte, executavel, avisar)
                falharam.pop(game.game_id, None)
                if rede.anotar(fonte.tipo, falha):
                    falharam[game.game_id] = None
                continue
            if fonte.tipo != fontes.STEAM:
                # Ubisoft: tudo vem do disco e já foi lido na primeira passada.
                continue
            com_rede = rede.vale(fonte.tipo)
            try:
                catalogacao = renovar_catalogo(game, com_rede, usar_chave)
            except Exception:  # pylint: disable=broad-exception-caught
                logging.warning("Falha ao renovar o catálogo de %s", game.name, exc_info=True)
                continue
            if com_rede:
                falharam.pop(game.game_id, None)
                if rede.anotar(fonte.tipo, catalogacao.falha):
                    falharam[game.game_id] = None
            if catalogacao.chave_recusada and usar_chave:
                # A mesma chave seria recusada em cada jogo: os seguintes não a mandam à Steam (o aviso segue sendo um só).
                usar_chave = False
                logging.info("Chave da Steam recusada; os demais jogos seguem sem ela")
            catalogacao.avisar = avisar
            na_thread_principal(self._entregar_catalogo, catalogacao)
        if avisar:
            _gravar_anotacao(_FALHARAM, list(falharam), antes)

    def _ler_da_conta(self, game: Any, fonte: Fonte, executavel: str, avisar: bool) -> Optional[FalhaDeRede]:
        """Lê a conta da loja de um jogo e manda entregar. Devolve a falha, se houve."""
        try:
            leitura, falha = ler_da_conta(game, fonte, executavel, catalogo_guardado=avisar)
        except Exception:  # pylint: disable=broad-exception-caught
            logging.warning("Falha ao ler as conquistas da conta de %s", game.name, exc_info=True)
            return None
        if leitura is not None:
            leitura.avisar = avisar
            na_thread_principal(self._entregar_da_conta, leitura)
        return falha

    def _comecar_aviso(self) -> bool:
        # Chamada da fila: nada pode escapar daqui.
        self._atrasados, self._atrasados_agora = _ler_anotacao(_ATRASADOS, {}), {}
        try:
            self._desde = int(shared.state_schema.get_int64(_ULTIMA_VARREDURA))
        except Exception:  # pylint: disable=broad-exception-caught
            logging.warning("Data da varredura anterior de conquistas ilegível", exc_info=True)
            self._desde = 0
        return False

    def _desde_para(self, game_id: str) -> int:
        """A varredura anterior em que este jogo foi mesmo lido."""
        atrasado = self._atrasados.get(game_id)
        return min(atrasado, self._desde) if type(atrasado) is int and atrasado > 0 else self._desde

    def _atrasar(self, game_id: str) -> None:
        """O jogo não foi lido ou guardado nesta passada: na próxima, as novas dele contam desde a anterior."""
        if desde := self._desde_para(game_id):
            self._atrasados_agora[game_id] = desde

    def _contam(self, game: Any, entraram: list[str], lidos: list[formatos.Desbloqueio], hora_confiavel: bool) -> int:
        """Quantas das que entraram contam como novas no aviso.

        Com hora confiável (Steam, Ubisoft), a conquista anterior à varredura anterior (menos a margem do relógio) é de outro aparelho ou veio da conta: entra no histórico, mas não é novidade. Sem data, conta.
        """
        desde = self._desde_para(game.game_id)
        if not desde or not hora_confiavel:
            return len(entraram)
        horas: dict[str, int] = {}
        for lido in lidos:
            nome = lido.nome.strip().upper()
            if lido.quando > 0 and (nome not in horas or lido.quando < horas[nome]):
                horas[nome] = lido.quando
        limite = desde - MARGEM_DA_STEAM
        return sum(1 for nome in entraram if not 0 < horas.get(nome, 0) < limite)

    def _entregar(self, leitura: Leitura) -> bool:
        try:
            if not self._stopped:
                novas = self._gravar(leitura)
                if leitura.avisar and self._ficou_para_depois(leitura):
                    self._atrasar(leitura.game.game_id)
                if novas and leitura.avisar:
                    self._novas.append((leitura.game.name, novas))
        except Exception:  # pylint: disable=broad-exception-caught
            logging.warning("Falha ao guardar as conquistas de um jogo", exc_info=True)
        return False

    @staticmethod
    def _ficou_para_depois(leitura: Leitura) -> bool:
        """Se um arquivo não pôde ser lido agora, ou se o que se leu não chegou ao histórico."""
        if not leitura.valida or not leitura.completa:
            return True
        return bool(leitura.desbloqueios) and not historico.contem(leitura.game.game_id, leitura.desbloqueios)

    def _entregar_catalogo(self, catalogacao: Catalogacao) -> bool:
        try:
            if self._stopped:
                return False
            game = catalogacao.game
            if catalogacao.mudou and shared.conquistas is not None:
                shared.conquistas.mudou(game.game_id)
            if catalogacao.avisar and catalogacao.chave_recusada and not self._avisou_chave:
                self._avisou_chave = True
                _aviso(_("A chave da Steam Web API foi recusada. Verifique-a nas Preferências."))
        except Exception:  # pylint: disable=broad-exception-caught
            logging.warning("Falha ao entregar o catálogo de conquistas", exc_info=True)
        return False

    def _gravar(self, leitura: Leitura) -> int:
        """Grava o histórico e a fonte. Devolve quantas contam para o aviso."""
        game = leitura.game
        if shared.store.get(game.game_id) is not game or not participa(game):
            return 0
        fonte = leitura.fonte
        # O appID foi corrigido durante a leitura (e o Aplicar já apagou o histórico antigo): são conquistas do jogo errado, e o histórico só cresce.
        if (
            fonte is not None
            and fonte.tipo == fontes.STEAM
            and str(game.steam_appid or "") != leitura.appid
        ):
            return 0
        # Sessão aberta com o vigia ativo: o histórico do jogo é dele agora.
        if sessao.acompanhando(game):
            return 0
        antes = historico.fonte(game.game_id)
        if fonte is None:
            historico.esquecer_fonte(game.game_id)
            self._atualizar_pagina(game, antes is not None)
            return 0
        if fonte.tipo == fontes.UBISOFT:
            return self._gravar_da_ubisoft(leitura, antes)
        if fonte.tipo != fontes.STEAM:
            # A de uma loja com conta é gravada na segunda passada, junto com as conquistas.
            if antes == fonte.texto and not fontes.ativa(fonte):
                # Conta desconectada: sem ela no arquivo, a leitura depois de reconectar é a primeira, e não anuncia o que a conta já tinha.
                historico.registrar(game.game_id, [], fonte=fonte.texto)
            return 0
        entraram, primeira = historico.registrar(
            game.game_id, leitura.desbloqueios, fonte=fonte.texto
        )
        self._atualizar_pagina(game, bool(entraram) or antes != fonte.texto)
        executavel = getattr(game, "executable", "") or ""
        return 0 if primeira else self._contam(game, entraram, leitura.desbloqueios, arquivos.eh_jogo_da_steam(executavel))

    def _gravar_da_ubisoft(self, leitura: Leitura, antes: Optional[str]) -> int:
        """Grava o histórico, a fonte e a conta da Ubisoft; devolve quantas contam para o aviso.

        A primeira leitura (histórico novo, ou fonte ou conta diferente) não avisa: o `.spool` nasce com o que a conta já tinha.
        """
        game = leitura.game
        fonte = leitura.fonte
        if fonte is None or not leitura.valida:
            return 0
        # O executável foi editado depois da leitura: o productId pode ser outro, e o histórico só cresce.
        if (getattr(game, "executable", "") or "") != leitura.executavel:
            return 0
        conta_antes = historico.conta(game.game_id)
        conta = leitura.conta
        if conta is None and antes == fonte.texto:
            # Sem `.spool` agora (o launcher desinstalado, por exemplo): a conta gravada fica.
            conta = conta_antes
        entraram, primeira = historico.registrar(
            game.game_id, leitura.desbloqueios, fonte=fonte.texto, conta=conta
        )
        primeira_da_conta = antes != fonte.texto or conta_antes != conta
        self._atualizar_pagina(game, bool(entraram) or primeira_da_conta or leitura.catalogo_mudou)
        if primeira or primeira_da_conta:
            return 0
        return self._contam(game, entraram, leitura.desbloqueios, hora_confiavel=True)

    def _atualizar_pagina(self, game: Any, mudou: bool) -> None:
        if mudou and shared.conquistas is not None:
            shared.conquistas.mudou(game.game_id)

    def _entregar_da_conta(self, leitura: LeituraDaConta) -> bool:
        try:
            game = leitura.game
            if (
                self._stopped
                or shared.store.get(game.game_id) is not game
                or not participa(game)
                or sessao.acompanhando(game)
                or (loja := contas.da_fonte(leitura.fonte)) is None
                or not loja.conectada()
            ):
                return False
            # Executável editado depois da leitura: o jogo pode ser outro (ou de outra loja) e o histórico só cresce; a próxima varredura refaz.
            if (getattr(game, "executable", "") or "") != leitura.executavel:
                return False
            texto = leitura.fonte.texto
            id_conta = loja.id_da_conta()
            if id_conta is None or id_conta != leitura.conta:
                return False
            antes = historico.fonte(game.game_id)
            conta_antes = historico.conta(game.game_id)
            entraram, primeira = historico.registrar(
                game.game_id, leitura.desbloqueios, fonte=texto, conta=id_conta
            )
            # A primeira leitura da fonte (conta recém-conectada, por exemplo), ou de uma conta diferente da que o histórico conhecia, traz o que a conta já tinha: não é novidade.
            primeira_da_conta = antes != texto or conta_antes != id_conta
            novas = 0 if (primeira or primeira_da_conta) else len(entraram)
            self._atualizar_pagina(game, bool(entraram) or primeira_da_conta)
            if novas and leitura.avisar:
                self._novas_da_conta.append((game.name, novas))
        except Exception:  # pylint: disable=broad-exception-caught
            logging.warning("Falha ao guardar as conquistas da conta de um jogo", exc_info=True)
        return False

    def _concluir_da_conta(self) -> bool:
        """Chamada da fila: não levanta, e a lista sempre zera."""
        try:
            if not self._stopped and (texto := mensagem(self._novas_da_conta)):
                _aviso(texto)
        except Exception:  # pylint: disable=broad-exception-caught
            logging.warning("Falha ao avisar das conquistas novas das contas", exc_info=True)
        finally:
            self._novas_da_conta = []
        return False

    def _concluir(self, inicio: Optional[int] = None) -> bool:
        """Também chamada da fila: não levanta, e a lista sempre zera. ``inicio``: quando começou esta passada, se leu os arquivos de todos os jogos; vira a "varredura anterior" da próxima abertura."""
        try:
            if not self._stopped and (texto := mensagem(self._novas)):
                _aviso(texto)
        except Exception:  # pylint: disable=broad-exception-caught
            logging.warning("Falha ao avisar das conquistas novas", exc_info=True)
        finally:
            self._novas = []
        if inicio is not None and not self._stopped:
            _gravar_anotacao(_ATRASADOS, self._atrasados_agora, self._atrasados)
            try:
                shared.state_schema.set_int64(_ULTIMA_VARREDURA, inicio)
            except Exception:  # pylint: disable=broad-exception-caught
                logging.warning("Falha ao guardar a data da varredura de conquistas", exc_info=True)
        return False
