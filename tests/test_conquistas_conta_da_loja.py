"""As regras que as quatro contas (Microsoft, Epic, EA e PlayStation) dividem."""

import json
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
import requests

from kyron import shared
from kyron.conquistas import conta_da_loja
from kyron.conquistas.ea import conta as ea
from kyron.conquistas.epic import conta as epic
from kyron.conquistas.xbox import conta as xbox
from kyron.playstation import api as psn_api
from kyron.playstation import conta as psn
from kyron.utils import gravar_atomico as gravacao
from tests.apoio_xbox import Resposta, rede_falsa, respostas_de_login


class _ComCookies(Resposta):
    def __init__(self, status, corpo, cookies):
        super().__init__(status, corpo)
        self.cookies = cookies


def _loja(nome, monkeypatch):
    """``modulo``, ``entrar(chave, conta)``, ``preparar(chave)`` (a resposta da próxima renovação) e a ``chave`` da sessão."""
    if nome == "epic":

        def preparar(chave, conta="c1"):
            corpo = {"access_token": f"A-{chave}", "expires_in": 7200, "refresh_token": chave, "account_id": conta, "displayName": conta}
            return rede_falsa(monkeypatch, epic, {epic.TOKEN: [Resposta(200, corpo)]}, nome="_pedir")

        return SimpleNamespace(modulo=epic, preparar=preparar, conectar=lambda: epic.conectar("x"), campo="renovacao")
    if nome == "xbox":

        def preparar(chave, conta="1"):
            return rede_falsa(monkeypatch, xbox, respostas_de_login(conta, conta, chave))

        return SimpleNamespace(modulo=xbox, preparar=preparar, conectar=lambda: xbox.conectar("c", "v", "r"), campo="renovacao")
    if nome == "ea":

        def preparar(chave, conta="1"):
            return rede_falsa(monkeypatch, ea, {
                ea.TOKEN: [_ComCookies(200, {"access_token": f"A-{chave}", "expires_in": "14399"}, {"remid": chave})],
                ea.IDENTIDADE + "/pids/me": [Resposta(200, {"pid": {"pidId": 1}})],
                f"{ea.IDENTIDADE}/pids/1/personas": [
                    Resposta(200, {"personas": {"persona": [{"personaId": conta, "displayName": conta}]}})
                ],
            }, nome="_pedir")  # fmt: skip

        return SimpleNamespace(modulo=ea, preparar=preparar, conectar=lambda: ea.conectar("remid=R0; _nx_mpcid=N"), campo="remid")

    def preparar(chave, conta="1"):
        pedidos = []
        tokens = psn_api.Tokens(f"A-{chave}", chave, time.time() + 3600, time.time() + 9e5)
        monkeypatch.setattr(psn_api, "codigo_do_npsso", lambda _n: "C")
        monkeypatch.setattr(psn_api, "tokens_do_codigo", lambda _c: tokens)
        monkeypatch.setattr(psn_api, "id_e_nome", lambda _a: (conta, conta))
        monkeypatch.setattr(psn_api, "renovar", lambda r: pedidos.append(r) or tokens)
        return pedidos

    return SimpleNamespace(modulo=psn, preparar=preparar, conectar=lambda: psn.conectar("N"), campo="renovacao")


@pytest.fixture(params=["epic", "xbox", "ea", "psn"])
def loja(request, monkeypatch):
    achada = _loja(request.param, monkeypatch)
    conta = achada.modulo._conta
    for campo, valor in {
        "_sessao": None, "_avisou": False, "_avisou_da_falha": False, "_ouvintes": [], "_sem_gravar": False, "_reler_em": None, "_sem_conexao": False,
    }.items():  # fmt: skip
        monkeypatch.setattr(conta, campo, valor)
    monkeypatch.setattr(ea._conta, "_pendente", None)
    monkeypatch.setattr(epic, "_em_segundo_plano", lambda *_a: None)
    monkeypatch.setattr(gravacao, "_PAUSA", 0)
    achada.conta = conta
    achada.arquivo = shared.contas_dir / conta.arquivo
    achada.chave = lambda: getattr(conta._sessao, achada.campo)
    return achada


def _nao_grava(*_a, **_k):
    raise PermissionError("antivírus")


def _preso(monkeypatch, metodo, nome, vezes):
    """``Path.<metodo>`` do arquivo ``nome`` falha nas primeiras ``vezes``."""
    real, restam = getattr(Path, metodo), [vezes]

    def falso(self, *args, **kwargs):
        if self.name == nome and restam[0]:
            restam[0] -= 1
            raise PermissionError("em uso")
        return real(self, *args, **kwargs)

    monkeypatch.setattr(Path, metodo, falso)


def test_login_que_nao_gravou_levanta_e_nao_conecta(loja, monkeypatch):
    loja.preparar("R1")
    monkeypatch.setattr(conta_da_loja, "gravar_atomico", _nao_grava)
    with pytest.raises(OSError):
        loja.conectar()
    assert not loja.modulo.conectada()


def test_chave_nova_que_nao_gravou_e_gravada_ao_fechar(loja, monkeypatch):
    loja.preparar("R1")
    loja.conectar()
    loja.preparar("R2")
    with monkeypatch.context() as parcial:
        parcial.setattr(conta_da_loja, "gravar_atomico", _nao_grava)
        assert loja.modulo.autorizacao(forcar=True) is not None
        assert loja.modulo.gravar_pendente() is False
    assert loja.modulo.gravar_pendente() is True
    loja.conta._sessao = None
    loja.modulo.carregar()
    assert loja.chave() == "R2"


def test_o_mesmo_acesso_recusado_duas_vezes_renova_uma_vez(loja):
    loja.preparar("R1")
    loja.conectar()
    antigo = loja.modulo.autorizacao()
    # O Xbox falso devolve sempre o mesmo par: o que foi recusado precisa ser outro.
    loja.conta._sessao.acesso.valor = antigo = ("U", "VELHO") if isinstance(antigo, tuple) else antigo
    pedidos = loja.preparar("R2")
    novo = loja.modulo.autorizacao(True, recusado=antigo)
    gastos = len(pedidos)
    assert novo != antigo and gastos
    assert loja.modulo.autorizacao(True, recusado=antigo) == novo
    assert len(pedidos) == gastos


def test_arquivo_preso_na_abertura_nao_desconecta(loja, monkeypatch):
    loja.preparar("R1")
    loja.conectar()
    loja.conta._sessao = None
    _preso(monkeypatch, "open", loja.arquivo.name, 2)
    loja.modulo.carregar()
    assert loja.modulo.conectada()


def test_arquivo_preso_por_mais_tempo_e_lido_depois(loja, monkeypatch, flush_idle):
    loja.preparar("R1")
    loja.conectar()
    flush_idle()
    loja.conta._sessao = None
    avisados = []
    loja.modulo.ao_mudar(lambda: avisados.append(1))
    _preso(monkeypatch, "open", loja.arquivo.name, gravacao._TENTATIVAS)
    loja.modulo.carregar()
    assert not loja.modulo.conectada()
    assert loja.conta._reler_em > time.monotonic()  # não insiste a cada pergunta
    loja.conta._reler_em = 0.0
    assert loja.conta.id_da_conta() and loja.chave() == "R1"  # a sincronização da PSN só pergunta pelo id
    flush_idle()
    assert avisados == [1]


def test_sair_insiste_com_o_arquivo_preso(loja, monkeypatch):
    loja.preparar("R1")
    loja.conectar()
    _preso(monkeypatch, "unlink", loja.arquivo.name, 1)
    loja.modulo.sair()
    loja.modulo.carregar()
    assert not loja.modulo.conectada() and not loja.arquivo.exists()


def test_sair_que_nao_apagou_levanta_e_continua_conectada(loja, monkeypatch):
    """Dizer que saiu e voltar conectada na próxima abertura enganaria quem divide o PC."""
    loja.preparar("R1")
    loja.conectar()
    _preso(monkeypatch, "unlink", loja.arquivo.name, 99)
    with pytest.raises(OSError):
        loja.modulo.sair()
    assert loja.modulo.conectada()


def test_troca_de_conta_no_meio_da_renovacao_descarta_a_resposta(loja, monkeypatch):
    loja.preparar("R1", "1")
    loja.conectar()
    loja.preparar("R2", "1")
    real = loja.conta._renovar

    def renovar(sessao, forcar):
        loja.modulo.sair()
        loja.preparar("N1", "2")
        loja.conectar()
        loja.preparar("R2", "1")
        return real(sessao, forcar)

    monkeypatch.setattr(loja.conta, "_renovar", renovar)
    assert loja.modulo.autorizacao(forcar=True) is None
    assert loja.chave() == "N1" and loja.modulo.conectada()
    loja.conta._sessao = None
    loja.modulo.carregar()
    assert loja.chave() == "N1"


def test_sem_conexao_so_quando_a_rede_caiu(loja, monkeypatch):
    loja.preparar("R1")
    loja.conectar()
    for erro, esperado in ((requests.ConnectionError("x"), True), (requests.HTTPError("500"), False)):

        def falha(_sessao, _forcar, erro=erro):
            raise erro

        monkeypatch.setattr(loja.conta, "_renovar", falha)
        assert loja.modulo.autorizacao(forcar=True) is None
        assert loja.conta.sem_conexao() is esperado and loja.modulo.conectada()


def test_duas_leituras_ao_mesmo_tempo_nao_trocam_a_sessao(loja, monkeypatch):
    """A que chega depois poria outra sessão no lugar, e a chave que a primeira está renovando seria descartada."""
    loja.preparar("R1")
    loja.conectar()
    loja.conta._sessao = None
    loja.conta._reler_em = 0.0
    lidas = []

    def monotonic():
        if not lidas:
            lidas.append(None)
            assert loja.modulo.conectada()  # a outra thread lê no intervalo entre a pergunta e a trava
            lidas[0] = loja.conta._sessao
        return 1e9

    monkeypatch.setattr(conta_da_loja, "time", SimpleNamespace(monotonic=monotonic, time=time.time))
    assert loja.modulo.conectada()
    assert loja.conta._sessao is lidas[0]


@pytest.mark.parametrize(("status", "avisa"), [(400, True), (401, True), (403, False), (429, False), (503, False), (None, False)])
def test_loja_que_recusa_sem_dizer_que_e_a_chave_avisa_uma_vez(loja, monkeypatch, avisos, flush_idle, status, avisa):
    """A conta segue conectada, mas nada dela é atualizado: a pessoa precisa saber."""
    loja.preparar("R1")
    loja.conectar()

    def falha(_sessao, _forcar):
        if status is None:
            raise requests.ConnectionError("x")
        resposta = requests.Response()
        resposta.status_code = status
        resposta.raise_for_status()

    monkeypatch.setattr(loja.conta, "_renovar", falha)
    for _vez in range(2):
        assert loja.modulo.autorizacao(forcar=True) is None
        flush_idle()
    assert loja.modulo.conectada()
    texto = (
        f"Não foi possível atualizar os dados da conta {loja.conta.loja}. "
        "Se o problema persistir, saia da conta nas Preferências e entre novamente."
    )
    assert avisos.textos == ([texto] if avisa else [])


def test_repr_da_sessao_nao_mostra_a_chave(loja):
    loja.preparar("SEGREDO")
    loja.conectar()
    sessao = loja.conta._sessao
    assert "SEGREDO" not in repr(sessao) + repr(sessao.acesso) + repr([sessao]) + repr(ea.Cookies("SEGREDO", "SEGREDO"))


# --- o formato que já está no disco de quem usa o app ---


def _cifrado(texto):
    import base64  # noqa: PLC0415

    return base64.b64encode(conta_da_loja.dpapi.proteger(texto.encode("utf-8"))).decode("ascii")


def test_contas_guardadas_por_versoes_anteriores_continuam_conectadas(monkeypatch):
    arquivos = {
        "epic.json": {"nome": "J", "conta": "c1", "renovacao": _cifrado("R1")},
        "ea.json": {"nome": "J", "persona": "77", "cookies": _cifrado(json.dumps({"remid": "R1", "nx_mpcid": "N"}))},
        "microsoft.json": {"gamertag": "J", "xuid": "88", "renovacao": _cifrado("R1")},
        "playstation.json": {
            "cifrado": _cifrado(json.dumps({"renovacao": "R1", "renovacao_vence": 9e9, "id": "99", "nome": "J"}))
        },
    }
    shared.contas_dir.mkdir(parents=True)
    for nome, conteudo in arquivos.items():
        (shared.contas_dir / nome).write_text(json.dumps(conteudo), encoding="utf-8")
    for modulo in (epic, ea, xbox, psn):
        monkeypatch.setattr(modulo._conta, "_sessao", None)
        modulo.carregar()
        assert modulo.conectada()
    assert (epic.account_id(), ea.persona(), xbox.xuid(), psn.id_da_conta()) == ("c1", "77", "88", "99")
    assert (epic.nome(), ea.nome(), xbox.gamertag(), psn.nome()) == ("J", "J", "J", "J")


@pytest.mark.parametrize("persona", ["../outra", "1/2", "", "x", "1" * 31])
def test_persona_da_ea_alterada_no_arquivo_nao_entra_no_endereco(persona, monkeypatch):
    monkeypatch.setattr(ea._conta, "_sessao", None)
    shared.contas_dir.mkdir(parents=True)
    conteudo = {"nome": "J", "persona": persona, "cookies": _cifrado(json.dumps({"remid": "R1", "nx_mpcid": "N"}))}
    (shared.contas_dir / "ea.json").write_text(json.dumps(conteudo), encoding="utf-8")
    ea.carregar()
    assert not ea.conectada()


@pytest.mark.parametrize(("modulo", "nome", "args"), [(xbox, "_post", ()), (epic, "_pedir", ("POST",)), (ea, "_pedir", ("GET",))])
def test_pedido_da_conta_nao_segue_redirecionamento(monkeypatch, modulo, nome, args):
    vistos = []
    monkeypatch.setattr(modulo.download, "request_capped", lambda *_a, **kwargs: vistos.append(kwargs["allow_redirects"]))
    getattr(modulo, nome)(*args, "https://x")
    assert vistos == [False]


def test_erro_da_ea_nao_quebra_a_linha_do_log(monkeypatch, caplog):
    corpo = {"error": "x\nlinha falsa" + "y" * 5000}
    rede_falsa(monkeypatch, ea, {ea.TOKEN: [Resposta(401, corpo)]}, nome="_pedir")
    caplog.set_level("INFO")
    with pytest.raises(ea.LoginRecusado):
        ea._renovar("R1", "N")
    assert "\n" not in caplog.messages[-1] and len(caplog.messages[-1]) < 500
