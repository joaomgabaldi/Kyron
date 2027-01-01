"""O cliente da PSN: NPSSO colado, durações, títulos fora do formato, paginação e log sem segredos."""

import json
from pathlib import Path

import pytest
import requests

from kyron import idioma
from kyron.playstation import api
from kyron.utils import download
from tests.apoio_xbox import Resposta, rede_falsa

_DADOS = Path(__file__).parent / "dados" / "psn"
_NPSSO = "N" * 64


def _pagina(nome):
    return json.loads((_DADOS / nome).read_text(encoding="utf-8"))


def _bruto(**mudancas):
    bruto = dict(_pagina("titulos_pagina1.json")["titles"][0])
    bruto.update(mudancas)
    return {chave: valor for chave, valor in bruto.items() if valor is not None}


def _redirecionar(local):
    resposta = Resposta(302)
    resposta.headers = {"Location": local}
    return resposta


def _tokens(acesso="ACESSO-SECRETO", renovacao="RENOVACAO-SECRETA"):
    return Resposta(200, {
        "access_token": acesso, "token_type": "bearer", "expires_in": 3599,
        "refresh_token": renovacao, "refresh_token_expires_in": 5183999, "scope": "psn:mobile.v2.core psn:clientapp",
    })


def test_duracao_iso():
    assert api.duracao_iso("PT228H56M33S") == 824193
    assert api.duracao_iso("PT45M") == 2700
    assert api.duracao_iso("P1DT2H") == 93600
    assert api.duracao_iso("PT1.5S") == 1
    for ruim in ("lixo", "", "P", "PT", "PT-5M", "PT5M\n", "P1D2H", "PT" + "9" * 30 + "H"):
        with pytest.raises(ValueError):
            api.duracao_iso(ruim)


def test_extrair_npsso_json_e_puro():
    assert api.extrair_npsso(_NPSSO) == _NPSSO
    assert api.extrair_npsso(f'  "{_NPSSO}"\n') == _NPSSO
    assert api.extrair_npsso(json.dumps({"npsso": _NPSSO})) == _NPSSO
    assert api.extrair_npsso(json.dumps({"npsso": _NPSSO, "outro": 1}, indent=2)) == _NPSSO


@pytest.mark.parametrize(
    "texto",
    [
        "", "   ", None, 123, '{"npsso": ""}', '{"npsso": 5}', '{"outro": "x"}', "{quebrado",
        "abc def", _NPSSO + "\r\nX-Injetado: 1", json.dumps({"npsso": _NPSSO + "\r\nX: 1"}),
        pytest.param("a" * 70_000, id="texto-enorme"),
    ],
)
def test_extrair_npsso_recusa_vazio_e_gigante(texto):
    assert api.extrair_npsso(texto) is None


def test_ler_titulo_valido():
    titulo = api.ler_titulo(_pagina("titulos_pagina1.json")["titles"][0])
    assert titulo == api.Titulo(
        title_id="PPSA01284_00",
        nome="Jogo de Exemplo",
        plataforma="ps5",
        imagem="https://image.api.playstation.com/exemplo/ps5-pt.png",
        vezes=42,
        primeira=1619870400,
        ultima=1796073330,
        segundos=824193,
    )
    outro = api.ler_titulo(_pagina("titulos_pagina1.json")["titles"][1])
    assert (outro.plataforma, outro.nome, outro.segundos) == ("ps4", "Outro Jogo", 2700)


@pytest.mark.parametrize(
    "mudancas",
    [
        {"titleId": None},
        {"titleId": 123},
        {"titleId": ""},
        {"titleId": "../../x"},
        {"playDuration": "lixo"},
        {"playDuration": None},
        {"playDuration": 3600},
        {"category": "ps3_game"},
        {"category": None},
        {"name": None, "localizedName": None},
        {"name": "", "localizedName": "   "},
    ],
)
def test_ler_titulo_invalido_vira_none(mudancas):
    assert api.ler_titulo(_bruto(**mudancas)) is None


@pytest.mark.parametrize("bruto", [None, [], "x", 5])
def test_ler_titulo_nao_dicionario_vira_none(bruto):
    assert api.ler_titulo(bruto) is None


def test_campos_opcionais_ruins_nao_descartam_o_titulo():
    titulo = api.ler_titulo(_bruto(playCount="muitas", firstPlayedDateTime="ontem", lastPlayedDateTime=None))
    assert (titulo.vezes, titulo.primeira, titulo.ultima) == (0, None, None)
    assert api.ler_titulo(_bruto(playCount=True)).vezes == 0
    assert api.ler_titulo(_bruto(playCount=-3)).vezes == 0


@pytest.mark.parametrize("data", ["0001-01-01T00:00:00Z", "1960-01-01T00:00:00Z", "3000-01-01T00:00:00Z", "9999-12-31T00:00:00Z"])
def test_data_fora_do_calendario_vira_none(data):
    """O Windows não converte essas datas, e a página do jogo não abriria."""
    titulo = api.ler_titulo(_bruto(firstPlayedDateTime=data, lastPlayedDateTime=data))
    assert (titulo.primeira, titulo.ultima) == (None, None)


def test_nome_truncado_e_imagem_http_descartada():
    titulo = api.ler_titulo(_bruto(
        localizedName="x" * 10_000,
        localizedImageUrl="http://image.api.playstation.com/a.png",
        imageUrl="javascript:alert(1)",
    ))
    assert titulo.nome == "x" * 300
    assert titulo.imagem == ""
    # Sem `localizedName`/`localizedImageUrl`, vale o `name`/`imageUrl`.
    titulo = api.ler_titulo(_bruto(localizedName=None, localizedImageUrl=None))
    assert (titulo.nome, titulo.imagem) == ("Example Game", "https://image.api.playstation.com/exemplo/ps5.png")


@pytest.mark.parametrize(
    "url",
    ["https://a.b/" + "x" * 2048, "https://a.b/c d.png", "https://a.b/c\n.png", "https://a.b/c\x00.png", "https://a.b/‮.png"],
)
def test_imagem_longa_ou_com_espaco_vira_vazia(url):
    titulo = api.ler_titulo(_bruto(localizedImageUrl=url, imageUrl=url))
    assert titulo is not None and titulo.imagem == ""


def test_nome_sem_controle_nem_bidi_antes_do_teto():
    titulo = api.ler_titulo(_bruto(localizedName="Jo‮go\x00 de​\n Exemplo" + "‏" * 500 + "x" * 400))
    assert titulo.nome == "Jogo de Exemplo" + "x" * 285
    assert api.ler_titulo(_bruto(localizedName="‮\x07", name="​")) is None


def test_localizado_vence_e_cai_no_original():
    titulo = api.ler_titulo(_bruto())
    assert (titulo.nome, titulo.imagem) == ("Jogo de Exemplo", "https://image.api.playstation.com/exemplo/ps5-pt.png")
    titulo = api.ler_titulo(_bruto(localizedName="​", localizedImageUrl="http://x/a.png"))
    assert (titulo.nome, titulo.imagem) == ("Example Game", "https://image.api.playstation.com/exemplo/ps5.png")


def test_tokens_repr_mascarado():
    tokens = api.Tokens("ACESSO-SECRETO", "RENOVACAO-SECRETA", 1.0, 2.0)
    for texto in (repr(tokens), str(tokens), f"{tokens}", repr([tokens])):
        assert "ACESSO-SECRETO" not in texto and "RENOVACAO-SECRETA" not in texto
    assert tokens.acesso == "ACESSO-SECRETO" and tokens[1] == "RENOVACAO-SECRETA" and isinstance(tokens, tuple)


def test_duracao_acima_de_cem_anos():
    assert api.duracao_iso("P36500D") == 36500 * 86400
    for ruim in ("P36501D", "PT876001H", "PT999999999H"):
        with pytest.raises(ValueError):
            api.duracao_iso(ruim)
    assert api.ler_titulo(_bruto(playDuration="PT999999999H")) is None


def test_online_id_sem_controle(monkeypatch):
    rede_falsa(monkeypatch, download, {
        api.PERFIL: [Resposta(200, {"profile": {"accountId": "1", "onlineId": "Jog‮ador\n"}}),
                     Resposta(200, {"profile": {"accountId": "1", "onlineId": "​\x00"}})],
    }, nome="request_capped")
    assert api.id_e_nome("ACESSO") == ("1", "Jogador")
    with pytest.raises(ValueError):
        api.id_e_nome("ACESSO")


@pytest.mark.parametrize("lingua", ["pt-BR", "en"])
def test_listar_titulos_pagina_ate_o_fim(monkeypatch, lingua):
    monkeypatch.setattr(idioma, "_atual", lingua)
    primeira = _pagina("titulos_pagina1.json")
    primeira["titles"].append({"titleId": "SEM-NADA"})  # ignorado, a página continua
    chamadas = rede_falsa(monkeypatch, download, {
        api.TITULOS: [Resposta(200, primeira), Resposta(200, _pagina("titulos_pagina2.json"))],
    }, nome="request_capped")
    titulos = api.listar_titulos("ACESSO")
    assert [t.title_id for t in titulos] == ["PPSA01284_00", "CUSA00001_00", "CUSA00002_00"]
    assert [kw["params"]["offset"] for _, kw in chamadas] == [0, 2]
    for _, kw in chamadas:
        assert kw["timeout"] == 15
        assert kw["headers"]["Authorization"] == "Bearer ACESSO"
        assert kw["headers"]["Accept-Language"] == idioma.para_loja("playstation")
    assert idioma.para_loja("playstation") == ("pt-BR" if lingua == "pt-BR" else "en-US")


def test_listar_titulos_para_no_teto_de_paginas(monkeypatch):
    def sem_fim(_metodo, _url, **kwargs):
        offset = kwargs["params"]["offset"]
        return Resposta(200, {"titles": [], "nextOffset": offset + 200})

    contagem = []
    monkeypatch.setattr(download, "request_capped", lambda *a, **k: contagem.append(1) or sem_fim(*a, **k))
    # Cortada, a lista não vale como inteira: um título novo perderia a data do primeiro dia.
    with pytest.raises(ValueError):
        api.listar_titulos("ACESSO")
    assert len(contagem) == 50


@pytest.mark.parametrize("ruim", ["200", 200.0, True, [], {}])
def test_proxima_pagina_fora_do_formato_nao_e_o_fim_da_lista(monkeypatch, ruim):
    pagina = {**_pagina("titulos_pagina1.json"), "nextOffset": ruim}
    rede_falsa(monkeypatch, download, {api.TITULOS: [Resposta(200, pagina)]}, nome="request_capped")
    with pytest.raises(ValueError):
        api.listar_titulos("ACESSO")


def test_vezes_aberto_absurdo_vale_zero():
    assert api.ler_titulo(_bruto(playCount=2**70)).vezes == 0


@pytest.mark.parametrize("ruim", [None, {}, {"titles": None}, []])
def test_pagina_ruim_no_meio_nao_e_o_fim_da_lista(monkeypatch, ruim):
    """Aceita, os títulos que faltaram entrariam na sincronização seguinte como tempo jogado hoje."""
    primeira = {**_pagina("titulos_pagina1.json"), "nextOffset": 200}
    rede_falsa(monkeypatch, download, {api.TITULOS: [Resposta(200, primeira), Resposta(200, ruim)]}, nome="request_capped")
    with pytest.raises(ValueError):
        api.listar_titulos("ACESSO")


def test_conta_sem_jogos_e_uma_lista_vazia(monkeypatch):
    rede_falsa(monkeypatch, download, {api.TITULOS: [Resposta(200, {"titles": []})]}, nome="request_capped")
    assert api.listar_titulos("ACESSO") == []


def test_listar_titulos_offset_que_nao_avanca_para(monkeypatch):
    pagina = _pagina("titulos_pagina1.json")
    pagina["nextOffset"] = 0
    chamadas = rede_falsa(monkeypatch, download, {api.TITULOS: [Resposta(200, pagina)]}, nome="request_capped")
    assert len(api.listar_titulos("ACESSO")) == 2
    assert len(chamadas) == 1


def test_codigo_do_npsso_le_o_location(monkeypatch):
    chamadas = rede_falsa(monkeypatch, download, {
        api.AUTORIZAR: [_redirecionar("com.scee.psxandroid.scecompcall://redirect/?code=v3.ABCDEF&cid=x")],
    }, nome="request_capped")
    assert api.codigo_do_npsso(_NPSSO) == "v3.ABCDEF"
    _, kw = chamadas[0]
    assert kw["allow_redirects"] is False
    assert kw["cookies"] == {"npsso": _NPSSO}
    assert kw["params"]["client_id"] == api.CLIENT_ID


@pytest.mark.parametrize(
    "resposta",
    [
        _redirecionar("com.scee.psxandroid.scecompcall://redirect/?error=login_required&error_code=4165"),
        _redirecionar("com.scee.psxandroid.scecompcall://redirect/"),
        Resposta(200, {}),
        Resposta(400, {"error": "invalid_request", "error_code": 4004}),
    ],
)
def test_codigo_do_npsso_recusado(monkeypatch, resposta):
    rede_falsa(monkeypatch, download, {api.AUTORIZAR: [resposta]}, nome="request_capped")
    with pytest.raises(api.NpssoRecusado):
        api.codigo_do_npsso(_NPSSO)


def test_tokens_do_codigo_e_renovar(monkeypatch):
    chamadas = rede_falsa(monkeypatch, download, {api.TOKEN: [_tokens(), _tokens("A2", "R2")]}, nome="request_capped")
    monkeypatch.setattr("time.time", lambda: 1000.0)
    assert api.tokens_do_codigo("v3.ABC") == api.Tokens("ACESSO-SECRETO", "RENOVACAO-SECRETA", 4599.0, 5184999.0)
    assert api.renovar("RENOVACAO-SECRETA").acesso == "A2"
    (_, primeiro), (_, segundo) = chamadas
    assert primeiro["data"]["grant_type"] == "authorization_code" and primeiro["data"]["code"] == "v3.ABC"
    assert segundo["data"]["grant_type"] == "refresh_token"
    assert primeiro["headers"]["Authorization"] == api._BASICO


@pytest.mark.parametrize(
    "corpo",
    [{"access_token": "A"}, {"access_token": 1, "refresh_token": "R", "expires_in": 1, "refresh_token_expires_in": 1},
     {"access_token": "A", "expires_in": 1}, None],
)
def test_token_fora_do_formato(monkeypatch, corpo):
    rede_falsa(monkeypatch, download, {api.TOKEN: [Resposta(200, corpo)]}, nome="request_capped")
    with pytest.raises(ValueError):
        api.tokens_do_codigo("v3.ABC")


def test_codigo_recusado_no_token(monkeypatch):
    rede_falsa(monkeypatch, download, {api.TOKEN: [Resposta(400, {"error": "invalid_grant", "error_code": 4159})]},
               nome="request_capped")
    with pytest.raises(api.NpssoRecusado):
        api.tokens_do_codigo("v3.ABC")


def test_id_e_nome(monkeypatch):
    rede_falsa(monkeypatch, download, {
        api.PERFIL: [Resposta(200, {"profile": {"accountId": "1234567890123456789", "onlineId": "Jogador_1"}})],
    }, nome="request_capped")
    assert api.id_e_nome("ACESSO") == ("1234567890123456789", "Jogador_1")


@pytest.mark.parametrize(
    "corpo",
    [{}, {"profile": {"onlineId": "J"}}, {"profile": {"accountId": "../x", "onlineId": "J"}},
     {"profile": {"accountId": 5, "onlineId": "J"}}, {"profile": {"accountId": "1", "onlineId": ""}}],
)
def test_id_e_nome_fora_do_formato(monkeypatch, corpo):
    rede_falsa(monkeypatch, download, {api.PERFIL: [Resposta(200, corpo)]}, nome="request_capped")
    with pytest.raises(ValueError):
        api.id_e_nome("ACESSO")


def test_log_sem_segredos(monkeypatch, caplog):
    caplog.set_level("DEBUG")
    rede_falsa(monkeypatch, download, {
        api.TOKEN: [Resposta(401, {"error": "invalid_grant", "error_code": 4159, "error_description": "CORPO-SECRETO"})],
        api.TITULOS: [Resposta(401, {"error": {"code": 2240526, "message": "CORPO-SECRETO"}})],
        api.AUTORIZAR: [_redirecionar("x://r/?error=login_required%0Alinha-falsa&error_code=4165")],
    }, nome="request_capped")
    with pytest.raises(api.RenovacaoRecusada):
        api.renovar("RENOVACAO-SECRETA")
    with pytest.raises(requests.HTTPError):
        api.listar_titulos("ACESSO-SECRETO")
    with pytest.raises(api.NpssoRecusado):
        api.codigo_do_npsso(_NPSSO)
    with pytest.raises(requests.ConnectionError):
        api.id_e_nome("ACESSO-SECRETO")
    for segredo in ("RENOVACAO-SECRETA", "ACESSO-SECRETO", "CORPO-SECRETO", _NPSSO, "Basic", "\nlinha-falsa"):
        assert segredo not in caplog.text
    # O que o log diz: endpoint, status e o código da Sony.
    assert "token" in caplog.text and "401" in caplog.text and "4159" in caplog.text
    assert "2240526" in caplog.text and "ConnectionError" in caplog.text and "4165" in caplog.text


@pytest.mark.parametrize("status", [429, 500, 503])
def test_sony_fora_do_ar_no_login_nao_recusa_o_npsso(monkeypatch, status):
    rede_falsa(monkeypatch, download, {api.AUTORIZAR: [Resposta(status, {})]}, nome="request_capped")
    with pytest.raises(requests.HTTPError):
        api.codigo_do_npsso(_NPSSO)


@pytest.mark.parametrize("status", [400, 401])
def test_recusa_que_nao_e_da_chave_e_falha_temporaria(monkeypatch, status):
    corpo = {"error": "temporarily_unavailable", "error_code": 20}
    rede_falsa(monkeypatch, download, {api.TOKEN: [Resposta(status, corpo), Resposta(status, ["x"])]}, nome="request_capped")
    for _vez in range(2):
        with pytest.raises(requests.HTTPError):
            api.renovar("R1")


def test_resposta_sem_validade_nao_perde_a_chave_nova(monkeypatch):
    corpo = {"access_token": "A", "refresh_token": "R2", "expires_in": "3600"}
    rede_falsa(monkeypatch, download, {api.TOKEN: [Resposta(200, corpo)]}, nome="request_capped")
    monkeypatch.setattr("time.time", lambda: 1000.0)
    assert api.renovar("R1") == api.Tokens("A", "R2", 4600.0, 1000.0 + 60 * 86400)
