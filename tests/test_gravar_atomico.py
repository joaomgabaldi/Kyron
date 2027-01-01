"""A gravação por temporário + replace compartilhada pelos caches e contas."""

import os
from pathlib import Path

import pytest

from kyron.utils import gravar_atomico as modulo
from kyron.utils.gravar_atomico import apagar_insistindo, copiar_atomico, gravar_atomico, trocar_insistindo


@pytest.fixture(autouse=True)
def pausas(monkeypatch):
    """Sem esperar de verdade; devolve as pausas pedidas."""
    pedidas = []
    monkeypatch.setattr(modulo.time, "sleep", pedidas.append)
    return pedidas


@pytest.fixture
def pasta(tmp_path):
    """Uma pasta só deste teste: o conftest cria as do app dentro de ``tmp_path``."""
    nova = tmp_path / "gravacao"
    nova.mkdir()
    return nova


def test_grava_texto_e_bytes_e_cria_a_pasta(tmp_path):
    texto = tmp_path / "a" / "b" / "texto.json"
    gravar_atomico(texto, '{"á": 1}')
    assert texto.read_text(encoding="utf-8") == '{"á": 1}'
    binario = tmp_path / "c" / "icone.png"
    gravar_atomico(binario, b"\x89PNG")
    assert binario.read_bytes() == b"\x89PNG"


def test_troca_que_falha_levanta_e_nao_deixa_temporario(pasta, monkeypatch):
    destino = pasta / "x.json"
    destino.write_text("antigo")

    def travado(self, alvo):
        raise PermissionError("em uso")

    monkeypatch.setattr(Path, "replace", travado)
    with pytest.raises(OSError):
        gravar_atomico(destino, "novo")
    assert destino.read_text() == "antigo"
    assert [p.name for p in pasta.iterdir()] == ["x.json"]


def test_outro_igual_basta_quando_o_destino_ja_existe(pasta, monkeypatch, pausas):
    destino = pasta / "icone.png"
    destino.write_bytes(b"do outro")

    def travado(self, alvo):
        raise PermissionError("o outro ganhou")

    monkeypatch.setattr(Path, "replace", travado)
    gravar_atomico(destino, b"meu", outro_igual_basta=True)
    assert destino.read_bytes() == b"do outro" and pausas == []
    assert [p.name for p in pasta.iterdir()] == ["icone.png"]


def test_outro_igual_basta_ainda_levanta_sem_destino(pasta, monkeypatch):
    def travado(self, alvo):
        raise PermissionError("disco")

    monkeypatch.setattr(Path, "replace", travado)
    with pytest.raises(OSError):
        gravar_atomico(pasta / "icone.png", b"meu", outro_igual_basta=True)
    assert list(pasta.iterdir()) == []


def test_temporarios_tem_nomes_unicos(pasta, monkeypatch):
    nomes = []
    original = Path.replace

    def espiar(self, alvo):
        nomes.append(self.name)
        return original(self, alvo)

    monkeypatch.setattr(Path, "replace", espiar)
    gravar_atomico(pasta / "x.json", "1")
    gravar_atomico(pasta / "x.json", "2")
    assert len(set(nomes)) == 2 and all(n.endswith(".tmp") for n in nomes)


def _replace_que_falha(monkeypatch, erro, vezes):
    chamadas = []
    original = Path.replace

    def trocar(self, alvo):
        chamadas.append(1)
        if len(chamadas) <= vezes:
            raise erro
        return original(self, alvo)

    monkeypatch.setattr(Path, "replace", trocar)
    return chamadas


def test_permission_error_passageiro_e_repetido(pasta, monkeypatch, pausas):
    chamadas = _replace_que_falha(monkeypatch, PermissionError("em uso"), 2)
    gravar_atomico(pasta / "x.json", "novo")
    assert (pasta / "x.json").read_text() == "novo" and len(chamadas) == 3 and len(pausas) == 2
    assert [p.name for p in pasta.iterdir()] == ["x.json"]


def test_permission_error_sempre_levanta_depois_das_tentativas(pasta, monkeypatch, pausas):
    chamadas = _replace_que_falha(monkeypatch, PermissionError("em uso"), 99)
    with pytest.raises(PermissionError):
        gravar_atomico(pasta / "x.json", "novo")
    assert len(chamadas) == modulo._TENTATIVAS
    assert sum(pausas) < 0.5
    assert list(pasta.iterdir()) == []


def test_outro_oserror_nao_repete(pasta, monkeypatch, pausas):
    chamadas = _replace_que_falha(monkeypatch, OSError(28, "disco cheio"), 99)
    with pytest.raises(OSError):
        gravar_atomico(pasta / "x.json", "novo")
    assert len(chamadas) == 1 and pausas == []


def test_conteudo_chega_ao_disco_antes_da_troca(pasta, monkeypatch):
    passos = []
    fsync, replace = os.fsync, Path.replace
    monkeypatch.setattr(os, "fsync", lambda fd: (passos.append(("fsync", os.fstat(fd).st_size)), fsync(fd)))
    monkeypatch.setattr(Path, "replace", lambda self, alvo: (passos.append("troca"), replace(self, alvo))[1])
    gravar_atomico(pasta / "a.json", "{}")
    (pasta / "capa.png").write_bytes(b"1234")
    copiar_atomico(pasta / "capa.png", pasta / "b.png")
    assert passos == [("fsync", 2), "troca", ("fsync", 4), "troca"]


def test_trocar_insistindo_espera_o_destino_soltar(pasta, monkeypatch, pausas):
    (pasta / "novo.part").write_text("novo")
    (pasta / "x.exe").write_text("antigo")
    _replace_que_falha(monkeypatch, PermissionError("em uso"), 2)
    trocar_insistindo(pasta / "novo.part", pasta / "x.exe")
    assert (pasta / "x.exe").read_text() == "novo" and len(pausas) == 2
    assert not (pasta / "novo.part").exists()


def test_trocar_que_nao_deu_mantem_os_dois_arquivos(pasta, monkeypatch):
    (pasta / "novo.part").write_text("novo")
    (pasta / "x.exe").write_text("antigo")
    _replace_que_falha(monkeypatch, PermissionError("em uso"), 99)
    with pytest.raises(PermissionError):
        trocar_insistindo(pasta / "novo.part", pasta / "x.exe")
    assert (pasta / "novo.part").read_text() == "novo" and (pasta / "x.exe").read_text() == "antigo"


def _unlink_que_falha(monkeypatch, vezes):
    original, chamadas = Path.unlink, []

    def apagar(self, missing_ok=False):
        chamadas.append(1)
        if len(chamadas) <= vezes:
            raise PermissionError("em uso")
        original(self, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", apagar)


def test_apagar_insistindo(pasta, monkeypatch, pausas):
    alvo = pasta / "a.json"
    alvo.write_text("{}")
    _unlink_que_falha(monkeypatch, 2)
    apagar_insistindo(alvo)
    assert not alvo.exists() and len(pausas) == 2
    apagar_insistindo(alvo)  # já não existe: não é erro


def test_apagar_preso_de_vez_levanta(pasta, monkeypatch):
    alvo = pasta / "a.json"
    alvo.write_text("{}")
    _unlink_que_falha(monkeypatch, 99)
    with pytest.raises(PermissionError):
        apagar_insistindo(alvo)
    assert alvo.exists()


def test_copiar_atomico_troca_o_destino_e_mantem_a_origem(pasta, monkeypatch, pausas):
    (pasta / "nova.png").write_bytes(b"nova")
    destino = pasta / "capas" / "jogo.png"
    destino.parent.mkdir()
    destino.write_bytes(b"velha")
    _replace_que_falha(monkeypatch, PermissionError("em uso"), 1)
    copiar_atomico(pasta / "nova.png", destino)
    assert destino.read_bytes() == b"nova" and (pasta / "nova.png").read_bytes() == b"nova" and len(pausas) == 1
    assert [p.name for p in destino.parent.iterdir()] == ["jogo.png"]


def test_copiar_atomico_sem_a_origem_mantem_o_destino(pasta):
    destino = pasta / "jogo.png"
    destino.write_bytes(b"velha")
    with pytest.raises(FileNotFoundError):
        copiar_atomico(pasta / "sumiu.png", destino)
    assert destino.read_bytes() == b"velha"
    assert [p.name for p in pasta.iterdir()] == ["jogo.png"]


@pytest.mark.parametrize("cabe", [True, False])
def test_arquivo_preso_de_verdade(pasta, monkeypatch, cabe):
    """O Windows recusa a troca com o destino aberto; as novas tentativas passam quando ele é fechado."""
    destino = pasta / "x.json"
    destino.write_text("antigo")
    aberto = destino.open("rb")
    monkeypatch.setattr(modulo.time, "sleep", lambda _s: aberto.close() if cabe else None)
    try:
        if cabe:
            gravar_atomico(destino, "novo")
        else:
            with pytest.raises(PermissionError):
                gravar_atomico(destino, "novo")
    finally:
        aberto.close()
    assert destino.read_text() == ("novo" if cabe else "antigo")
