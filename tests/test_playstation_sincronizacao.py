"""A sincronização da PSN: intervalo, falhas sem gravação parcial, a ordem dos passos e o andamento."""

import pytest
import requests

from kyron import shared
from kyron.playstation import dados, sincronizacao
from kyron.playstation.api import Titulo

_CONTA = "1234567890"


def _titulo(title_id="PPSA01234_00", segundos=3600, nome="ELDEN RING™"):
    return Titulo(title_id, nome, "ps5", "https://image.api.playstation.com/a.png", 1, None, None, segundos)


@pytest.fixture(autouse=True)
def _ambiente(monkeypatch):
    monkeypatch.setattr(sincronizacao, "_rodando", False)
    monkeypatch.setattr(sincronizacao, "_ouvintes", [])
    monkeypatch.setattr(sincronizacao, "_iniciar", lambda alvo: alvo())
    monkeypatch.setattr(sincronizacao, "na_thread_principal", lambda funcao, *args: funcao(*args))
    monkeypatch.setattr(sincronizacao.conta, "id_da_conta", lambda: _CONTA)
    monkeypatch.setattr(sincronizacao.conta, "autorizacao", lambda forcar=False, recusado=None: "ACESSO")
    monkeypatch.setattr(sincronizacao.capas, "baixar", lambda imagens, avancar: None)
    monkeypatch.setattr(sincronizacao.biblioteca, "importar", lambda titulos: 0)
    monkeypatch.setattr(sincronizacao.trofeus, "atualizar", lambda acesso, titulos, conta: None)


@pytest.fixture
def listadas(monkeypatch):
    chamadas = []

    def listar(acesso):
        chamadas.append(acesso)
        return [_titulo()]

    monkeypatch.setattr(sincronizacao.api, "listar_titulos", listar)
    return chamadas


def test_nao_sincroniza_antes_de_uma_hora(listadas, monkeypatch):
    agora = [1_800_000_000]
    monkeypatch.setattr(sincronizacao.time, "time", lambda: agora[0])

    avisados = []
    sincronizacao.ao_terminar(lambda: avisados.append(True))
    sincronizacao.talvez()
    antes = len(avisados)
    agora[0] += 3599
    sincronizacao.talvez()
    assert (len(listadas), len(avisados)) == (1, antes)
    agora[0] += 1
    sincronizacao.talvez()
    assert len(listadas) == 2


def test_o_disco_so_e_lido_na_thread(monkeypatch, listadas):
    pendentes = []
    monkeypatch.setattr(sincronizacao, "_iniciar", pendentes.append)
    monkeypatch.setattr(dados, "ler_json", lambda _caminho: pytest.fail("leu o disco na thread da tela"))
    sincronizacao.talvez()
    assert len(pendentes) == 1


def test_relogio_que_volta_nao_trava_a_sincronizacao(listadas, monkeypatch):
    agora = [1_800_000_000]
    monkeypatch.setattr(sincronizacao.time, "time", lambda: agora[0])
    sincronizacao.talvez()
    agora[0] -= 86400
    sincronizacao.talvez()
    assert len(listadas) == 2


def test_forcar_ignora_o_intervalo(listadas):
    sincronizacao.talvez()
    sincronizacao.talvez(forcar=True)
    assert len(listadas) == 2


def test_sem_conta_nao_comeca(listadas, monkeypatch):
    monkeypatch.setattr(sincronizacao.conta, "id_da_conta", lambda: None)

    sincronizacao.talvez(forcar=True)
    assert listadas == []


def test_uma_de_cada_vez(listadas, monkeypatch):
    def listar(_acesso):
        sincronizacao.talvez(forcar=True)  # outra, com a primeira em curso
        listadas.append(1)
        return [_titulo()]

    monkeypatch.setattr(sincronizacao.api, "listar_titulos", listar)
    sincronizacao.talvez(forcar=True)
    assert len(listadas) == 1
    sincronizacao.talvez(forcar=True)
    assert len(listadas) == 2


def test_falha_de_rede_nao_grava(monkeypatch, caplog):
    def cai(_acesso):
        raise requests.ConnectionError("https://m.np.playstation.com/api?segredo=1")

    monkeypatch.setattr(sincronizacao.api, "listar_titulos", cai)
    avisados = []
    sincronizacao.ao_terminar(lambda: avisados.append(True))

    sincronizacao.talvez()
    assert not (shared.app_dir / "playstation.json").exists()
    assert avisados == [True]
    assert "segredo" not in caplog.text
    # Sem gravar, a próxima tentativa não espera uma hora.
    sincronizacao.talvez()
    assert avisados == [True, True]


def test_token_recusado_renova_uma_vez(monkeypatch):
    pedidos = []

    def autorizacao(forcar=False, recusado=None):
        pedidos.append((forcar, recusado))
        return "NOVO" if forcar else "VELHO"

    def listar(acesso):
        if acesso == "VELHO":
            resposta = requests.Response()
            resposta.status_code = 401
            raise requests.HTTPError(response=resposta)
        return [_titulo()]

    monkeypatch.setattr(sincronizacao.conta, "autorizacao", autorizacao)
    monkeypatch.setattr(sincronizacao.api, "listar_titulos", listar)

    sincronizacao.talvez()

    assert pedidos == [(False, None), (True, "VELHO")]
    assert len(dados.itens()) == 1


def test_conectar_a_conta_sincroniza_na_hora(monkeypatch):
    from kyron.modelos import contas  # noqa: PLC0415

    pedidos = []
    monkeypatch.setattr(sincronizacao, "talvez", lambda forcar=False: pedidos.append(forcar))

    contas._dados_da_loja("playstation", lambda *_textos: None).ao_conectar()  # noqa: SLF001

    assert pedidos == [True]


def test_arquivo_de_versao_mais_nova_nao_busca_nem_poe_nada_na_biblioteca(listadas, monkeypatch):
    importados = []
    monkeypatch.setattr(sincronizacao.biblioteca, "importar", importados.append)
    caminho = shared.app_dir / "playstation.json"
    caminho.write_text('{"versao": 99}', encoding="utf-8")

    sincronizacao.talvez()
    assert listadas == []  # nada do que viesse seria gravado
    sincronizacao.talvez(forcar=True)

    assert importados == []
    assert caminho.read_text(encoding="utf-8") == '{"versao": 99}'


def test_falha_da_psn_nao_mexe_na_biblioteca(monkeypatch):
    def cai(_acesso):
        raise requests.ConnectionError

    chamados = []
    monkeypatch.setattr(sincronizacao.api, "listar_titulos", cai)
    monkeypatch.setattr(sincronizacao.biblioteca, "importar", chamados.append)
    sincronizacao.talvez()
    assert chamados == []


@pytest.fixture
def passos(monkeypatch):
    """O que a sincronização faz com a biblioteca, na ordem; uma capa falta."""
    feitos = []
    monkeypatch.setattr(sincronizacao.capas, "faltam", lambda titulos: ["capa"])
    monkeypatch.setattr(sincronizacao.biblioteca, "importar", lambda titulos: feitos.append("importar"))
    monkeypatch.setattr(sincronizacao.biblioteca, "somar", lambda quantos: feitos.append(f"somar {quantos}"))
    monkeypatch.setattr(sincronizacao.biblioteca, "avancar", lambda quantos=1: feitos.append(f"avancar {quantos}"))
    sincronizacao.ao_terminar(lambda: feitos.append("aviso"))
    return feitos


def test_os_jogos_entram_antes_das_capas(listadas, passos, monkeypatch):
    def baixar(imagens, avancar):
        passos.append(imagens)
        avancar()
        return True

    monkeypatch.setattr(sincronizacao.capas, "baixar", baixar)
    sincronizacao.talvez(forcar=True)
    # Somadas antes de os jogos entrarem: a linha do painel é uma só. As capas que chegaram valem na segunda chamada.
    assert passos == ["aviso", "somar 1", "importar", ["capa"], "avancar 1", "importar", "aviso", "aviso"]


def test_excecao_nas_capas_nao_prende_o_andamento(listadas, passos, monkeypatch):
    def estoura(_imagens, _avancar):
        raise RuntimeError

    monkeypatch.setattr(sincronizacao.capas, "baixar", estoura)
    sincronizacao.talvez(forcar=True)
    assert passos == ["aviso", "somar 1", "importar", "avancar 1", "aviso"]


def test_a_sincronizacao_nao_busca_na_steam(listadas, monkeypatch):
    from kyron.utils.steam import SteamAPIHelper  # noqa: PLC0415

    monkeypatch.setattr(SteamAPIHelper, "resolve", lambda *_a: pytest.fail("buscou na Steam"))
    monkeypatch.setattr(sincronizacao.logging, "warning", lambda *args, **_kw: pytest.fail(str(args)))
    sincronizacao.talvez(forcar=True)


def test_fim_das_buscas_avisa_quem_ouve():
    avisos = []
    sincronizacao.ao_terminar(lambda: avisos.append(True))
    sincronizacao.biblioteca.ao_completar()
    assert avisos == [True]


def test_os_trofeus_vem_por_ultimo_com_a_sincronizacao_ja_liberada(listadas, passos, monkeypatch):
    """A leitura deles leva minutos: não pode segurar outra sincronização do tempo de jogo."""

    def atualizar(acesso, titulos, conta):
        passos.append(("troféus", acesso, len(titulos), conta, sincronizacao._rodando))

    monkeypatch.setattr(sincronizacao.trofeus, "atualizar", atualizar)
    sincronizacao.talvez(forcar=True)
    assert passos[-2:] == ["aviso", ("troféus", "ACESSO", 1, _CONTA, False)]


def test_falha_nos_trofeus_nao_mexe_no_resto(listadas, monkeypatch, caplog):
    def estoura(*_args):
        raise RuntimeError("segredo")

    monkeypatch.setattr(sincronizacao.trofeus, "atualizar", estoura)
    sincronizacao.talvez(forcar=True)
    assert len(dados.itens()) == 1
    assert "RuntimeError" in caplog.text and "segredo" not in caplog.text
    sincronizacao.talvez(forcar=True)
    assert len(listadas) == 2


def test_sem_titulos_novos_da_psn_nao_ha_trofeus(monkeypatch):
    def cai(_acesso):
        raise requests.ConnectionError

    monkeypatch.setattr(sincronizacao.api, "listar_titulos", cai)
    monkeypatch.setattr(sincronizacao.trofeus, "atualizar", lambda *_a: pytest.fail("buscou troféus"))
    sincronizacao.talvez(forcar=True)
