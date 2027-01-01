# test_playstation_trofeus.py
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""Os troféus da PSN: leitura das respostas, o que se busca de novo, as falhas e o cartão da página do jogo."""

import copy
import json
import threading
from pathlib import Path

import pytest
import requests

from kyron import idioma, shared
from kyron.conquistas import catalogo, fontes, historico, icones, progresso
from kyron.conquistas.catalogo import Catalogo, ConquistaInfo
from kyron.conquistas.formatos import Desbloqueio
from kyron.modelos.conquistas import ConquistasDoJogo
from kyron.modelos.detalhes import DetalhesDoJogo
from kyron.playstation import api, biblioteca, dados, trofeus
from kyron.utils import download
from tests.apoio_edicao import girar
from tests.apoio_playstation import _CONTA, _ID4, _ID5, _PS4, _PS5, _titulo, app_do_playstation

_DADOS = Path(__file__).parent / "dados" / "psn"
_CONJUNTO = "NPWR12345_00"
_FONTE = f"playstation:{_CONJUNTO}"
_CHAVE = f"playstation-{_CONJUNTO}"
_OURO = 1_699_999_200  # 2023-11-14T22:00:00Z
_AGORA = 1_800_000_000


def _corpo(nome):
    return json.loads((_DADOS / f"trofeus_{nome}.json").read_text(encoding="utf-8"))


# --- a leitura das respostas -------------------------------------------------------------------------


def test_ler_catalogo():
    infos = trofeus.ler_catalogo(_corpo("catalogo"), _CONJUNTO)
    assert [(info.titulo, info.tipo, info.oculta) for info in infos] == [
        ("Lorde Prístino", "platina", False),
        ("Espada lendária", "ouro", False),
        ("Fim secreto", "prata", True),
        ("Primeiro passo", "bronze", False),
    ]
    assert infos[0].nome == f"{_CONJUNTO}:0"
    assert infos[0].descricao == "Obtenha todos os troféus."
    assert infos[0].icone.endswith("/0.png")


def test_ler_desbloqueados_so_os_ganhos_com_a_data_da_sony():
    assert trofeus.ler_desbloqueados(_corpo("meus"), _CONJUNTO) == [
        Desbloqueio(f"{_CONJUNTO}:1", _OURO),
        Desbloqueio(f"{_CONJUNTO}:3", _OURO - 86400),
    ]


def test_ler_raridades():
    assert trofeus.ler_raridades(_corpo("meus"), _CONJUNTO)[f"{_CONJUNTO}:0"] == 8.0


@pytest.mark.parametrize("valor", [None, "", "nan", "inf", "1e999", "-1", "100.1", True, [], "abc"])
def test_raridade_fora_do_formato_fica_de_fora(valor):
    corpo = {"trophies": [{"trophyId": 0, "trophyEarnedRate": valor}]}
    assert trofeus.ler_raridades(corpo, _CONJUNTO) == {}


@pytest.mark.parametrize(
    "mudanca",
    [
        {"trophyName": ""}, {"trophyName": None}, {"trophyName": " \n\u200b"}, {"trophyId": -1}, {"trophyId": "0"},
        {"trophyId": True}, {"trophyId": 10**9}, {"trophyType": "diamante"}, {"trophyType": []},
    ],
)  # fmt: skip
def test_trofeu_fora_do_formato_e_ignorado(mudanca):
    corpo = _corpo("catalogo")
    corpo["trophies"][0].update(mudanca)
    corpo["trophies"] += [None, "x", {}]
    assert [info.nome[-1] for info in trofeus.ler_catalogo(corpo, _CONJUNTO)] == ["1", "2", "3"]


@pytest.mark.parametrize("url", ["http://x/a.png", "file:///c:/a.png", r"\\servidor\a.png", "https://x/a b.png", None, 3])
def test_icone_que_nao_e_https_vira_vazio(url):
    corpo = _corpo("catalogo")
    corpo["trophies"][0]["trophyIconUrl"] = url
    assert trofeus.ler_catalogo(corpo, _CONJUNTO)[0].icone == ""


def test_textos_limpos_e_com_teto():
    corpo = _corpo("catalogo")
    corpo["trophies"][0].update(trophyName="N\u202e\ud800" + "x" * 5000, trophyDetail="uma\nduas")
    info = trofeus.ler_catalogo(corpo, _CONJUNTO)[0]
    assert info.titulo.startswith("N?x") and len(info.titulo) <= 300
    assert info.descricao == "uma duas"


@pytest.mark.parametrize("corpo", [None, [], {}, {"trophies": None}, {"trophies": {}}, "x"])
def test_corpo_fora_do_formato_nao_levanta(corpo):
    assert trofeus.ler_catalogo(corpo, _CONJUNTO) == []
    assert trofeus.ler_desbloqueados(corpo, _CONJUNTO) == []


@pytest.mark.parametrize("data", [None, "ontem", 12, "0001-01-01T00:00:00Z", "1970-01-01T00:00:00Z"])
def test_ganho_sem_data_valida_fica_sem_data(data):
    corpo = {"trophies": [{"trophyId": 0, "earned": True, "earnedDateTime": data}]}
    assert trofeus.ler_desbloqueados(corpo, _CONJUNTO) == [Desbloqueio(f"{_CONJUNTO}:0", 0)]


@pytest.mark.parametrize("earned", [False, None, "true", 1])
def test_so_earned_verdadeiro_conta(earned):
    corpo = {"trophies": [{"trophyId": 0, "earned": earned, "earnedDateTime": "2023-11-14T22:00:00Z"}]}
    assert trofeus.ler_desbloqueados(corpo, _CONJUNTO) == []


def test_catalogo_em_cache_guarda_o_tipo_e_aceita_o_antigo():
    info = ConquistaInfo("A", "A", "", "", "", False, None, "ouro")
    catalogo.guardar("x", Catalogo((info,), 1, False))
    assert catalogo.em_cache("x").conquistas == (info,)
    arquivo = shared.conquistas_cache_dir / "x.json"
    gravado = json.loads(arquivo.read_text(encoding="utf-8"))
    del gravado["conquistas"][0]["tipo"]
    arquivo.write_text(json.dumps(gravado), encoding="utf-8")
    assert catalogo.em_cache("x").conquistas[0].tipo == ""
    gravado["conquistas"][0]["tipo"] = "diamante"
    arquivo.write_text(json.dumps(gravado), encoding="utf-8")
    assert catalogo.em_cache("x") is None


@pytest.mark.parametrize("texto", ["playstation:", "playstation:../x", "playstation:NPWR1_00", "playstation:NPWR12345_00/.."])
def test_fonte_com_conjunto_invalido_nao_vale(texto):
    assert fontes.Fonte.de_texto(texto) is None


def test_fonte_do_playstation():
    fonte = fontes.Fonte.de_texto(_FONTE)
    assert fonte.texto == _FONTE
    assert fontes.ativa(fonte)  # os troféus ficam depois de desconectar
    assert fontes.chave_do_catalogo(fonte) == _CHAVE


# --- a atualização -----------------------------------------------------------------------------------


def _resposta(corpo, status=200):
    resposta = requests.Response()
    resposta.status_code = status
    resposta._content = corpo if isinstance(corpo, bytes) else json.dumps(corpo).encode()  # noqa: SLF001
    return resposta


class _Sony:
    """A API de troféus: um conjunto por título. ``falhas``: trecho da URL (ou o title_id) -> exceção ou resposta."""

    def __init__(self):
        self.pedidos = []  # (passo, title_id ou conjunto, params, cabeçalhos)
        self.conjuntos = {_PS5: _corpo("conjuntos"), _PS4: copy.deepcopy(_corpo("conjuntos"))}
        do_ps4 = self.conjuntos[_PS4]["titles"][0]["trophyTitles"][0]
        do_ps4.update(npServiceName="trophy", npCommunicationId="NPWR99999_00")
        self.catalogo, self.meus = _corpo("catalogo"), _corpo("meus")
        self.falhas = {}

    def conjunto(self, title_id=_PS5):
        return self.conjuntos[title_id]["titles"][0]["trophyTitles"][0]

    def passos(self):
        return [(passo, de_quem) for passo, de_quem, *_ in self.pedidos]

    def __call__(self, metodo, url, **kwargs):
        assert metodo == "GET" and url.startswith("https://m.np.playstation.com/api/trophy/v1/")
        caminho = url.removeprefix("https://m.np.playstation.com/api/trophy/v1/").split("/")
        params = kwargs.get("params") or {}
        if caminho[-1] == "trophyTitles":
            passo, de_quem, corpo = "conjunto", params["npTitleIds"], self.conjuntos.get(params["npTitleIds"], {"titles": []})
        elif caminho[0] == "users":
            passo, de_quem, corpo = "meus", caminho[3], self.meus
        else:
            passo, de_quem, corpo = "catalogo", caminho[1], self.catalogo
        self.pedidos.append((passo, de_quem, params, kwargs["headers"]))
        falha = self.falhas.get(de_quem, self.falhas.get(passo))  # sem `or`: uma resposta de erro é falsa
        if isinstance(falha, list):
            falha = falha.pop(0) if falha else None
        if isinstance(falha, Exception):
            raise falha
        return falha if falha is not None else _resposta(corpo)


@pytest.fixture
def ps(app_qt, monkeypatch):  # noqa: ARG001
    with app_do_playstation(monkeypatch) as novo:
        novo.sony = _Sony()
        novo.agora = [_AGORA]
        novo.pausas = []
        monkeypatch.setattr(download, "request_capped", novo.sony)
        monkeypatch.setattr(icones, "carregar", lambda *_a: None)
        monkeypatch.setattr(trofeus, "na_thread_principal", lambda funcao, *args: funcao(*args))
        monkeypatch.setattr(trofeus, "_falharam", {})
        monkeypatch.setattr(trofeus.time, "sleep", novo.pausas.append)
        monkeypatch.setattr(trofeus.time, "time", lambda: novo.agora[0])
        monkeypatch.setattr(trofeus.conta, "id_da_conta", lambda: _CONTA)
        monkeypatch.setattr(trofeus.conta, "autorizacao", lambda forcar=False, recusado=None: "NOVO")
        yield novo


def _atualizar(ps, *titulos):
    ps.sony.pedidos.clear()
    trofeus.atualizar("ACESSO", list(titulos), _CONTA)
    return ps.sony.passos()


_TRES = [("conjunto", _PS5), ("catalogo", _CONJUNTO), ("meus", _CONJUNTO)]


def test_primeira_leitura_grava_catalogo_e_historico(ps):
    ps.sincronizar(_titulo())
    assert _atualizar(ps, _titulo()) == _TRES
    assert historico.ler(_ID5) == {f"{_CONJUNTO}:1": _OURO, f"{_CONJUNTO}:3": _OURO - 86400}
    assert historico.fonte(_ID5) == _FONTE
    assert [info.porcentagem for info in catalogo.em_cache(_CHAVE).conquistas] == [8.0, 12.5, 14.1, 95.6]
    for *_quem, params, cabecalhos in ps.sony.pedidos:
        assert cabecalhos == {"Authorization": "Bearer ACESSO", "Accept-Language": "pt-BR"}
        assert "npServiceName" not in params


def test_ps4_manda_o_servico(ps):
    titulo = _titulo(_PS4, plataforma="ps4")
    ps.sincronizar(titulo)
    _atualizar(ps, titulo)
    assert [params.get("npServiceName") for _p, _q, params, _c in ps.sony.pedidos] == [None, "trophy", "trophy"]
    assert historico.fonte(_ID4) == "playstation:NPWR99999_00"


def test_so_busca_o_que_mudou(ps):
    velho, novo = _titulo(), _titulo(_PS4, "Bloodborne", "ps4")
    ps.sincronizar(velho, novo)
    _atualizar(ps, velho, novo)
    assert _atualizar(ps, velho, novo) == []

    # Jogado de novo, com o mesmo `lastUpdatedDateTime`: o conjunto pode ter crescido.
    jogado = _titulo(ultima=1_700_500_000)
    assert _atualizar(ps, jogado, novo) == _TRES
    assert _atualizar(ps, jogado, novo) == []

    # Jogado de novo, com troféu novo.
    ps.sony.conjunto()["lastUpdatedDateTime"] = "2023-12-01T00:00:00Z"
    ps.sony.meus["trophies"][0].update(earned=True, earnedDateTime="2023-12-01T00:00:00Z")
    assert _atualizar(ps, _titulo(ultima=1_701_500_000), novo) == _TRES
    assert len(historico.ler(_ID5)) == 3


def test_jogado_ha_pouco_e_perguntado_de_novo(ps):
    """O console pode mandar o troféu depois do tempo de jogo, sem mudar a última vez jogado."""
    titulo = _titulo(ultima=_AGORA - 3600)
    ps.sincronizar(titulo)
    _atualizar(ps, titulo)
    ps.agora[0] += 3600
    assert _atualizar(ps, titulo) == [("conjunto", _PS5)]
    ps.agora[0] += 2 * 86400
    assert _atualizar(ps, titulo) == [("conjunto", _PS5)]
    assert _atualizar(ps, titulo) == []


def _crescer(ps):
    """Um DLC traz o quinto troféu, sem mudar o `lastUpdatedDateTime`."""
    ps.sony.catalogo["trophies"].append({**ps.sony.catalogo["trophies"][3], "trophyId": 4, "trophyGroupId": "001"})
    ps.sony.conjunto()["definedTrophies"] = {"bronze": 2, "silver": 1, "gold": 1, "platinum": 1}


def test_conjunto_que_cresceu_com_o_jogo_jogado_de_novo(ps):
    ps.sincronizar(_titulo())
    for trofeu in ps.sony.meus["trophies"]:
        trofeu.update(earned=True, earnedDateTime="2023-11-14T22:00:00Z")
    _atualizar(ps, _titulo())
    assert progresso.do_jogo(ps.ps()).porcentagem == 100
    _crescer(ps)
    _atualizar(ps, _titulo(ultima=1_700_500_000))
    atual = progresso.do_jogo(ps.ps())
    assert (atual.feitas, atual.total, atual.porcentagem) == (4, 5, 80)


def test_conjunto_que_cresceu_na_conferencia_das_24_horas(ps):
    titulo = _titulo(ultima=_AGORA - 3600)
    ps.sincronizar(titulo)
    _atualizar(ps, titulo)
    _crescer(ps)
    assert _atualizar(ps, titulo) == _TRES
    assert progresso.do_jogo(ps.ps()).total == 5
    assert _atualizar(ps, titulo) == [("conjunto", _PS5)]


@pytest.mark.parametrize("definidos", [None, [], {}, {"bronze": "2"}, {"bronze": -1, "silver": 0, "gold": 0, "platinum": 0}])
def test_soma_dos_definidos_fora_do_formato_nao_conta(ps, definidos):
    titulo = _titulo(ultima=_AGORA - 3600)
    ps.sincronizar(titulo)
    _atualizar(ps, titulo)
    ps.sony.conjunto()["definedTrophies"] = definidos
    assert _atualizar(ps, titulo) == [("conjunto", _PS5)]


def test_jogo_que_voltou_por_outra_conta_nao_vale_como_lido_nesta(ps, monkeypatch):
    ps.sincronizar(_titulo())
    _atualizar(ps, _titulo())
    historico.apagar(_ID5)  # excluído, e trazido de novo pela outra conta, que só tem um troféu
    historico.registrar(_ID5, [Desbloqueio(f"{_CONJUNTO}:0", 5)], fonte=_FONTE, conta="222")
    assert _atualizar(ps, _titulo()) == _TRES
    assert len(historico.ler(_ID5)) == 3
    assert historico.conta(_ID5) == _CONTA


def test_jogo_sem_trofeus_nao_e_perguntado_toda_hora(ps):
    titulo = _titulo("PPSA00009_00", "Demo")
    ps.sincronizar(titulo)
    assert _atualizar(ps, titulo) == [("conjunto", "PPSA00009_00")]
    assert _atualizar(ps, titulo) == []
    assert historico.fonte("playstation_PPSA00009_00") is None
    ps.agora[0] += 8 * 86400
    assert _atualizar(ps, titulo) == [("conjunto", "PPSA00009_00")]


def test_trocar_o_idioma_rebusca_o_catalogo(ps, monkeypatch):
    ps.sincronizar(_titulo())
    _atualizar(ps, _titulo())
    monkeypatch.setattr(idioma, "_atual", "en")
    assert _atualizar(ps, _titulo()) == _TRES
    assert ps.sony.pedidos[1][3]["Accept-Language"] == "en-US"
    assert _atualizar(ps, _titulo()) == []


def test_jogo_excluido_e_trazido_de_novo_ganha_os_trofeus(ps):
    ps.sincronizar(_titulo())
    _atualizar(ps, _titulo())
    historico.apagar(_ID5)
    assert _atualizar(ps, _titulo()) == _TRES
    assert len(historico.ler(_ID5)) == 2


def test_jogo_removido_nao_e_buscado(ps):
    ps.sincronizar(_titulo())
    ps.ps().removed = True
    assert _atualizar(ps, _titulo()) == []


def test_reconectar_a_conta_nao_rele_tudo(ps):
    ps.sincronizar(_titulo())
    _atualizar(ps, _titulo())
    dados.marcar_partida(_CONTA, "j")
    ps.sincronizar(_titulo())
    assert _atualizar(ps, _titulo()) == []


def test_andamento_na_linha_do_playstation_e_pausa_entre_titulos(ps, monkeypatch):
    passos = []
    monkeypatch.setattr(biblioteca, "somar", lambda quantos: passos.append(("somar", quantos)))
    monkeypatch.setattr(biblioteca, "avancar", lambda quantos=1: passos.append(("avancar", quantos)))
    titulos = [_titulo(), _titulo(_PS4, "Bloodborne", "ps4")]
    ps.sincronizar(*titulos)
    passos.clear()
    _atualizar(ps, *titulos)
    assert passos == [("somar", 2), ("avancar", 1), ("avancar", 1), ("avancar", 0)]
    assert len(ps.pausas) == 1


# --- as falhas ---------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "falha", [_resposta({}, 500), _resposta(b"{nao e json"), _resposta({}), requests.exceptions.ChunkedEncodingError()]
)
@pytest.mark.parametrize("passo", ["conjunto", "catalogo", "meus"])
def test_falha_de_um_titulo_nao_para_os_outros(ps, passo, falha):
    titulos = [_titulo(), _titulo(_PS4, "Bloodborne", "ps4")]
    ps.sincronizar(*titulos)
    ps.sony.falhas[passo] = [falha]
    _atualizar(ps, *titulos)
    assert historico.fonte(_ID5) is None
    assert historico.fonte(_ID4) == "playstation:NPWR99999_00"
    # E a próxima vez tenta só o que faltou.
    assert _atualizar(ps, *titulos) == _TRES


@pytest.mark.parametrize("falha", [_resposta({}, 429), requests.ConnectionError(), requests.ReadTimeout()])
def test_limite_ou_queda_da_rede_para_e_continua_de_onde_parou(ps, falha, monkeypatch):
    titulos = [_titulo(), _titulo(_PS4, "Bloodborne", "ps4"), _titulo("PPSA00009_00", "Demo")]
    ps.sincronizar(*titulos)
    avancos = []
    monkeypatch.setattr(biblioteca, "avancar", lambda quantos=1: avancos.append(quantos))
    ps.sony.falhas["NPWR99999_00"] = [falha]
    assert _atualizar(ps, *titulos) == [*_TRES, ("conjunto", _PS4), ("catalogo", "NPWR99999_00")]
    assert avancos == [1, 2]  # a linha do painel não fica presa
    assert [quem for _passo, quem in _atualizar(ps, *titulos)] == [_PS4, "NPWR99999_00", "NPWR99999_00", "PPSA00009_00"]


@pytest.mark.parametrize("status", [400, 404])
def test_titulo_que_a_sony_recusa_nao_e_pedido_toda_hora(ps, status):
    ps.sincronizar(_titulo())
    ps.sony.falhas["catalogo"] = [_resposta({}, status)]
    _atualizar(ps, _titulo())
    assert _atualizar(ps, _titulo()) == []
    ps.agora[0] += 8 * 86400
    assert _atualizar(ps, _titulo()) == _TRES


def test_acesso_negado_e_tentado_na_proxima(ps):
    """Um 403 pode ser um bloqueio passageiro da conta inteira: não vale como "sem troféus"."""
    ps.sincronizar(_titulo())
    ps.sony.falhas["conjunto"] = [_resposta({}, 403)]
    _atualizar(ps, _titulo())
    assert _atualizar(ps, _titulo()) == _TRES


@pytest.mark.parametrize("passo", ["conjunto", "catalogo", "meus"])
@pytest.mark.parametrize(
    "falha",
    [
        _resposta({}, 429), _resposta({}, 404), _resposta({}, 500), _resposta(b"x"), _resposta({"trophies": None}),
        _resposta({"titles": [{}]}), _resposta({"titles": []}), requests.ConnectionError(),
    ],
)  # fmt: skip
def test_falha_nao_apaga_o_que_ja_estava_guardado(ps, passo, falha):
    ps.sincronizar(_titulo())
    _atualizar(ps, _titulo())
    antes = historico.ler(_ID5), historico.fonte(_ID5), catalogo.em_cache(_CHAVE)
    ps.sony.conjunto()["lastUpdatedDateTime"] = "2023-12-01T00:00:00Z"
    ps.sony.falhas[passo] = [falha]
    novo = _titulo(ultima=1_701_500_000)
    _atualizar(ps, novo)
    assert (historico.ler(_ID5), historico.fonte(_ID5), catalogo.em_cache(_CHAVE)) == antes
    assert _atualizar(ps, novo) == _TRES


def test_trofeu_que_some_da_resposta_continua_guardado(ps):
    ps.sincronizar(_titulo())
    _atualizar(ps, _titulo())
    ps.sony.conjunto()["lastUpdatedDateTime"] = "2023-12-01T00:00:00Z"
    ps.sony.meus["trophies"][1]["earned"] = False
    _atualizar(ps, _titulo(ultima=1_701_500_000))
    assert historico.ler(_ID5)[f"{_CONJUNTO}:1"] == _OURO


def test_token_vencido_renova_uma_vez_e_segue(ps):
    ps.sincronizar(_titulo())
    ps.sony.falhas["catalogo"] = [_resposta({}, 401)]
    _atualizar(ps, _titulo())
    assert historico.fonte(_ID5) == _FONTE
    assert ps.sony.pedidos[-1][3]["Authorization"] == "Bearer NOVO"


def test_token_recusado_de_novo_para(ps):
    titulos = [_titulo(), _titulo(_PS4, "Bloodborne", "ps4")]
    ps.sincronizar(*titulos)
    ps.sony.falhas["conjunto"] = [_resposta({}, 401), _resposta({}, 401)]
    assert _atualizar(ps, *titulos) == [("conjunto", _PS5)] * 2


def test_conta_trocada_na_renovacao_nao_anota_nada(ps, monkeypatch):
    """O token novo já é o da outra conta: o que ele responde não vale para esta."""
    ps.sincronizar(_titulo())

    def autorizacao(forcar=False, recusado=None):  # noqa: ARG001
        monkeypatch.setattr(trofeus.conta, "id_da_conta", lambda: "222")
        return "DA OUTRA"

    monkeypatch.setattr(trofeus.conta, "autorizacao", autorizacao)
    ps.sony.falhas["conjunto"] = [_resposta({}, 401)]
    ps.sony.conjuntos[_PS5] = {"titles": []}
    assert _atualizar(ps, _titulo()) == [("conjunto", _PS5)]
    assert dados.trofeus(_CONTA) == {}


@pytest.mark.parametrize("status", [500, 503, 403])
def test_falhas_seguidas_param_e_a_proxima_vez_comeca_pelos_outros(ps, monkeypatch, status):
    titulos = [_titulo(f"PPSA0000{n}_00", f"Jogo {n}") for n in range(6)]
    ids = [titulo.title_id for titulo in titulos]
    ps.sincronizar(*titulos)
    avancos = []
    monkeypatch.setattr(biblioteca, "avancar", lambda quantos=1: avancos.append(quantos))
    for title_id in ids[:3]:
        ps.sony.falhas[title_id] = _resposta({}, status)
    assert [quem for _passo, quem in _atualizar(ps, *titulos)] == ids[:3]
    assert sum(avancos) == 6
    # Três títulos que sempre falham não podem prender os outros.
    assert [quem for _passo, quem in _atualizar(ps, *titulos)] == [*ids[3:], *ids[:3]]


def test_quem_falhou_uma_vez_nao_fica_preso_atras_dos_que_sempre_falham(ps):
    titulos = [_titulo(f"PPSA0000{n}_00", f"Jogo {n}") for n in range(4)]
    ids = [titulo.title_id for titulo in titulos]
    ps.sincronizar(*titulos)
    for title_id in ids[:3]:
        ps.sony.falhas[title_id] = _resposta({}, 500)
    ps.sony.falhas[ids[3]] = [_resposta({}, 500)]
    _atualizar(ps, *titulos)
    assert [quem for _passo, quem in _atualizar(ps, *titulos)][0] == ids[3]  # falha, a única vez
    assert ids[3] in [quem for _passo, quem in _atualizar(ps, *titulos)]


def test_falhas_espalhadas_nao_param(ps):
    titulos = [_titulo(f"PPSA0000{n}_00", f"Jogo {n}") for n in range(8)]
    ps.sincronizar(*titulos)
    for titulo in titulos[::2]:
        ps.sony.falhas[titulo.title_id] = _resposta({}, 500)
    assert len(_atualizar(ps, *titulos)) == 8


def test_conta_desconectada_na_renovacao_para(ps, monkeypatch):
    ps.sincronizar(_titulo())
    monkeypatch.setattr(trofeus.conta, "autorizacao", lambda forcar=False, recusado=None: None)
    ps.sony.falhas["conjunto"] = [_resposta({}, 401)]
    assert _atualizar(ps, _titulo()) == [("conjunto", _PS5)]


@pytest.mark.parametrize("passo", ["conjunto", "meus"])
def test_conta_trocada_no_meio_nao_grava(ps, monkeypatch, passo):
    ps.sincronizar(_titulo())
    resposta = ps.sony

    def pedir(metodo, url, **kwargs):
        if resposta.passos()[-1:] == [] or passo == "meus" and "users/me/npComm" in url:
            monkeypatch.setattr(trofeus.conta, "id_da_conta", lambda: "222")
        return resposta(metodo, url, **kwargs)

    monkeypatch.setattr(download, "request_capped", pedir)
    _atualizar(ps, _titulo())
    assert historico.ler(_ID5) is None
    assert dados.trofeus(_CONTA) == {}


def test_jogo_excluido_durante_a_busca_nao_ganha_arquivo(ps, monkeypatch):
    ps.sincronizar(_titulo())
    original = ps.sony

    def pedir(metodo, url, **kwargs):
        if url.endswith("trophies"):
            ps.store.excluir(ps.ps()) if ps.ps() else None
        return original(metodo, url, **kwargs)

    monkeypatch.setattr(download, "request_capped", pedir)
    _atualizar(ps, _titulo())
    assert historico.ler(_ID5) is None


@pytest.mark.parametrize("conjunto", ["../../x", "NPWR12345_00/../y", "", None, 5])
def test_conjunto_fora_do_formato_nao_vira_url_nem_arquivo(ps, conjunto):
    ps.sincronizar(_titulo())
    ps.sony.conjunto()["npCommunicationId"] = conjunto
    assert _atualizar(ps, _titulo()) == [("conjunto", _PS5)]
    assert historico.fonte(_ID5) is None


def test_log_sem_token_nem_corpo(ps, caplog):
    caplog.set_level("DEBUG")
    ps.sincronizar(_titulo())
    ps.sony.falhas["catalogo"] = [_resposta({"error": {"code": 2240525, "message": "SEGREDO"}}, 403)]
    ps.sony.falhas["meus"] = [_resposta(b"SEGREDO")]
    _atualizar(ps, _titulo())
    ps.agora[0] += 8 * 86400
    _atualizar(ps, _titulo())
    assert "2240525" in caplog.text and "403" in caplog.text
    assert "SEGREDO" not in caplog.text and "ACESSO" not in caplog.text and "npTitleIds" not in caplog.text


def test_grava_na_thread_principal_e_espera(ps, monkeypatch):
    """Com a fila de verdade: a busca corre na outra thread e o histórico é gravado nesta."""
    from kyron.utils.thread_principal import na_thread_principal  # noqa: PLC0415

    monkeypatch.setattr(trofeus, "na_thread_principal", na_thread_principal)
    ps.sincronizar(_titulo())
    threads = []
    registrar = historico.registrar
    monkeypatch.setattr(
        historico, "registrar", lambda *a, **k: (threads.append(threading.current_thread()), registrar(*a, **k))[1]
    )
    trabalho = threading.Thread(target=trofeus.atualizar, args=("ACESSO", [_titulo()], _CONTA), daemon=True)
    trabalho.start()
    for _vez in range(200):
        girar(0.01)
        if not trabalho.is_alive():
            break
    assert not trabalho.is_alive()
    assert threads == [threading.main_thread()]
    assert historico.fonte(_ID5) == _FONTE


# --- a página do jogo --------------------------------------------------------------------------------


@pytest.fixture
def tela(ps):
    """Elden Ring no PC, com uma conquista de duas, e no PS5, com dois troféus de quatro."""
    ps.jogo = ps.pc()
    infos = (ConquistaInfo("A", "Do PC", "", "", "", False), ConquistaInfo("B", "Outra", "", "", "", True))
    catalogo.guardar("570", Catalogo(infos, 0, True))
    historico.registrar("shortcuts_1", [Desbloqueio("A", 100)], fonte="steam:570")
    ps.sincronizar(_titulo())
    _atualizar(ps, _titulo())
    ps.pagina = DetalhesDoJogo(ps.store)
    ps.conquistas = ConquistasDoJogo(ps.pagina)
    yield ps
    ps.pagina.esquecer()


def _cartao(tela):
    pagina = tela.conquistas.pagina
    return pagina["visivel"], pagina["contagem"], pagina["trofeus"]


def test_trocar_para_ps5_mostra_trofeus(tela):
    tela.pagina.mostrar("shortcuts_1")
    assert _cartao(tela) == (True, "1 de 2", False)
    tela.pagina.escolherVersao("ps5")
    assert _cartao(tela) == (True, "2 de 4", True)
    tela.pagina.escolherVersao("pc")
    assert _cartao(tela) == (True, "1 de 2", False)


def test_textos_dizem_trofeus(tela):
    tela.pagina.mostrar("shortcuts_1")
    tela.conquistas.abrir("shortcuts_1")
    assert tela.conquistas.trofeus is False
    assert tela.conquistas.resumo == "1 de 2 conquistas desbloqueadas"
    assert tela.conquistas.bloqueadas[0]["titulo"] == "Conquista oculta"
    assert tela.conquistas.desbloqueadas[0]["subtitulo"] == ""
    tela.conquistas.fechar()

    tela.conquistas.abrir(_ID5)
    assert tela.conquistas.trofeus is True
    assert tela.conquistas.resumo == "2 de 4 troféus desbloqueados"
    assert [linha["subtitulo"] for linha in tela.conquistas.desbloqueadas] == [
        "Ouro · Obtenha todas as espadas.", "Bronze · Comece a jornada.",
    ]  # fmt: skip
    assert [(linha["titulo"], linha["subtitulo"]) for linha in tela.conquistas.bloqueadas] == [
        ("Lorde Prístino", "Platina · Obtenha todos os troféus."),
        ("Troféu oculto", "Prata · Os detalhes aparecem depois do desbloqueio."),
    ]
    assert "Troféu oculto" in tela.conquistas.bloqueadas[1]["icone"]["dica"]


def test_a_chave_do_registro_a_vista_vale_para_o_cartao_inteiro(tela):
    tela.pagina.mostrar("shortcuts_1")
    tela.pagina.escolherVersao("ps5")
    # A do PlayStation não conta enquanto o do PC existe...
    tela.ps().conquistas = False
    tela.conquistas.mudou(None)
    assert _cartao(tela)[0] is True
    # ...e a do PC, editada com o PS5 à vista, some com os troféus.
    tela.jogo.conquistas = False
    tela.conquistas.mudou("shortcuts_1")
    assert _cartao(tela)[0] is False


def test_jogo_so_do_playstation_segue_a_propria_chave(ps):
    ps.sincronizar(_titulo())
    _atualizar(ps, _titulo())
    pagina = DetalhesDoJogo(ps.store)
    ps.conquistas = ConquistasDoJogo(pagina)
    pagina.mostrar(_ID5)
    assert _cartao(ps) == (True, "2 de 4", True)
    ps.ps().conquistas = False
    ps.conquistas.mudou(_ID5)
    assert _cartao(ps)[0] is False
    pagina.esquecer()


def test_trofeus_que_chegam_com_a_pagina_aberta_aparecem(ps, monkeypatch):
    ps.sincronizar(_titulo())
    pagina = DetalhesDoJogo(ps.store)
    ps.conquistas = ConquistasDoJogo(pagina)
    monkeypatch.setattr(shared, "conquistas", ps.conquistas, raising=False)
    pagina.mostrar(_ID5)
    assert _cartao(ps)[0] is False
    _atualizar(ps, _titulo())
    assert _cartao(ps) == (True, "2 de 4", True)
    pagina.esquecer()


def test_primeira_leitura_nao_avisa(ps, monkeypatch):
    from types import SimpleNamespace  # noqa: PLC0415

    avisos = []
    monkeypatch.setattr(
        shared, "aplicativo", SimpleNamespace(avisos=SimpleNamespace(adicionar=avisos.append)), raising=False
    )
    ps.sincronizar(_titulo())
    _atualizar(ps, _titulo())
    girar(0.03)
    assert historico.fonte(_ID5) == _FONTE
    assert avisos == []


def test_a_varredura_das_conquistas_nao_esquece_os_trofeus(ps):
    from kyron.conquistas import varredura  # noqa: PLC0415

    ps.sincronizar(_titulo())
    _atualizar(ps, _titulo())
    assert varredura.participa(ps.ps()) is False
    passada = varredura.VarreduraConquistas()
    passada._gravar(varredura.ler_jogo(ps.ps()))  # noqa: SLF001
    assert historico.fonte(_ID5) == _FONTE


def test_estado_dos_trofeus_fora_do_formato_e_descartado(ps):
    ps.sincronizar(_titulo())
    _atualizar(ps, _titulo())
    caminho = shared.app_dir / "playstation.json"
    gravado = json.loads(caminho.read_text(encoding="utf-8"))
    bom = gravado["contas"][_CONTA]["trofeus"][_PS5]
    gravado["contas"][_CONTA]["trofeus"] = {
        _PS5: bom, "../x": bom, "A": None, "B": {**bom, "conjunto": "../x"}, "C": {**bom, "conferido_em": "x"},
    }  # fmt: skip
    caminho.write_text(json.dumps(gravado), encoding="utf-8")
    assert dados.trofeus(_CONTA) == {_PS5: bom}
    assert api._CONJUNTO.fullmatch(bom["conjunto"])  # noqa: SLF001


def test_uma_leitura_de_varios_titulos_nao_regrava_o_arquivo_a_cada_um(ps, monkeypatch):
    titulos = [_titulo(), _titulo(_PS4, "Bloodborne", "ps4")]
    ps.sincronizar(*titulos)
    gravacoes, gravar = [], dados.gravar_atomico
    monkeypatch.setattr(dados, "gravar_atomico", lambda *a: gravacoes.append(1) or gravar(*a))
    _atualizar(ps, *titulos)
    assert set(dados.trofeus(_CONTA)) == {_PS5, _PS4}
    assert len(gravacoes) == 1


def test_o_que_ja_se_leu_e_anotado_aos_poucos(ps, monkeypatch):
    """O app pode fechar no meio: só os últimos títulos voltam a ser lidos."""
    monkeypatch.setattr(trofeus, "_LOTE", 1)
    titulos = [_titulo(), _titulo(_PS4, "Bloodborne", "ps4")]
    ps.sincronizar(*titulos)
    gravacoes, gravar = [], dados.gravar_atomico
    monkeypatch.setattr(dados, "gravar_atomico", lambda *a: gravacoes.append(1) or gravar(*a))
    _atualizar(ps, *titulos)
    assert len(gravacoes) == 2
