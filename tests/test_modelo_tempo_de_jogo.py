# test_modelo_tempo_de_jogo.py
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""O `TempoDeJogo`: o que a página "Tempo de jogo" mostra, sem tela."""

import builtins
from datetime import date, datetime

import pytest
from kyron import idioma
from kyron.jogo import Jogo
from kyron.modelos import tempo_de_jogo as modulo
from kyron.modelos.tempo_de_jogo import TempoDeJogo
from kyron.playstation import dados
from kyron.playstation.api import Titulo
from kyron.utils import session_log

_CONTA = "1234567890"


class _Loja:
    def __init__(self, *jogos):
        self.jogos = list(jogos)

    def __iter__(self):
        return iter(self.jogos)


def _jogo(game_id, nome, playtime, **extra):
    return Jogo({"source": "imported", "game_id": game_id, "name": nome, "executable": "x.exe", "added": 0, "playtime": playtime, **extra})


def _ts(*args):
    return int(datetime(*args).timestamp())


def _ps(title_id="PPSA01234_00", nome="Elden Ring", segundos=36000, vezes=4, plataforma="ps5"):
    titulo = Titulo(
        title_id=title_id, nome=nome, plataforma=plataforma, imagem="https://image.api.playstation.com/a.png",
        vezes=vezes, primeira=_ts(2026, 1, 2, 10), ultima=_ts(2026, 12, 1, 22), segundos=segundos,
    )  # fmt: skip
    dados.registrar(_CONTA, [titulo], _ts(2026, 12, 1, 23))
    return f"ps:{_CONTA}:{title_id}"


@pytest.fixture
def abrir(monkeypatch):
    monkeypatch.setattr(modulo, "_iniciar", lambda alvo: alvo())
    monkeypatch.setattr(modulo, "na_thread_principal", lambda funcao, *args: funcao(*args))
    monkeypatch.setattr(modulo, "_hoje", lambda: date(2026, 12, 9))
    monkeypatch.setattr(modulo.sincronizacao, "talvez", lambda forcar=False: False)
    criados = []

    def criar(*jogos):
        modelo = TempoDeJogo(_Loja(*jogos))
        modelo.abrir()
        criados.append(modelo)
        return modelo

    yield criar
    for modelo in criados:
        modelo.fechar()


def _nomes(modelo):
    return [linha["nome"] for linha in modelo.linhas]


def test_todo_o_periodo_usa_playtime_e_mostra_asterisco(abrir):
    session_log.record("imported_1", 7200, _ts(2026, 12, 8, 21))
    modelo = abrir(_jogo("imported_1", "Hades", 36000))

    modelo.escolherPeriodo("tudo")

    assert modelo.rotuloDoPeriodo == "Todo o período"
    assert modelo.cartoes[0] == {"valor": "10 horas", "rotulo": "Tempo de jogo", "asterisco": True}
    assert "8 horas" in modelo.notaSemData
    # Sem dizer a causa: também pode ser um jogo em andamento ou o PlayStation antes do login.
    assert modelo.notaSemData == "* Inclui 8 horas de tempo sem data conhecida; esse tempo não aparece nos outros períodos."
    assert modelo.linhas[0]["texto"] == "10 horas"


def test_mes_usa_so_sessoes_sem_asterisco(abrir):
    session_log.record("imported_1", 7200, _ts(2026, 12, 8, 21))
    session_log.record("imported_1", 3600, _ts(2026, 11, 20, 21))
    modelo = abrir(_jogo("imported_1", "Hades", 36000))

    modelo.escolherPeriodo("mes")

    assert modelo.rotuloDoPeriodo == "dezembro de 2026"
    assert modelo.cartoes[0] == {"valor": "2 horas", "rotulo": "Tempo de jogo", "asterisco": False}
    assert modelo.notaSemData == ""
    media = next(c for c in modelo.cartoes if c["rotulo"] == "Média por sessão")
    assert media["valor"] == "2 horas"


def test_media_por_sessao_so_do_pc(abrir):
    session_log.record("imported_1", 3600, _ts(2026, 12, 8, 21))
    _ps(segundos=36000)
    dados.registrar(_CONTA, [Titulo("PPSA01234_00", "Elden Ring", "ps5", "", 4, None, None, 36000 + 7200)], _ts(2026, 12, 8, 23))
    modelo = abrir(_jogo("imported_1", "Hades", 3600))

    modelo.escolherPeriodo("semana")

    assert modelo.cartoes[0]["valor"] == "3 horas"
    # A do PlayStation fica no detalhe do jogo: aqui a média é só do PC, e o cartão diz.
    assert next(c for c in modelo.cartoes if c["rotulo"] == "Média por sessão no PC")["valor"] == "1 hora"
    modelo.escolherVisao("plataformas")
    modelo.entrar("pc")
    assert "Média por sessão" in [c["rotulo"] for c in modelo.cartoes]


def test_deslocar_nao_passa_do_atual(abrir):
    session_log.record("imported_1", 7200, _ts(2026, 12, 8, 21))
    modelo = abrir(_jogo("imported_1", "Hades", 7200))
    modelo.escolherPeriodo("semana")
    # Em português a semana começa na segunda.
    assert modelo.rotuloDoPeriodo == "Semana de 7 a 13 de dezembro"
    modelo.escolherPeriodo("mes")
    assert not modelo.podeAvancar

    modelo.deslocar(1)
    assert modelo.rotuloDoPeriodo == "dezembro de 2026"

    modelo.deslocar(-1)
    assert modelo.rotuloDoPeriodo == "novembro de 2026"
    assert modelo.podeAvancar
    assert modelo.linhas == []

    modelo.deslocar(5)
    assert modelo.rotuloDoPeriodo == "dezembro de 2026"
    assert _nomes(modelo) == ["Hades"]

    modelo.escolherPeriodo("ano")
    modelo.deslocar(-1)
    assert modelo.rotuloDoPeriodo == "2025"
    modelo.escolherPeriodo("tudo")
    assert not modelo.podeAvancar


def test_entrar_e_voltar_no_caminho(abrir):
    session_log.record("imported_1", 7200, _ts(2026, 12, 8, 21))
    modelo = abrir(_jogo("imported_1", "Hades", 7200, genre="RPG"))
    modelo.escolherVisao("generos")
    assert modelo.caminho == ["Gêneros"]
    assert _nomes(modelo) == ["RPG"]

    modelo.entrar("RPG")
    assert modelo.caminho == ["Gêneros", "RPG"]
    assert _nomes(modelo) == ["Hades"]
    assert any(c["rotulo"] == "do total" for c in modelo.cartoes)

    modelo.entrar(modelo.linhas[0]["chave"])
    assert modelo.caminho == ["Gêneros", "RPG", "Hades"]
    assert modelo.detalhe["nome"] == "Hades"
    assert modelo.detalhe["historicos"] == [{"gameId": "imported_1", "nome": "Hades", "playstation": []}]

    modelo.voltar()
    assert modelo.caminho == ["Gêneros", "RPG"]
    assert modelo.detalhe == {}
    modelo.voltar()
    modelo.voltar()
    assert modelo.caminho == ["Gêneros"]

    modelo.entrar("RPG")
    modelo.escolherVisao("jogos")
    assert modelo.caminho == ["Jogos"]


def test_detalhe_ps_tem_media_por_vez(abrir):
    _ps(segundos=36000, vezes=4)
    modelo = abrir()
    modelo.escolherVisao("jogos")
    modelo.escolherPeriodo("tudo")

    assert modelo.linhas[0]["ehPlaystation"]
    assert modelo.linhas[0]["plataforma"] == "PS5"
    modelo.entrar(modelo.linhas[0]["chave"])

    ps = modelo.detalhe["playstation"][0]
    assert ps["media"] == "2,5 horas"
    assert ps["total"] == "10 horas"
    assert ps["vezes"] == "4"
    assert ps["primeira"] == "02/01/2026"
    assert modelo.detalhe["historicos"] == []


def test_mesclar_e_separar_refazem_as_linhas(abrir):
    ps = _ps(nome="ELDEN RING™")
    _ps(title_id="PPSA09999_00", nome="Astro Bot", segundos=3600)
    modelo = abrir(_jogo("imported_1", "Elden Ring", 7200, genre="RPG"), _jogo("imported_2", "Hades", 3600))
    modelo.escolherVisao("jogos")
    modelo.escolherPeriodo("tudo")
    assert sorted(_nomes(modelo)) == ["Astro Bot", "Elden Ring", "Hades"]
    elden = next(linha for linha in modelo.linhas if linha["nome"] == "Elden Ring")
    assert elden["texto"] == "12 horas"
    assert elden["plataforma"] == "PC · PS5"

    modelo.entrar(elden["chave"])
    modelo.separar(elden["chave"])
    modelo.voltar()
    assert sorted(_nomes(modelo)) == ["Astro Bot", "ELDEN RING™", "Elden Ring", "Hades"]

    modelo.mesclar(ps, "pc:imported_1")
    assert sorted(_nomes(modelo)) == ["Astro Bot", "Elden Ring", "Hades"]

    assert "pc:imported_2" in [c["chave"] for c in modelo.candidatos("had")["jogos"]]
    assert modelo.candidatos("zzz") == {"jogos": [], "haMais": False}


def test_dois_jogos_do_pc_de_nome_parecido_sao_duas_linhas(abrir):
    modelo = abrir(_jogo("a", "Mafia", 3600), _jogo("b", "Mafia: Definitive Edition", 7200))
    modelo.escolherVisao("jogos")
    modelo.escolherPeriodo("tudo")
    assert [(linha["nome"], linha["texto"]) for linha in modelo.linhas] == [
        ("Mafia: Definitive Edition", "2 horas"), ("Mafia", "1 hora"),
    ]  # fmt: skip


def test_a_versao_do_ps_fica_com_o_jogo_do_pc_da_grade(abrir):
    """A grade a põe no primeiro da biblioteca: um removido, ou um sem tempo (que a página não lista), não a tira dela."""
    _ps(nome="Mafia")
    removido = _jogo("a", "Mafia", 3600, removed=True)
    modelo = abrir(removido, _jogo("b", "Mafia: Definitive Edition", 7200))
    modelo.escolherPeriodo("tudo")
    assert {linha["chave"]: linha["plataforma"] for linha in modelo.linhas} == {"pc:a": "", "pc:b": "PC · PS5"}
    modelo = abrir(_jogo("a", "Mafia", 0), _jogo("b", "Mafia: Definitive Edition", 7200))
    modelo.escolherPeriodo("tudo")
    assert {linha["chave"]: linha["plataforma"] for linha in modelo.linhas} == {f"ps:{_CONTA}:PPSA01234_00": "PS5", "pc:b": ""}
    achados = modelo.candidatos("mafia")["jogos"]
    assert achados and "pc:a" not in [c["chave"] for c in achados]


def test_dois_jogos_do_pc_mesclados_a_mao_abrem_o_detalhe(abrir):
    modelo = abrir(_jogo("a", "Mafia", 3600), _jogo("b", "Mafia: Definitive Edition", 7200))
    modelo.escolherVisao("jogos")
    modelo.escolherPeriodo("tudo")
    assert [linha["temDetalhe"] for linha in modelo.linhas] == [False, False]
    modelo.mesclar("pc:a", "pc:b")
    assert [(linha["texto"], linha["temDetalhe"]) for linha in modelo.linhas] == [("3 horas", True)]
    modelo.entrar(modelo.linhas[0]["chave"])
    assert modelo.detalhe["podeSeparar"] is True
    assert modelo.detalhe["historicos"] == [
        {"gameId": "a", "nome": "Mafia", "playstation": []},
        {"gameId": "b", "nome": "Mafia: Definitive Edition", "playstation": []},
    ]  # fmt: skip
    assert [p["rotulo"] for p in modelo.detalhe["plataformas"]] == ["PC · Mafia", "PC · Mafia: Definitive Edition"]
    modelo.separar("pc:a")
    assert len(modelo._jogos) == 2  # noqa: SLF001


def test_mesclar_leva_todas_as_versoes_do_jogo_aberto(abrir):
    _ps(nome="Astro Bot")
    _ps(title_id="CUSA01234_00", nome="Astro Bot", plataforma="ps4")
    modelo = abrir(_jogo("a", "Mafia", 3600))
    modelo.escolherVisao("jogos")
    modelo.escolherPeriodo("tudo")
    modelo.mesclar(f"ps:{_CONTA}:PPSA01234_00", "pc:a")
    assert [linha["plataforma"] for linha in modelo.linhas] == ["PC · PS4 · PS5"]


def test_mesclado_usa_metadados_do_pc(abrir):
    ps = _ps(nome="Elden Ring")
    modelo = abrir(_jogo("imported_1", "Elden Ring", 7200), _jogo_ps(genre="Ação", developer="FromSoftware"))
    modelo.escolherPeriodo("tudo")
    modelo.escolherVisao("generos")
    assert _nomes(modelo) == ["Sem gênero"]

    modelo.separar(ps)
    assert sorted(_nomes(modelo)) == ["Ação", "Sem gênero"]


def _jogo_ps(title_id="PPSA01234_00", **extra):
    return _jogo(f"playstation_{title_id}", "Elden Ring", 0, **{"source": "playstation", "executable": "", **extra})


@pytest.mark.parametrize("removido", [False, True])
def test_dados_do_playstation_vem_do_jogo_da_biblioteca(abrir, removido):
    _ps()
    modelo = abrir(
        _jogo_ps(genre="RPG", developer="FromSoftware", release_date="25 Feb, 2022", status="playing", removed=removido)
    )
    modelo.escolherPeriodo("tudo")
    vistos = {}
    for visao in ("generos", "desenvolvedoras", "lancamento", "status", "jogos"):
        modelo.escolherVisao(visao)
        vistos[visao] = _nomes(modelo)
    assert vistos == {
        "generos": ["RPG"], "desenvolvedoras": ["FromSoftware"], "lancamento": ["2022"], "status": ["Jogando"],
        "jogos": ["Elden Ring"],
    }  # fmt: skip


def test_troca_de_idioma_refaz_textos(abrir, monkeypatch):
    session_log.record("imported_1", 7200, _ts(2026, 12, 8, 21))
    modelo = abrir(_jogo("imported_1", "Hades", 7200))
    modelo.escolherVisao("generos")
    modelo.escolherPeriodo("mes")
    linhas = [(linha["chave"], linha["texto"]) for linha in modelo.linhas]
    assert _nomes(modelo) == ["Sem gênero"]
    monkeypatch.setattr(session_log, "load", lambda *_a: pytest.fail("releu o disco"))
    monkeypatch.setattr(dados, "itens", lambda: pytest.fail("releu o disco"))

    ingles = {"Gêneros": "Genres", "Sem gênero": "No genre", "{0} de {1}": "{0} {1}", "Tempo de jogo": "Playtime", "{} horas": "{} hours"}
    monkeypatch.setattr(builtins, "_", lambda texto: ingles.get(texto, texto))
    monkeypatch.setattr(idioma, "_atual", "en")
    modelo._refazer()  # noqa: SLF001

    assert modelo.rotuloDoPeriodo == "December 2026"
    assert modelo.caminho == ["Genres"]
    assert _nomes(modelo) == ["No genre"]
    assert modelo.cartoes[0]["rotulo"] == "Playtime"
    assert [linha["chave"] for linha in modelo.linhas] == [chave for chave, _texto in linhas]
    assert modelo.linhas[0]["texto"] == "2 hours"


def test_inclui_removidos_e_bloqueados(abrir):
    session_log.record("apagado", 600, _ts(2026, 12, 8, 21))
    modelo = abrir(
        _jogo("imported_1", "Zerado e removido", 3600, removed=True, status="beaten"),
        _jogo("imported_2", "Bloqueado", 1800, blacklisted=True),
        _jogo("imported_3", "Sem tempo", 0),
    )
    modelo.escolherVisao("jogos")
    modelo.escolherPeriodo("tudo")

    assert _nomes(modelo) == ["Zerado e removido", "Bloqueado"]


def test_habitos_sem_jogos_do_playstation_nao_leva_nota(abrir):
    session_log.record("imported_1", 3600, _ts(2026, 12, 8, 21))
    modelo = abrir(_jogo("imported_1", "Hades", 3600))
    modelo.escolherVisao("habitos")
    assert (modelo.habitos["nota"], modelo.temPlaystation) == ("", False)


def test_habitos_so_do_pc_com_nota(abrir):
    session_log.record("imported_1", 3600, _ts(2026, 12, 8, 21))
    _ps()
    modelo = abrir(_jogo("imported_1", "Hades", 3600))
    modelo.escolherPeriodo("semana")
    modelo.escolherVisao("habitos")

    habitos = modelo.habitos
    assert habitos["dias"][0] == "segunda-feira"
    assert len(habitos["horas"]) == 24
    celula = next(c for c in habitos["celulas"] if c["fracao"] == 1)
    assert (celula["dia"], celula["hora"]) == (1, 20)
    assert habitos["nota"] == "Os jogos do PlayStation não entram nesta visão, pois o PlayStation não informa os horários."
    assert modelo.temPlaystation is True
    assert modelo.linhas == []


def test_grafico_da_semana_por_plataforma(abrir):
    session_log.record("imported_1", 3600, _ts(2026, 12, 8, 21))
    modelo = abrir(_jogo("imported_1", "Hades", 3600))
    modelo.escolherPeriodo("semana")

    assert len(modelo.grafico) == 7
    assert modelo.grafico[1]["rotulo"] == "ter."
    assert modelo.grafico[1]["pc"] == 3600
    assert modelo.grafico[1]["ps"] == 0


def test_leitura_que_chega_depois_de_fechar_e_ignorada(abrir, monkeypatch):
    modelo = abrir()
    pendentes = []
    monkeypatch.setattr(modulo, "_iniciar", pendentes.append)
    session_log.record("imported_1", 3600, _ts(2026, 12, 8, 21))
    modelo._store.jogos.append(_jogo("imported_1", "Hades", 3600))  # noqa: SLF001
    modelo.abrir()
    modelo.fechar()

    pendentes[0]()

    assert modelo.linhas == []


def test_status_vazio_e_sem_informacao(abrir):
    modelo = abrir(_jogo("imported_1", "Hades", 3600, status="beaten"), _jogo("imported_2", "Celeste", 1800))
    modelo.escolherPeriodo("tudo")
    modelo.escolherVisao("status")

    assert _nomes(modelo) == ["Zerado", "Sem informação"]


def test_leitura_em_andamento_nao_desfaz_a_mescla(abrir, monkeypatch):
    ps = _ps(nome="Astro Bot", segundos=3600)
    modelo = abrir(_jogo("imported_1", "Hades", 7200))
    modelo.escolherVisao("jogos")
    modelo.escolherPeriodo("tudo")
    pendentes = []
    monkeypatch.setattr(modulo, "_iniciar", pendentes.append)
    modelo.abrir()  # uma leitura começa, ainda com as mesclas antigas

    lida_antes = []
    monkeypatch.setattr(modulo, "na_thread_principal", lambda funcao, *args: lida_antes.append((funcao, args)))
    pendentes[0]()
    monkeypatch.setattr(modulo, "na_thread_principal", lambda funcao, *args: funcao(*args))
    modelo.mesclar(ps, "pc:imported_1")
    assert _nomes(modelo) == ["Hades"]

    funcao, args = lida_antes[0]
    funcao(*args)  # chega depois da mescla

    assert _nomes(modelo) == ["Hades"]
    pendentes[-1]()
    assert _nomes(modelo) == ["Hades"]


def test_carregando_ate_a_primeira_leitura(abrir, monkeypatch):
    pendentes = []
    monkeypatch.setattr(modulo, "_iniciar", pendentes.append)
    modelo = abrir(_jogo("imported_1", "Hades", 3600))
    assert modelo.carregando
    modelo.escolherPeriodo("tudo")

    pendentes[0]()

    assert not modelo.carregando
    assert _nomes(modelo) == ["Hades"]


def test_aviso_da_sincronizacao_rele_os_jogos(abrir, monkeypatch):
    ouvintes = []
    monkeypatch.setattr(modulo.sincronizacao, "ao_terminar", lambda ouvinte: ouvintes.append(ouvinte) or (lambda: None))
    modelo = abrir()
    session_log.record("imported_1", 3600, _ts(2026, 12, 8, 21))
    modelo._store.jogos.append(_jogo("imported_1", "Hades", 3600))  # noqa: SLF001

    ouvintes[0]()

    assert _nomes(modelo) == ["Hades"]


def test_erro_na_leitura_tira_o_carregando(abrir, monkeypatch):
    def falhar(_store):
        raise OSError("disco")

    monkeypatch.setattr(modulo, "_ler", falhar)
    modelo = abrir(_jogo("imported_1", "Hades", 3600))

    assert modelo.carregando is False


def test_linhas_so_avisam_quando_mudam(abrir):
    session_log.record("imported_1", 7200, _ts(2026, 12, 8, 21))
    modelo = abrir(_jogo("imported_1", "Hades", 36000))
    avisos = []
    modelo.linhasMudaram.connect(lambda: avisos.append(1))

    modelo._sincronizou()  # noqa: SLF001; como o aviso do fim da sincronização, sem nada novo
    assert avisos == []
    modelo.escolherPeriodo("tudo")
    assert avisos == [1]


def test_jogo_mesclado_tem_a_parte_do_playstation(abrir):
    session_log.record("imported_1", 3600, _ts(2026, 12, 8, 21))
    _ps(segundos=36000)
    dados.registrar(_CONTA, [Titulo("PPSA01234_00", "Elden Ring", "ps5", "", 4, None, None, 36000 + 3600)], _ts(2026, 12, 8, 23))
    modelo = abrir(_jogo("imported_1", "Elden Ring", 3600))

    modelo.escolherPeriodo("mes")

    linha = modelo.linhas[0]
    assert linha["plataforma"] == "PC · PS5"
    assert linha["fracao"] == 1
    assert linha["fracaoPs"] == pytest.approx(0.5)


def test_linhas_e_versoes_levam_a_capa_local(abrir, monkeypatch):
    monkeypatch.setattr(modulo.capas, "url", lambda imagem: "file:///ps.png" if imagem else "")
    monkeypatch.setattr(modulo, "_capa_do_pc", lambda jogo: "file:///pc.png")
    _ps()
    modelo = abrir(_jogo("imported_1", "Hades", 3600))
    modelo.escolherVisao("jogos")
    modelo.escolherPeriodo("tudo")
    assert {linha["nome"]: linha["capa"] for linha in modelo.linhas} == {"Hades": "file:///pc.png", "Elden Ring": "file:///ps.png"}

    modelo.entrar(modelo.linhas[0]["chave"])
    assert modelo.detalhe["playstation"][0]["capa"] == "file:///ps.png"

    modelo.escolherVisao("plataformas")
    assert [linha["capa"] for linha in modelo.linhas] == ["", ""]


def test_jogo_mesclado_usa_a_capa_do_pc_e_na_falta_a_do_playstation(abrir, monkeypatch):
    do_pc = ["file:///pc.png"]
    monkeypatch.setattr(modulo.capas, "url", lambda imagem: "file:///ps.png")
    monkeypatch.setattr(modulo, "_capa_do_pc", lambda jogo: do_pc[0])
    _ps(nome="Hades")
    for esperada in ("file:///pc.png", "file:///ps.png"):
        modelo = abrir(_jogo("imported_1", "Hades", 3600))
        modelo.escolherPeriodo("tudo")
        assert [linha["capa"] for linha in modelo.linhas] == [esperada]
        do_pc[0] = ""


def test_abrir_no_jogo_mostra_o_detalhe_e_devolve_o_que_estava(abrir):
    """Da página do jogo: o total de lá é o de todo o período; o mês não teria nada deste jogo."""
    chave = _ps()
    session_log.record("a", 3600, end=_ts(2026, 12, 8, 21))
    modelo = abrir(_jogo("a", "Hades", 7200))
    modelo.escolherVisao("plataformas")
    modelo.escolherPeriodo("ano")
    modelo.entrar("pc")
    modelo.fechar()
    modelo.abrirNoJogo("playstation_PPSA01234_00")
    assert (modelo.detalhe["chave"], modelo.periodo) == (chave, "tudo")
    assert modelo.caminho == ["Jogos", "Elden Ring"]
    modelo.fechar()
    modelo.abrir()
    assert (modelo.visao, modelo.periodo, modelo.caminho) == ("plataformas", "ano", ["Plataformas", "PC"])


def test_abrir_no_jogo_com_a_leitura_ainda_por_chegar(abrir, monkeypatch):
    modelo = abrir()
    modelo.fechar()
    _ps()
    leituras = []
    monkeypatch.setattr(modulo, "_iniciar", leituras.append)
    modelo.abrirNoJogo("playstation_PPSA01234_00")
    assert modelo.detalhe == {}
    leituras[0]()
    assert modelo.detalhe["nome"] == "Elden Ring"


def test_abrir_num_jogo_sem_dados_fica_na_lista(abrir):
    modelo = abrir(_jogo("a", "Hades", 7200))
    modelo.fechar()
    modelo.abrirNoJogo("playstation_PPSA09999_00")
    assert (modelo.caminho, modelo.detalhe) == (["Jogos"], {})


def test_fechar_a_pagina_antiga_nao_fecha_os_dados_da_nova(abrir):
    """A página que sai só é destruída depois de a nova abrir."""
    modelo = abrir(_jogo("imported_1", "Hades", 3600))
    antiga = modelo.abrir()
    nova = modelo.abrir()
    assert nova != antiga
    modelo.fechar(antiga)
    assert modelo._aberto is True and modelo.carregando is False  # noqa: SLF001
    modelo.fechar(nova)
    assert modelo._aberto is False  # noqa: SLF001


def test_a_pagina_nova_nao_herda_o_detalhe_com_que_a_antiga_abriu(abrir):
    """Aberta no detalhe de um jogo e trocada por outra antes de fechar: a visão e o nível de antes voltam."""
    modelo = abrir(_jogo("imported_1", "Hades", 3600))
    modelo.escolherVisao("generos")
    antiga = modelo.abrirNoJogo("playstation_qualquer")
    assert modelo.visao == "jogos"
    modelo.abrir()
    assert (modelo.visao, modelo.periodo) == ("generos", "mes")
    modelo.fechar(antiga)
    assert modelo._aberto is True  # noqa: SLF001


def test_historico_leva_as_sessoes_do_playstation_a_vista(abrir):
    _ps(nome="Mafia")
    fim = _ts(2026, 12, 8, 23)
    dados.registrar(_CONTA, [Titulo("PPSA01234_00", "Mafia", "ps5", "", 4, None, None, 36000 + 7200)], fim)
    modelo = abrir(_jogo("a", "Mafia", 3600))
    modelo.escolherPeriodo("tudo")
    modelo.escolherVisao("jogos")
    modelo.entrar(modelo.linhas[0]["chave"])
    sessoes = [{"end": fim, "seconds": 7200, "plataforma": "ps5"}]
    assert modelo.detalhe["historicos"] == [{"gameId": "a", "nome": "Mafia", "playstation": sessoes}]
    # Na plataforma PC o detalhe é só do PC, e o histórico também.
    modelo.escolherVisao("plataformas")
    modelo.entrar("pc")
    modelo.entrar(modelo.linhas[0]["chave"])
    assert modelo.detalhe["historicos"] == [{"gameId": "a", "nome": "Mafia", "playstation": []}]


def test_jogo_so_do_playstation_nao_tem_historico(abrir):
    chave = _ps()
    modelo = abrir()
    modelo.escolherPeriodo("tudo")
    modelo.entrar(chave)
    assert modelo.detalhe["nome"] == "Elden Ring" and modelo.detalhe["historicos"] == []


def test_busca_da_mescla_ignora_acento_e_nao_troca_letra_por_numero(abrir):
    modelo = abrir(_jogo("a", "Vampyr", 60), _jogo("b", "Left 4 Dead 5", 60), _jogo("c", "Ésquilo", 60), _jogo("d", "Zelda", 60))
    buscar = lambda texto: [c["nome"] for c in modelo.candidatos(texto)["jogos"]]  # noqa: E731
    assert buscar("v") == ["Vampyr"]
    assert buscar(" esq ") == ["Ésquilo"]
    assert buscar("") == ["Ésquilo", "Left 4 Dead 5", "Vampyr", "Zelda"]


def test_busca_da_mescla_diz_quando_ha_mais_do_que_mostra(abrir):
    modelo = abrir(*[_jogo(f"j{n}", f"Jogo {n}", 60) for n in range(51)])
    achados = modelo.candidatos("")
    assert (len(achados["jogos"]), achados["haMais"]) == (50, True)
    assert modelo.candidatos("jogo 1")["haMais"] is False


def test_vezes_absurdo_nao_quebra_o_detalhe(abrir):
    chave = _ps(vezes=2**70)
    modelo = abrir()
    modelo.escolherPeriodo("tudo")
    modelo.entrar(chave)
    assert modelo.detalhe["playstation"][0]["vezes"] == "0"


def test_nome_editado_do_jogo_do_playstation_vale(abrir):
    _ps(nome="ELDEN RING™ PS5")
    modelo = abrir(Jogo({"source": "playstation", "game_id": "playstation_PPSA01234_00", "name": "Elden Ring", "executable": ""}))
    modelo.escolherPeriodo("tudo")
    assert _nomes(modelo) == ["Elden Ring"]


@pytest.mark.parametrize("acao", ["mesclar", "separar"])
def test_mescla_que_nao_grava_avisa_e_nada_muda(abrir, avisos, monkeypatch, acao):
    ps = _ps()
    modelo = abrir(_jogo("imported_1", "Hades", 60))
    modelo.escolherPeriodo("tudo")
    if acao == "separar":
        modelo.mesclar(ps, "pc:imported_1")
    antes = _nomes(modelo)
    monkeypatch.setattr(dados, "gravar_atomico", lambda *_a: (_ for _ in ()).throw(PermissionError()))
    if acao == "mesclar":
        modelo.mesclar(ps, "pc:imported_1")
    else:
        modelo.separar(ps)
    assert _nomes(modelo) == antes
    assert avisos.textos == [f"Não foi possível {acao} as versões. Tente novamente."]


@pytest.mark.parametrize(
    "conteudo, comeco",
    [("{", "Os dados do PlayStation estavam danificados"), ('{"versao": 99}', "Os dados do PlayStation foram gravados por uma versão mais recente")],
)
def test_dados_do_playstation_que_nao_abrem_sao_avisados_na_pagina(abrir, conteudo, comeco):
    (modulo.dados.shared.app_dir / "playstation.json").write_text(conteudo, encoding="utf-8")
    assert abrir(_jogo("imported_1", "Hades", 60)).avisoDosDados.startswith(comeco)


def test_dados_do_playstation_em_ordem_nao_avisam(abrir):
    _ps()
    assert abrir().avisoDosDados == ""


def test_jogo_do_pc_nunca_jogado_abre_o_historico_com_o_tempo_do_ps5(abrir):
    chave = _ps(nome="Mafia")
    modelo = abrir(_jogo("a", "Mafia", 0))
    modelo.escolherPeriodo("tudo")
    modelo.escolherVisao("jogos")
    modelo.entrar(chave)
    assert modelo.detalhe["historicos"] == []  # ainda sem tempo com data
    fim = _ts(2026, 12, 8, 23)
    dados.registrar(_CONTA, [Titulo("PPSA01234_00", "Mafia", "ps5", "", 4, None, None, 36000 + 7200)], fim)
    modelo.recarregar()
    sessoes = [{"end": fim, "seconds": 7200, "plataforma": "ps5"}]
    assert modelo.detalhe["historicos"] == [{"gameId": "a", "nome": "Mafia", "playstation": sessoes}]
    # Fora do histórico, nada muda: sem tempo, a versão do PC não aparece.
    assert [p["rotulo"] for p in modelo.detalhe["plataformas"]] == ["PS5"]
