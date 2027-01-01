# test_process_session.py
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""The automatic play session: what counts as running, and what gets written.
``_poll`` is driven by hand against a controlled monotonic clock (no real timers: the state machine is under test; ``shared.sessao`` is a recording fake).
The clock is monotonic because an NTP correction or a resume from sleep moves ``time()`` and used to credit playtime the game never had."""

import threading
import time

import pytest

from kyron import process_session as ps
from kyron import shared
from kyron.process_session import ProcessSession
from kyron.utils import session_log
from tests.apoio_sessao import SessaoFalsa

PACKAGED = "explorer.exe shell:AppsFolder\\Microsoft.Halo_8wekyb3d8bbwe!Game"
CLASSIC = 'start "" "D:\\SteamLibrary\\steamapps\\common\\Halo\\halo.exe"'


@pytest.fixture
def clock(monkeypatch):
    """A monotonic clock the test moves by hand."""

    class Clock:
        def __init__(self):
            self.now = 1000.0

        def __call__(self):
            return self.now

        def advance(self, seconds):
            self.now += seconds

    instance = Clock()
    monkeypatch.setattr(ps, "monotonic", instance)
    return instance


@pytest.fixture
def running(monkeypatch):
    """Control all three answers ``_is_running`` can get."""

    class Answers:
        package = False
        name = False
        folder = False
        asked: list = []

    answers = Answers()
    answers.asked = []

    def package(family):
        answers.asked.append(("package", family))
        return answers.package

    def name(exe):
        answers.asked.append(("name", exe))
        return answers.name

    def folder(directory):
        answers.asked.append(("folder", directory))
        return answers.folder

    monkeypatch.setattr(ps, "is_package_running", package)
    monkeypatch.setattr(ps, "is_process_running", name)
    monkeypatch.setattr(ps, "is_process_running_under", folder)
    return answers


@pytest.fixture(autouse=True)
def sessao(monkeypatch):
    falsa = SessaoFalsa()
    monkeypatch.setattr(shared, "sessao", falsa, raising=False)
    return falsa


class TimerFalso:
    def __init__(self):
        self.parados = 0

    def stop(self):
        self.parados += 1

    def deleteLater(self):
        pass


@pytest.fixture
def session_window(monkeypatch):
    """Capture the manual window instead of building a real one."""
    import kyron.session_window as sw

    built: list = []

    class FakeSessionWindow:
        def __init__(self, game, espera=0):
            built.append((game, espera))

        def present(self):
            return None

    monkeypatch.setattr(sw, "SessionWindow", FakeSessionWindow)
    return built


@pytest.fixture(autouse=True)
def no_active_session():
    ProcessSession.active = None
    yield
    ProcessSession.active = None


def make_session(make_game, executable=PACKAGED, **overrides):
    game = make_game(executable=executable, **overrides)
    return ProcessSession(game)


# --- What counts as running ---


def test_package_identity_alone_is_enough(make_game, running, clock):
    session = make_session(make_game)
    running.package = True

    assert session._is_running() is True


def test_a_configured_name_is_honoured_for_a_packaged_game(
    make_game, running, clock
):
    """The package path must not return early: a refused ``OpenProcess`` looks like a plain unpackaged process, so a package that says nothing is no evidence the game is not running, and a configured process name must be honoured."""
    session = make_session(
        make_game, track_process=True, process_executable="halo.exe"
    )
    assert session.package_family, "precondition: this is a packaged game"
    running.package = False
    running.name = True

    assert session._is_running() is True


def test_the_install_folder_is_the_third_answer(make_game, running, clock):
    session = make_session(make_game, executable=CLASSIC)
    assert session.install_dir, "precondition: the command names a folder"
    running.folder = True

    assert session._is_running() is True


def test_nothing_running_is_not_running(make_game, running, clock):
    session = make_session(
        make_game, track_process=True, process_executable="halo.exe"
    )
    assert session._is_running() is False


def test_a_name_the_user_turned_off_is_not_used(make_game, running, clock):
    """The field keeps its value while the switch is off; it must not be read."""
    session = make_session(
        make_game, track_process=False, process_executable="halo.exe"
    )
    assert session.exe_name == ""


# --- Accumulating time ---


def test_sub_second_remainder_is_carried(make_game, running, clock):
    """100 polls of 2.5 s are 250 s, not 200: truncating every poll lost time."""
    session = make_session(make_game)
    session.started = True
    session.counting = True
    session.last_tick = clock.now

    for _ in range(100):
        clock.advance(2.5)
        session._accumulate()

    assert session.session_seconds == 250
    assert session.game.playtime == 250


def test_a_wall_clock_jump_changes_nothing(make_game, running, clock, monkeypatch):
    """The wall clock is never read; only the monotonic one is."""
    session = make_session(make_game)
    session.started = True
    session.counting = True
    session.last_tick = clock.now

    monkeypatch.setattr("time.time", lambda: 1_000_000_000.0)
    clock.advance(10)
    session._accumulate()

    monkeypatch.setattr("time.time", lambda: 0.0)
    clock.advance(10)
    session._accumulate()

    assert session.session_seconds == 20


def test_m6_a_noite_dormindo_nao_vira_tempo_de_jogo(make_game, running, clock):
    """O PC dormiu a noite toda: só um intervalo de verificação conta como tempo de jogo."""
    session = make_session(make_game)
    session.started = True
    session.counting = True
    session.last_tick = clock.now

    clock.advance(8 * 3600)
    session._accumulate()

    assert session.session_seconds == session.POLL_INTERVAL
    assert session.game.playtime == session.POLL_INTERVAL


def test_paused_time_is_not_counted(make_game, running, clock):
    """The grace wait after a process vanishes must never become playtime."""
    session = make_session(make_game)
    session.started = True
    session.counting = False
    session.last_tick = clock.now

    clock.advance(60)
    session._accumulate()

    assert session.session_seconds == 0


# --- The process never appears ---


def test_a_packaged_game_that_never_appeared_records_nothing(
    make_game, running, clock, sessao, session_window
):
    """No process of this package means the game has not started; handing that to the manual window would show a counter running until somebody closes it, and shutdown would write hours the game never had."""
    session = make_session(make_game)

    for _ in range(session.PACKAGE_STARTUP_GRACE // session.POLL_INTERVAL):
        session._poll(session._is_running())

    assert session.game.playtime == 0
    assert session.game.saves == 0
    assert session_window == [], "must not fall back to the manual window"
    assert sessao.avisos == ["Não foi possível detectar Test Game em execução"]
    assert ProcessSession.active is None


def test_a_classic_game_that_never_appeared_falls_back_to_the_manual_window(
    make_game, running, clock, session_window
):
    """Here "never seen" really can mean "lost track of it"."""
    session = make_session(make_game, executable=CLASSIC)

    for _ in range(session.STARTUP_GRACE // session.POLL_INTERVAL):
        session._poll(session._is_running())

    assert session_window == [(session.game, session.STARTUP_GRACE)]


def test_the_two_startup_graces_differ(make_game, running, clock):
    """A packaged game either shows a process within seconds or it failed."""
    packaged = make_session(make_game)
    classic = make_session(make_game, executable=CLASSIC)

    assert packaged.startup_grace == ProcessSession.PACKAGE_STARTUP_GRACE
    assert classic.startup_grace == ProcessSession.STARTUP_GRACE
    assert packaged.startup_grace < classic.startup_grace


# --- The grace window ---


def test_a_game_that_relaunches_itself_keeps_its_session(
    make_game, running, clock, schema
):
    """The session survives and the wait is not counted. When a poll finds the process gone, the stretch since the previous poll is banked (the game died somewhere inside it); the whole grace wait after that is dropped."""
    schema["process-tracking-grace"] = 30
    session = make_session(make_game)
    # `start()` is what normally publishes this; these tests drive `_poll`
    # directly, so it is set by hand to model a session already under way.
    ProcessSession.active = session
    running.package = True

    session._poll(session._is_running())  # seen: the clock starts
    clock.advance(10)
    session._poll(session._is_running())
    assert session.session_seconds == 10

    running.package = False  # swapped itself for another executable
    clock.advance(10)
    session._poll(session._is_running())
    clock.advance(10)
    session._poll(session._is_running())

    running.package = True  # back
    clock.advance(10)
    session._poll(session._is_running())
    clock.advance(5)
    session._poll(session._is_running())

    assert session.counting is True
    assert ProcessSession.active is not None
    # 45 s of wall time: 10 + 10 banked while it was (last seen) running, then
    # 20 s of absence dropped, then 5 s after it came back.
    assert session.session_seconds == 25
    assert session.session_seconds < (clock.now - 1000)


def test_a_game_gone_past_the_grace_ends_and_records(
    make_game, running, clock, schema, sessao
):
    schema["process-tracking-grace"] = 5
    session = make_session(make_game)
    ProcessSession.active = session
    running.package = True

    session._poll(session._is_running())
    clock.advance(30)
    session._poll(session._is_running())
    assert session.session_seconds == 30

    running.package = False
    session._poll(session._is_running())
    clock.advance(10)
    session._poll(session._is_running())

    assert ProcessSession.active is None
    assert session.game.playtime == 30
    assert session.game.saves >= 1
    assert [seg for _jogo, seg in sessao.toasts] == [30]


# --- Teardown ---


@pytest.mark.parametrize("packaged", [True, False])
def test_o_timer_para_uma_vez_so(make_game, running, clock, session_window, packaged):
    """Desistir da espera para o timer, e o `stop` que vem logo depois não o para de novo."""
    session = make_session(make_game, executable=PACKAGED if packaged else CLASSIC)
    timer = session.timer = TimerFalso()

    for _ in range(session.startup_grace // session.POLL_INTERVAL):
        session._poll(session._is_running())

    assert timer.parados == 1
    assert session.timer is None


def test_parar_com_o_timer_ligado_para_uma_vez(make_game, running, clock):
    """Parar antes da hora para o timer, e parar de novo não repete."""
    session = make_session(make_game)
    timer = session.timer = TimerFalso()
    session.stop(record=False)
    session.stop(record=False)

    assert timer.parados == 1


def test_flush_writes_the_current_stretch_and_touches_no_widget(
    make_game, running, clock, sessao
):
    """Used on shutdown, when widgets may already be gone."""
    session = make_session(make_game)
    running.package = True
    session._poll(session._is_running())
    clock.advance(25)

    session.flush()

    assert session.game.playtime == 25
    assert session.game.saves == 1
    assert sessao.avisos == [] and sessao.toasts == []
    assert sessao.presented == 0


def test_flush_before_the_game_was_ever_seen_writes_nothing(
    make_game, running, clock
):
    """Nothing was counted, so nothing is persisted."""
    session = make_session(make_game)

    session.flush()

    assert session.game.saves == 0


def test_a_second_launch_ends_the_first_session_recording_it(
    make_game, running, clock, sessao
):
    """Two trackers must never count at once."""
    first = make_session(make_game)
    ProcessSession.active = first
    running.package = True
    first._poll(first._is_running())
    clock.advance(30)

    # What Game.launch does before starting the next session.
    if ProcessSession.active is not None:
        ProcessSession.active.stop(record=True)

    assert ProcessSession.active is None
    assert first.game.playtime == 30
    assert first.game.saves >= 1


def test_the_never_launched_notice_carries_the_name_verbatim(make_game, running, clock, sessao):
    """O texto vai puro: o nome com "&" chega inteiro (a camada o mostra em PlainText)."""
    session = make_session(make_game, name="Sam & Max")

    session.stop(record=False, never_launched=True)

    assert sessao.avisos == ["Não foi possível detectar Sam & Max em execução"]


def test_stopping_hides_the_session_blocker(make_game, running, clock, sessao):
    """The main window is blocked for the length of a session and no longer."""
    session = make_session(make_game)
    session.stop(record=False)

    assert None in sessao.blocker


def test_the_clock_shows_the_time_that_is_being_recorded(make_game, running, clock, sessao):
    """O relógio da tela de sessão lê `elapsed`, não `session_seconds` (que só se mexe a cada verificação e faria um relógio de um segundo ficar parado e pular dois); fica em zero enquanto o jogo não aparece."""
    session = make_session(make_game)
    session.start()

    # Esperando o jogo aparecer: nada a mostrar ainda.
    clock.advance(30)
    session._poll(session._is_running())
    assert session.elapsed == 0

    running.package = True
    session._poll(session._is_running())  # jogo visto, relógio começa a contar

    clock.advance(5)
    assert session.elapsed == 5  # sem esperar a próxima verificação
    session._poll(session._is_running())
    clock.advance(2)
    assert session.elapsed == 7

    # Jogo sumiu: o relógio para junto, e a espera de tolerância não conta.
    running.package = False
    session._poll(session._is_running())
    clock.advance(60)
    assert session.elapsed == 7

    session.stop(record=True)


# --- A espera, a falha ao perguntar e o fim ---


def test_a_espera_vira_tempo_quando_cai_na_janela_manual(make_game, running, clock, sessao, monkeypatch):
    """O jogo podia estar aberto fora da pasta vigiada: os cinco minutos contam no "Já terminei de jogar"."""
    import kyron.session_window as sw  # noqa: PLC0415

    monkeypatch.setattr(sw, "monotonic", clock)
    session = make_session(make_game, executable=CLASSIC)
    while sw.SessionWindow.active is None:
        clock.advance(session.POLL_INTERVAL)
        session._poll(session._is_running())
    clock.advance(60)
    sw.SessionWindow.active.close()

    assert [segundos for _jogo, segundos in sessao.toasts] == [360]
    assert session.game.playtime == 360


def test_nao_saber_dos_processos_nao_encerra_nem_gasta_a_espera(make_game, running, clock, schema):
    schema["process-tracking-grace"] = 0
    session = make_session(make_game, executable=CLASSIC)
    ProcessSession.active = session
    running.folder = None
    session._poll(session._is_running())
    assert session.waited == 0

    running.folder = True
    session._poll(session._is_running())
    clock.advance(2)
    running.folder = None
    session._poll(session._is_running())
    assert ProcessSession.active is session and session.counting

    running.folder = True
    clock.advance(2)
    session._poll(session._is_running())
    assert session.session_seconds == 4  # nada se perdeu

    running.folder = False
    session._poll(session._is_running())
    assert ProcessSession.active is None


def test_falha_ao_devolver_a_tela_nao_perde_a_sessao_nem_a_janela(make_game, running, clock, sessao, caplog):
    session = make_session(make_game, executable=CLASSIC)
    running.folder = True
    session._poll(session._is_running())
    clock.advance(20)
    vistos = []

    def quebra():
        vistos.extend(session_log.load(session.game.game_id))  # já anotada quando a tela começa a mudar
        raise RuntimeError("registro recusado")

    sessao.hide_session_blocker = quebra
    session.stop()

    assert [linha["seconds"] for linha in vistos] == [20]
    assert session.game.updates == 1 and sessao.presented == 1 and len(sessao.toasts) == 1
    assert "registro recusado" in caplog.text


def test_o_fim_roda_uma_vez(make_game, running, clock, sessao):
    session = make_session(make_game, executable=CLASSIC)
    running.folder = True
    session._poll(session._is_running())
    clock.advance(20)

    session.stop()
    clock.advance(20)
    session.stop()
    session._receber(True)  # a resposta que ainda estava a caminho

    assert [linha["seconds"] for linha in session_log.load(session.game.game_id)] == [20]
    assert session.game.playtime == 20 and sessao.presented == 1


def test_jogo_que_nao_abriu_encerra_sem_contar(make_game, running, clock, sessao):
    session = make_session(make_game, executable=CLASSIC)
    clock.advance(30)
    session.nao_abriu()
    session.nao_abriu()

    assert sessao.avisos == ["Não foi possível iniciar Test Game."]
    assert session.game.playtime == 0 and sessao.toasts == [] and sessao.presented == 1


def test_falha_do_comando_depois_de_o_jogo_aparecer_nao_encerra(make_game, running, clock, sessao):
    session = make_session(make_game, executable=CLASSIC)
    ProcessSession.active = session
    running.folder = True
    session._poll(session._is_running())
    session.nao_abriu()
    assert ProcessSession.active is session and sessao.avisos == []


@pytest.mark.parametrize("nome", ["GalaxyClient.exe", "steam", r"C:\Steam\steam.exe"])
def test_o_programa_da_loja_nunca_conta_como_o_jogo(make_game, nome):
    assert not any(ps.sinais_do_jogo(make_game(executable="steam://run/1", track_process=True, process_executable=nome)))


def test_a_consulta_roda_fora_da_thread_da_tela_e_uma_por_vez(make_game, running, clock, flush_idle, monkeypatch):
    session = make_session(make_game, executable=CLASSIC)
    threads, liberar = [], threading.Event()

    def devagar():
        threads.append(threading.current_thread())
        liberar.wait(5)
        return True

    monkeypatch.setattr(session, "_is_running", devagar)
    session._consultar()
    session._consultar()  # a anterior ainda não respondeu
    liberar.set()
    for _ in range(100):
        if threads and not threads[0].is_alive():
            break
        time.sleep(0.01)
    flush_idle()

    assert len(threads) == 1 and threads[0] is not threading.main_thread()
    assert session.started
