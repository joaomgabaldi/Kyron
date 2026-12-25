"""Conquistas no idioma ativo: parâmetros de cada loja e caches separados por idioma."""

import contextlib

import pytest

from kyron import idioma, shared
from kyron.conquistas import catalogo
from kyron.conquistas.catalogo import Catalogo, ConquistaInfo
from kyron.conquistas.ea import api as ea
from kyron.conquistas.epic import api as epic
from kyron.conquistas.xbox import api as xbox
from tests.apoio_xbox import Resposta
from tests.test_conquistas_catalogo import SCHEMA, _pedidos


@pytest.fixture(params=["pt-BR", "en"])
def lingua(request, monkeypatch):
    monkeypatch.setattr(idioma, "_atual", request.param)
    return request.param


def _par(lingua, pt, en):
    return pt if lingua == "pt-BR" else en


def _cat(titulo):
    return Catalogo((ConquistaInfo("A", titulo, "", "", "", False),), 1, False)


def test_tabela_das_lojas(lingua):
    esperado = {
        "steam": ("brazilian", "english"),
        "ea": ("pt-BR", "en-US"),
        "ea_lang": ("pt_BR", "en_US"),
        "epic": ("pt-BR", "en-US"),
        "xbox": ("pt-BR, pt;q=0.9, en-US;q=0.8", "en-US, en;q=0.9"),
        "playstation": ("pt-BR", "en-US"),
    }
    for loja, (pt, en) in esperado.items():
        assert idioma.para_loja(loja) == _par(lingua, pt, en)
    assert idioma.preferidos_ubisoft() == _par(lingua, ("pt-br", "en-us"), ("en-us",))
    assert idioma.preferidos_steam() == _par(lingua, ("brazilian", "portuguese", "english"), ("english",))


def test_no_idioma(lingua):
    assert catalogo._no_idioma({"brazilian": "A", "english": "B"}) == _par(lingua, "A", "B")
    # Sem o idioma pedido, qualquer texto disponível ainda serve.
    assert catalogo._no_idioma({"french": "C"}) == "C"


def test_steam_pede_o_schema_no_idioma(lingua, monkeypatch, schema):
    schema.set_string("conquistas-chave-steam", "abc")
    urls = []

    def pedir(url):
        urls.append(url)
        return SCHEMA if "GetSchemaForGame" in url else {}

    monkeypatch.setattr(catalogo, "_pedir", pedir)
    catalogo.renovar("570", "", agora=10)
    assert f"&l={_par(lingua, 'brazilian', 'english')}" in urls[0]


def test_epic_xbox_e_ea_enviam_o_idioma(lingua, monkeypatch):
    pedidos = []
    monkeypatch.setattr(epic, "_consulta", lambda _op, variaveis: pedidos.append(variaveis) or None)
    epic._catalogo("ns1")
    assert pedidos[0]["locale"] == _par(lingua, "pt-BR", "en-US")

    monkeypatch.setattr(ea, "_psd_da_conta", lambda: "PSD")
    consultas = []
    monkeypatch.setattr(ea, "_juno", lambda consulta, variaveis=None: consultas.append(consulta))
    ea.conjunto_da_oferta("O1")
    assert f'locale: "{_par(lingua, "pt-BR", "en-US")}"' in consultas[0]
    # A biblioteca só identifica jogos: o idioma é fixo.
    ea._buscar_biblioteca()
    assert 'locale: "pt-BR"' in consultas[1]

    corpo = {}

    monkeypatch.setattr(ea, "_autorizado", lambda _m, _u, _c, **kw: corpo.update(kw) or {"achievements": {}})
    monkeypatch.setattr(ea.conta, "persona", lambda: "1234567890123")
    ea._antiga("75158_193864_50844")
    assert corpo["params"]["lang"] == _par(lingua, "pt_BR", "en_US")

    enviados = []
    monkeypatch.setattr(xbox, "_requisitar", lambda *a, **kw: enviados.append(kw["headers"]) or Resposta(200, {}))
    monkeypatch.setattr(xbox.conta, "autorizacao", lambda forcar=False: ("UHS", "XSTS"))
    monkeypatch.setattr(xbox.conta, "xuid", lambda: "2535400000000000")
    monkeypatch.setattr(xbox, "_limite", lambda: contextlib.nullcontext())
    xbox.ler("123")
    assert enviados[0]["Accept-Language"] == idioma.para_loja("xbox")


def test_cache_de_um_idioma_nao_vale_no_outro(monkeypatch):
    monkeypatch.setattr(idioma, "_atual", "pt-BR")
    catalogo.guardar("570", _cat("Primeira"))
    assert (shared.conquistas_cache_dir / "570.json").is_file()

    monkeypatch.setattr(idioma, "_atual", "en")
    assert catalogo.em_cache("570") is None
    catalogo.guardar("570", _cat("First"))
    assert (shared.conquistas_cache_dir / "570.en.json").is_file()
    assert catalogo.em_cache("570").conquistas[0].titulo == "First"

    monkeypatch.setattr(idioma, "_atual", "pt-BR")
    assert catalogo.em_cache("570").conquistas[0].titulo == "Primeira"


def test_biblioteca_da_ea_tem_um_cache_so(lingua):
    nome = ea._arquivo_da_biblioteca().name
    assert nome == "ea-biblioteca.json"
    # Só guardam ids e progresso, sem texto de conquista: o nome não muda.
    assert ea._arquivo_dos_jogos().name == "ea-jogos.json"
    assert epic._arquivo_dos_produtos().name == "epic.produtos.json"
    assert xbox._arquivo_dos_titulos().name == "xbox-titulos.json"


def test_conquista_escondida_da_ea_usa_o_texto_traduzivel():
    ea_item = {"complete": False, "hidden": True, "name": "X", "desc": "Y", "icons": {}}
    info, _ = ea._conquista("1", ea_item)
    assert info.descricao == ""
    assert info.titulo == "Conquista Escondida"  # sem .qm no teste, `_` devolve a origem


def test_ubisoft_escolhe_o_idioma_do_app(lingua):
    from kyron.conquistas.ubisoft import pacote  # noqa: PLC0415

    idiomas = {"pt-BR": {1: ("Primeira", "")}, "en-US": {1: ("First", "")}}
    assert pacote._escolher(idiomas)[1][0] == _par(lingua, "Primeira", "First")
    # Em inglês, sem en-US, cai no primeiro idioma disponível em vez de falhar.
    assert pacote._escolher({"pt-BR": {1: ("Primeira", "")}})[1][0] == "Primeira"
