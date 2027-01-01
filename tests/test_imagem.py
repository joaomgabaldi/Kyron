# test_imagem.py
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""O teto de dimensões e a conferência das imagens que vêm de fora, e a limpeza das pastas delas."""

import io
import os

import pytest
from PIL import Image

from kyron import shared
from kyron.utils import cor_da_capa, desfoque, imagem, limpeza_de_cache
from kyron.utils.save_cover import convert_cover


def _png(largura, altura):
    saida = io.BytesIO()
    Image.new("RGB", (largura, altura), "red").save(saida, "PNG")
    return saida.getvalue()


def test_imagem_boa_devolve_o_tamanho():
    assert imagem.conferir(_png(30, 20)) == (30, 20)


@pytest.mark.parametrize("conteudo", [b"", b"<html>login</html>", _png(300, 300)[:200]])
def test_o_que_nao_e_imagem_inteira_e_recusado(conteudo):
    with pytest.raises(imagem.ImagemInvalida):
        imagem.conferir(conteudo)


def test_imagem_grande_demais_e_recusada_pelo_cabecalho(tmp_path, monkeypatch):
    monkeypatch.setattr(imagem, "MAX_PIXELS", 100)
    with pytest.raises(imagem.ImagemInvalida):
        imagem.conferir(_png(20, 20))
    capa = tmp_path / "capa.png"
    capa.write_bytes(_png(20, 20))
    assert convert_cover(capa) is None
    assert desfoque.calcular(capa) is None
    assert cor_da_capa.dominante(capa) is None


def _arquivo(pasta, nome, idade, tamanho=10):
    pasta.mkdir(parents=True, exist_ok=True)
    caminho = pasta / nome
    caminho.write_bytes(b"x" * tamanho)
    os.utime(caminho, (1_000_000 - idade, 1_000_000 - idade))
    return caminho


def test_poda_os_mais_antigos_e_nunca_o_que_esta_em_uso(tmp_path):
    pasta = tmp_path / "cache"
    recente = pasta / "recente.png"
    em_andamento = pasta / "b.png.456.tmp"
    usado, velho, novo = (_arquivo(pasta, n, i) for n, i in (("usado.png", 900), ("velho.png", 500), ("novo.png", 1)))
    parcial = _arquivo(pasta, "a.png.123.tmp", 1)
    limpeza_de_cache.podar(pasta, {"usado"}, teto=20)
    for arquivo in (recente, em_andamento):  # de um jogo que entrou, ou de um download que corre, depois de lida a lista
        arquivo.write_bytes(b"x" * 10)
    assert (usado.exists(), velho.exists(), novo.exists(), parcial.exists()) == (True, False, True, False)
    limpeza_de_cache.podar(pasta, {"usado"}, teto=0)
    assert (usado.exists(), novo.exists()) == (True, False)
    assert recente.exists() and em_andamento.exists()


def test_dentro_do_teto_nada_sai(tmp_path):
    velho = _arquivo(tmp_path / "cache", "velho.png", 500)
    limpeza_de_cache.podar(tmp_path / "cache", set())
    limpeza_de_cache.podar(tmp_path / "nao_existe", set())
    assert velho.exists()


def test_capas_e_icones_em_uso_ficam(monkeypatch):
    import hashlib  # noqa: PLC0415

    from kyron.conquistas import catalogo, historico  # noqa: PLC0415
    from kyron.playstation import capas, dados  # noqa: PLC0415

    podadas = {}
    monkeypatch.setattr(limpeza_de_cache, "podar", lambda pasta, em_uso: podadas.update({pasta.name: em_uso}))
    monkeypatch.setattr(historico, "fonte", lambda game_id: "steam:440" if game_id == "g1" else None)
    info = catalogo.ConquistaInfo("A", "A", "", "https://x/a.jpg", "https://x/b.jpg", False)
    catalogo.guardar("440", catalogo.Catalogo((info,), 1, False))
    monkeypatch.setattr(dados, "guardados", lambda: {"titulos": {"c:1": {"imagem": "https://sony/c.png"}}})

    limpeza_de_cache.podar_imagens({"g1", "g2"})

    assert podadas["icones"] == {hashlib.sha1(u.encode()).hexdigest() for u in ("https://x/a.jpg", "https://x/b.jpg")}
    assert podadas["playstation"] == {"g1", "g2", capas.nome("https://sony/c.png")}

    podadas.clear()
    monkeypatch.setattr(dados, "guardados", lambda: None)
    limpeza_de_cache.podar_imagens(set())
    assert "playstation" not in podadas
    assert shared.conquistas_cache_dir.is_dir()
