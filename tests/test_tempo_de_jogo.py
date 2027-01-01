"""Cálculo do tempo consolidado: nomes, mesclagem, períodos de calendário, agrupamentos e hábitos."""

from dataclasses import replace
from datetime import date, datetime

from kyron.utils.tempo_de_jogo import (
    Item,
    Periodo,
    agrupar,
    ano_de,
    consolidar,
    habitos,
    intervalo,
    normalizar_nome,
)


def _epoch(*args: int) -> int:
    """Instante local, pela mesma conversão do módulo (o teste não depende do fuso da máquina)."""
    return int(datetime(*args).timestamp())


def _juntos(itens: list[Item], mesclas: dict[str, str]) -> list[list[str]]:
    return sorted(sorted(item.chave for item in jogo.itens) for jogo in consolidar(itens, mesclas))


def _item(chave: str, nome: str, plataforma: str = "pc", total: int = 0, sessoes=None, **extra) -> Item:
    return Item(
        chave=chave,
        nome=nome,
        plataforma=plataforma,
        total=total,
        sessoes=list(sessoes or []),
        vezes=extra.get("vezes"),
        genero=extra.get("genero"),
        desenvolvedora=extra.get("desenvolvedora"),
        ano=extra.get("ano"),
        status=extra.get("status", ""),
        primeira=None,
        ultima=None,
        imagem="",
        game_id=chave.split(":", 1)[1] if plataforma == "pc" else None,
        na_biblioteca=extra.get("na_biblioteca", True),
    )


def test_normalizar_tira_sufixos_pt_e_en():
    assert normalizar_nome("ELDEN RING™ Deluxe Edition") == normalizar_nome("Elden Ring") == "elden ring"
    assert normalizar_nome("Death Stranding - Director's Cut") == "death stranding"
    assert normalizar_nome("Final Fantasy VII Remake – Edição Definitiva") == "final fantasy 7 remake"
    assert normalizar_nome("Ghost of Tsushima PS4 & PS5") == "ghost of tsushima"
    assert normalizar_nome("The Witcher 3: Wild Hunt — Game of the Year Edition") == "the witcher 3 wild hunt"
    assert normalizar_nome("Pokémon®") == "pokemon"
    assert normalizar_nome("Tom Clancy’s The Division®2") == normalizar_nome("Tom Clancy's The Division 2")
    assert normalizar_nome("PAC-MAN™'s World") == normalizar_nome("PAC-MAN's World")
    # Só sufixo: não esvazia o nome.
    assert normalizar_nome("Deluxe Edition") == "deluxe edition"


def test_normalizar_iguala_e_comercial_romanos_e_extenso():
    assert normalizar_nome("Ratchet & Clank") == normalizar_nome("Ratchet and Clank")
    assert normalizar_nome("FINAL FANTASY VII") == normalizar_nome("Final Fantasy 7") != normalizar_nome("Final Fantasy")
    assert normalizar_nome("The Last of Us Part I") == normalizar_nome("The Last of Us Part 1")
    assert normalizar_nome("It Takes Two") == normalizar_nome("It Takes 2")
    assert normalizar_nome("Metro 2033 Redux") == normalizar_nome("Metro 2033")


def test_x_isolado_e_letra_e_nao_dez():
    for x, dez in (("Mega Man X", "Mega Man 10"), ("Mega Man X Deluxe Edition", "Mega Man 10"), ("Mega Man X 2", "Mega Man 10 2")):
        assert normalizar_nome(x) != normalizar_nome(dez)
    assert normalizar_nome("FINAL FANTASY X") == normalizar_nome("Final Fantasy X Remastered")
    assert normalizar_nome("Final Fantasy XII") == normalizar_nome("Final Fantasy 12")
    itens = [_item("pc:1", "Mega Man X"), _item("ps:c:A", "Mega Man 10", "ps4"), _item("ps:c:B", "MEGA MAN X", "ps4")]
    assert sorted(_juntos(itens, {})) == [["pc:1", "ps:c:B"], ["ps:c:A"]]


def test_numero_igual_junta_as_plataformas_mas_nunca_dois_do_pc():
    itens = [
        _item("pc:1", "Final Fantasy VII"),
        _item("pc:2", "Final Fantasy 7"),
        _item("ps:c:A", "FINAL FANTASY 7", "ps5"),
        _item("ps:c:B", "FINAL FANTASY VIII", "ps4"),
    ]
    assert sorted(_juntos(itens, {})) == [["pc:1", "ps:c:A"], ["pc:2"], ["ps:c:B"]]


def test_consolidar_junta_pc_ps4_ps5():
    jogos = consolidar(
        [
            _item("ps:c:CUSA1", "ELDEN RING PS4", "ps4", 100),
            _item("pc:1", "Elden Ring", "pc", 300),
            _item("ps:c:PPSA1", "ELDEN RING™ PS5", "ps5", 200),
            _item("pc:2", "Hades", "pc", 50),
        ],
        {},
    )
    por_nome = {jogo.nome: jogo for jogo in jogos}
    assert set(por_nome) == {"Elden Ring", "Hades"}
    assert por_nome["Elden Ring"].segundos_em(None) == 600
    assert len(por_nome["Elden Ring"].itens) == 3
    # Sem o PC, o nome é o do PS5.
    so_ps = consolidar([_item("ps:c:A", "Jogo X (PS4)", "ps4", 1), _item("ps:c:B", "Jogo X", "ps5", 1)], {})
    assert [jogo.nome for jogo in so_ps] == ["Jogo X"]


def test_mescla_manual_vence():
    itens = [_item("pc:1", "Persona 5 Royal", "pc", 10), _item("ps:c:P5", "P5R", "ps5", 20)]
    assert len(consolidar(itens, {})) == 2
    jogos = consolidar(itens, {"ps:c:P5": "pc:1"})
    assert len(jogos) == 1
    assert jogos[0].nome == "Persona 5 Royal"
    assert jogos[0].segundos_em(None) == 30
    # Alvo que não existe mais: vale a regra automática.
    assert len(consolidar(itens, {"ps:c:P5": "pc:99"})) == 2


def test_o_nome_nunca_junta_dois_jogos_do_pc():
    """O original e a Definitive Edition são dois jogos: cada um tem o seu tempo e o seu histórico."""
    original, definitiva = _item("pc:2", "Mafia", total=1), _item("pc:1", "Mafia: Definitive Edition", total=2)
    ps5, ps4 = _item("ps:c:M5", "Mafia", "ps5"), _item("ps:c:M4", "Mafia", "ps4")
    assert _juntos([original, definitiva], {}) == [["pc:1"], ["pc:2"]]
    # As do PlayStation ficam todas com o primeiro da biblioteca, em qualquer ordem de leitura.
    for itens in ([original, ps5, definitiva, ps4], [ps4, definitiva, ps5, original]):
        assert _juntos(itens, {}) == [["pc:1", "ps:c:M4", "ps:c:M5"], ["pc:2"]]
    definitiva.na_biblioteca = False
    assert _juntos([ps5, definitiva, original], {}) == [["pc:1"], ["pc:2", "ps:c:M5"]]


def test_mescla_manual_de_dois_jogos_do_pc():
    itens = [_item("pc:1", "Mafia"), _item("pc:2", "Mafia: Definitive Edition"), _item("ps:c:M", "Mafia", "ps5")]
    assert _juntos(itens, {"pc:2": "pc:1"}) == [["pc:1", "pc:2", "ps:c:M"]]
    # Mesclada à mão com um deles, a do PlayStation fica com esse.
    assert _juntos(itens, {"ps:c:M": "pc:2"}) == [["pc:1"], ["pc:2", "ps:c:M"]]
    # Se ele saiu da biblioteca e outro de mesmo nome está nela, passa ao outro.
    itens[1].na_biblioteca = False
    assert _juntos(itens, {"ps:c:M": "pc:2"}) == [["pc:1", "ps:c:M"], ["pc:2"]]
    itens[0].na_biblioteca = False
    assert _juntos(itens, {"ps:c:M": "pc:2"}) == [["pc:1"], ["pc:2", "ps:c:M"]]


def test_separar_manual():
    itens = [_item("pc:1", "Elden Ring", "pc", 10), _item("ps:c:E", "ELDEN RING", "ps5", 20)]
    jogos = consolidar(itens, {"ps:c:E": "solo"})
    assert sorted(jogo.segundos_em(None) for jogo in jogos) == [10, 20]


def test_sem_data_nunca_negativo():
    agora = _epoch(2026, 12, 7, 12)
    # Sessões somam mais que o total (relógio, restauração): o tempo sem data é zero, não negativo.
    pc = _item("pc:1", "A", "pc", 100, [(agora, 300)])
    assert pc.sem_data == 0
    assert _item("ps:c:A", "A", "ps5", 500, [(agora, 200)]).sem_data == 300


def test_intervalo_semana_comeca_segunda_e_domingo():
    quarta = date(2026, 12, 9)
    assert intervalo(Periodo("semana"), quarta, 1) == (_epoch(2026, 12, 7), _epoch(2026, 12, 14))
    assert intervalo(Periodo("semana"), quarta, 7) == (_epoch(2026, 12, 6), _epoch(2026, 12, 13))
    domingo = date(2026, 12, 13)
    assert intervalo(Periodo("semana"), domingo, 1) == (_epoch(2026, 12, 7), _epoch(2026, 12, 14))
    assert intervalo(Periodo("semana"), domingo, 7) == (_epoch(2026, 12, 13), _epoch(2026, 12, 20))
    assert intervalo(Periodo("semana", -1), quarta, 1) == (_epoch(2026, 11, 30), _epoch(2026, 12, 7))
    assert intervalo(Periodo("tudo"), quarta, 1) is None


def test_intervalo_mes_e_ano_com_deslocamento():
    hoje = date(2026, 12, 7)
    assert intervalo(Periodo("mes"), hoje, 1) == (_epoch(2026, 12, 1), _epoch(2027, 1, 1))
    assert intervalo(Periodo("mes", -1), hoje, 1) == (_epoch(2026, 11, 1), _epoch(2026, 12, 1))
    assert intervalo(Periodo("mes", -1), date(2026, 1, 15), 1) == (_epoch(2025, 12, 1), _epoch(2026, 1, 1))
    assert intervalo(Periodo("ano"), hoje, 1) == (_epoch(2026, 1, 1), _epoch(2027, 1, 1))
    assert intervalo(Periodo("ano", -1), hoje, 1) == (_epoch(2025, 1, 1), _epoch(2026, 1, 1))


def test_sessao_na_virada_conta_no_fim():
    # Começou domingo 23h, acabou segunda 1h: conta na semana (e no mês) de segunda.
    fim = _epoch(2026, 12, 7, 1)
    jogo = consolidar([_item("pc:1", "A", "pc", 7200, [(fim, 7200)])], {})[0]
    segunda = date(2026, 12, 7)
    assert jogo.segundos_em(intervalo(Periodo("semana"), segunda, 1)) == 7200
    assert jogo.segundos_em(intervalo(Periodo("semana", -1), segunda, 1)) == 0
    assert len(jogo.sessoes_em(intervalo(Periodo("semana"), segunda, 1))) == 1
    # Virada de mês: 30/11 23h → 01/12 1h conta em dezembro.
    fim_mes = _epoch(2026, 12, 1, 1)
    jogo = consolidar([_item("pc:1", "A", "pc", 7200, [(fim_mes, 7200)])], {})[0]
    assert jogo.segundos_em(intervalo(Periodo("mes"), segunda, 1)) == 7200
    assert jogo.segundos_em(intervalo(Periodo("mes", -1), segunda, 1)) == 0
    assert jogo.segundos_em(None) == 7200


def test_agrupar_plataformas_divide_mesclado():
    agora = _epoch(2026, 12, 7, 12)
    jogos = consolidar(
        [
            _item("pc:1", "Elden Ring", "pc", 300, [(agora, 100)]),
            _item("ps:c:E", "ELDEN RING", "ps5", 200, [(agora, 50)]),
            _item("pc:2", "Hades", "pc", 0),
        ],
        {},
    )
    grupos = agrupar(jogos, "plataformas", None)
    assert [(g.chave, g.segundos) for g in grupos] == [("pc", 300), ("ps5", 200)]
    assert [len(g.jogos) for g in grupos] == [1, 1]
    semana = intervalo(Periodo("semana"), date(2026, 12, 7), 1)
    grupos = agrupar(jogos, "plataformas", semana)
    assert [(g.chave, g.segundos) for g in grupos] == [("pc", 100), ("ps5", 50)]
    # Visão Jogos: uma linha só, com o tempo somado; Hades (0 s) some.
    assert [(g.segundos, len(g.jogos)) for g in agrupar(jogos, "jogos", None)] == [(500, 1)]


def test_agrupar_sem_genero_vira_chave_vazia():
    jogos = consolidar(
        [
            _item("pc:1", "A", "pc", 30, genero="RPG", ano=2019, status="beaten"),
            _item("ps:c:B", "B", "ps5", 20),
            _item("pc:3", "C", "pc", 10, genero="RPG"),
            # Mesclado: os metadados do PC vencem os do PlayStation.
            _item("pc:4", "D", "pc", 5, genero="Ação"),
            _item("ps:c:D", "D", "ps4", 1, genero="Outro"),
        ],
        {},
    )
    assert [(g.chave, g.segundos) for g in agrupar(jogos, "generos", None)] == [("RPG", 40), ("", 20), ("Ação", 6)]
    assert [g.chave for g in agrupar(jogos, "lancamento", None)] == ["", "2019"]
    assert [g.chave for g in agrupar(jogos, "status", None)] == ["", "beaten"]
    assert [g.chave for g in agrupar(jogos, "desenvolvedoras", None)] == [""]
    resumo = agrupar(jogos, "resumo", None)
    assert [(g.segundos, len(g.jogos)) for g in resumo] == [(66, 4)]


def test_habitos_reparte_por_hora():
    itens = [
        # Domingo 23h → segunda 1h.
        _item("pc:1", "A", "pc", 9900, [(_epoch(2026, 12, 7, 1), 7200), (_epoch(2026, 12, 7, 11, 15), 2700)]),
        # PlayStation fica fora (a PSN não informa horários).
        _item("ps:c:A", "B", "ps5", 999, [(_epoch(2026, 12, 7, 11), 999)]),
    ]
    jogos = consolidar(itens, {})
    grade = habitos(jogos, None, 1)
    assert len(grade) == 7 and all(len(linha) == 24 for linha in grade)
    assert grade[6][23] == 3600  # domingo
    assert grade[0][0] == 3600  # segunda
    assert grade[0][10] == 1800 and grade[0][11] == 900
    assert sum(map(sum, grade)) == 9900
    # Semana começando no domingo: domingo é a linha 0.
    assert habitos(jogos, None, 7)[0][23] == 3600
    # Só as sessões que terminam no intervalo.
    semana_anterior = intervalo(Periodo("semana", -1), date(2026, 12, 7), 1)
    assert sum(map(sum, habitos(jogos, semana_anterior, 1))) == 0


def test_nome_vazio_nao_mescla_sozinho():
    itens = [_item("pc:1", "™", "pc", 10), _item("ps:c:X", "...", "ps5", 20)]
    assert normalizar_nome("™") == normalizar_nome("...") == ""
    assert len(consolidar(itens, {})) == 2
    # Mescla manual continua valendo.
    assert len(consolidar(itens, {"ps:c:X": "pc:1"})) == 1


def test_habitos_recorta_ao_intervalo_e_limita_sessao_longa():
    fim = _epoch(2026, 12, 7, 2)  # segunda 2h
    jogos = consolidar([_item("pc:1", "A", "pc", 0, [(fim, 40 * 365 * 86400)])], {})
    semana = intervalo(Periodo("semana"), date(2026, 12, 7), 1)
    grade = habitos(jogos, semana, 1)
    # Só as duas horas de segunda dentro da semana; o domingo (antes do início) fica fora.
    assert grade[0][0] == grade[0][1] == 3600
    assert sum(map(sum, grade)) == 7200
    # Sem intervalo, o teto de 24 h por sessão.
    assert sum(map(sum, habitos(jogos, None, 1))) == 86400


def test_mescla_manual_transitiva():
    itens = [_item("pc:1", "A", "pc", 1), _item("ps:c:B", "B", "ps5", 1), _item("ps:c:C", "C", "ps4", 1)]
    jogos = consolidar(itens, {"pc:1": "ps:c:B", "ps:c:C": "pc:1"})
    assert len(jogos) == 1 and jogos[0].segundos_em(None) == 3 and jogos[0].nome == "A"


def test_solo_em_destino_de_mescla_manual():
    itens = [
        _item("pc:1", "Elden Ring", "pc", 1),
        _item("ps:c:E", "ELDEN RING", "ps5", 1),
        _item("ps:c:O", "Outro", "ps4", 1),
    ]
    # O destino separado do nome igual continua recebendo quem foi mesclado a ele à mão.
    jogos = consolidar(itens, {"ps:c:E": "solo", "ps:c:O": "ps:c:E"})
    assert sorted(sorted(item.chave for item in jogo.itens) for jogo in jogos) == [["pc:1"], ["ps:c:E", "ps:c:O"]]


def test_ano_de_uma_data_em_qualquer_formato():
    assert ano_de("12 Mar, 2019") == 2019
    assert ano_de("2022-02-25") == 2022
    assert ano_de("") is None
    assert ano_de(None) is None
    assert ano_de("12345") is None


def test_o_nome_editado_junta_mas_nunca_desfaz_a_juncao_do_original():
    hades, outro = _item("pc:1", "Hades"), _item("pc:0", "Meu Hades")
    editado = replace(_item("ps:c:H5", "Meu Hades", "ps5"), nome_original="HADES™")
    for itens in ([hades, outro, editado], [editado, outro, hades]):
        assert sorted(_juntos(itens, {})) == [["pc:0"], ["pc:1", "ps:c:H5"]]
    # Sem jogo do PC pelo nome original, vale o editado, e as versões já juntas vão com ele.
    ps4 = _item("ps:c:H4", "Hades", "ps4")
    for itens in ([outro, editado, ps4], [ps4, editado, outro]):
        assert _juntos(itens, {}) == [["pc:0", "ps:c:H4", "ps:c:H5"]]
    assert sorted(_juntos([outro, editado], {"ps:c:H5": "solo"})) == [["pc:0"], ["ps:c:H5"]]


def test_a_versao_do_ps_fica_com_o_relancamento_do_mesmo_nome():
    """Dois jogos no PC: o sufixo de um relançamento não leva a versão do PlayStation para o outro."""
    itens = [_item("pc:1", "Skyrim"), _item("pc:2", "Skyrim Special Edition"), _item("ps:c:S", "Skyrim Special Edition PS4", "ps4")]
    assert sorted(_juntos(itens, {})) == [["pc:1"], ["pc:2", "ps:c:S"]]
    itens[1].na_biblioteca = False
    assert sorted(_juntos(itens, {})) == [["pc:1", "ps:c:S"], ["pc:2"]]


def test_normalizar_nao_depende_do_e():
    assert normalizar_nome("Ratchet & Clank") == normalizar_nome("Ratchet Clank")
    assert normalizar_nome("Hades PS5 & PS4") == "hades"
