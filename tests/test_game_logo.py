# test_game_logo.py
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""When a cached logo lookup is worth repeating: a hit is kept for good, only a miss is asked again after ``MISS_TTL_SECONDS``, and a locked entry (the user's own pick) never expires or gets overwritten."""

import json
import time

import pytest

from kyron import shared
from kyron.utils import game_logo


@pytest.fixture(autouse=True)
def sgdb_key(schema):
    """Without a key there is nothing to ask, so every lookup answers no."""
    schema["sgdb-key"] = "test-key"
    return schema


@pytest.fixture
def sidecar():
    # The default name has to match `make_game`'s, or every lookup reads as a
    # rename — which is itself one of the behaviours under test below.
    def writer(game_id, name="Test Game", filename=None, locked=False, age=0):
        shared.logos_dir.mkdir(parents=True, exist_ok=True)
        if filename:
            (shared.logos_dir / filename).write_bytes(b"logo")
        (shared.logos_dir / f"{game_id}.json").write_text(
            json.dumps(
                {
                    "name": name,
                    "file": filename,
                    "timestamp": int(time.time()) - age,
                    "locked": locked,
                }
            ),
            encoding="utf-8",
        )

    return writer


def test_a_fresh_hit_is_not_looked_up_again(make_game, sidecar):
    sidecar("shortcuts_1", filename="shortcuts_1.png", age=60)
    assert game_logo.logo_lookup_needed(make_game(game_id="shortcuts_1")) is False


A_YEAR = 365 * 24 * 60 * 60


def test_an_old_hit_is_kept_for_good(make_game, sidecar):
    """O logo que está na tela fica: um acerto de um ano atrás não é buscado de novo nem deixa de valer."""
    sidecar("shortcuts_1", filename="shortcuts_1.png", age=A_YEAR)
    game = make_game(game_id="shortcuts_1")
    assert game_logo.logo_lookup_needed(game) is False
    assert game_logo.cached_logo_path(game) is not None


def test_an_old_miss_is_looked_up_again(make_game, sidecar):
    """Só o "sem logo" envelhece: arte nova no SteamGridDB ainda chega."""
    sidecar("shortcuts_1", filename=None, age=game_logo.MISS_TTL_SECONDS + 60)
    assert game_logo.logo_lookup_needed(make_game(game_id="shortcuts_1")) is True


def test_a_zerado_keeps_its_logo_past_the_expiry(make_game, sidecar):
    """Uma tumba nunca busca de novo, então a validade só apagaria o logo."""
    sidecar("shortcuts_1", filename="shortcuts_1.png", age=A_YEAR)
    game = make_game(game_id="shortcuts_1", removed=True, status="beaten")
    assert game_logo.cached_logo_path(game) is not None


def test_a_zerado_keeps_its_logo_after_a_rename(make_game, sidecar):
    """O zerado já passou pela biblioteca com o título acertado e nunca busca de novo: descartar o logo pelo nome só o apagaria."""
    sidecar("shortcuts_1", name="Nome antigo", filename="shortcuts_1.png", age=60)
    game = make_game(
        game_id="shortcuts_1", name="Nome novo", removed=True, status="beaten"
    )
    assert game_logo.cached_logo_path(game) is not None


def test_a_locked_hit_never_expires(make_game, sidecar):
    """The user decided this one; the ranking does not get a second vote."""
    sidecar(
        "shortcuts_1",
        filename="shortcuts_1.png",
        locked=True,
        age=A_YEAR * 10,
    )
    assert game_logo.logo_lookup_needed(make_game(game_id="shortcuts_1")) is False


def test_a_locked_title_choice_never_expires(make_game, sidecar):
    """"Use the title instead" is stored as a locked lookup with no image."""
    sidecar("shortcuts_1", filename=None, locked=True, age=10**9)
    game = make_game(game_id="shortcuts_1")

    assert game_logo.logo_lookup_needed(game) is False
    assert game_logo.logo_choice(game) == "title"


def test_a_locked_entry_survives_a_rename(make_game, sidecar):
    """A renamed game re-asks — unless the user already answered."""
    sidecar("shortcuts_1", name="Halo", filename="shortcuts_1.png", locked=True)
    assert (
        game_logo.logo_lookup_needed(
            make_game(game_id="shortcuts_1", name="Halo Infinite")
        )
        is False
    )


def test_an_automatic_entry_does_not_survive_a_rename(make_game, sidecar):
    """A wrong logo is worse than none: the asset was matched against the old title."""
    sidecar("shortcuts_1", name="Halo", filename="shortcuts_1.png")
    assert (
        game_logo.logo_lookup_needed(
            make_game(game_id="shortcuts_1", name="Halo Infinite")
        )
        is True
    )


def test_a_hit_whose_file_vanished_expires_on_the_miss_clock(make_game, sidecar):
    """The user emptied the cache; waiting weeks to notice is wrong."""
    sidecar("shortcuts_1", filename=None, age=game_logo.MISS_TTL_SECONDS + 60)
    assert game_logo.logo_lookup_needed(make_game(game_id="shortcuts_1")) is True


def test_a_fresh_miss_is_not_retried(make_game, sidecar):
    sidecar("shortcuts_1", filename=None, age=60)
    assert game_logo.logo_lookup_needed(make_game(game_id="shortcuts_1")) is False


def test_no_sidecar_means_ask(make_game):
    assert game_logo.logo_lookup_needed(make_game(game_id="shortcuts_1")) is True


def test_no_api_key_means_never_ask(make_game, schema):
    """The text title is the whole feature when there is nothing to ask with."""
    schema["sgdb-key"] = ""
    assert game_logo.logo_lookup_needed(make_game(game_id="shortcuts_1")) is False


@pytest.mark.parametrize("flag", ["blacklisted", "removed"])
def test_hidden_games_are_never_looked_up(make_game, flag):
    game = make_game(game_id="shortcuts_1", **{flag: True})
    assert game_logo.logo_lookup_needed(game) is False


def test_a_transient_failure_does_not_overwrite_a_good_hit(make_game, sidecar):
    """A miss written over a hit is how a working logo disappears; asserted through the reader."""
    sidecar("shortcuts_1", filename="shortcuts_1.png", age=60)
    game = make_game(game_id="shortcuts_1")
    before = game_logo.cached_logo_path(game)

    # A failed fetch records nothing, so the sidecar is untouched.
    assert game_logo.logo_lookup_needed(game) is False
    assert game_logo.cached_logo_path(game) == before
    assert before is not None


def test_a_corrupt_timestamp_is_treated_as_expired(make_game):
    """Unreadable is not the same as fresh."""
    shared.logos_dir.mkdir(parents=True, exist_ok=True)
    (shared.logos_dir / "shortcuts_1.json").write_text(
        json.dumps({"name": "Halo", "file": "x.png", "timestamp": "not a number"}),
        encoding="utf-8",
    )
    assert game_logo.logo_lookup_needed(make_game(game_id="shortcuts_1")) is True


def test_an_oversized_candidate_is_not_usable():
    """O ranking desempata para o maior e o loader de PNG decodifica inteiro na thread principal: um candidato desmedido é pulado."""
    huge = {"url": "https://x/logo.png", "width": 15000, "height": 8000}
    fine = {"url": "https://x/logo.png", "width": 1280, "height": 480}

    assert game_logo.pick_logo([huge, fine]) is fine
    assert game_logo.pick_logo([huge]) is None


def test_an_oversized_cached_file_is_not_loaded():
    """O mesmo teto para o arquivo local (dimensões lidas sem decodificar)."""
    from PIL import Image

    shared.logos_dir.mkdir(parents=True, exist_ok=True)
    path = shared.logos_dir / "wide.png"
    Image.new("RGB", (game_logo.MAX_SOURCE_DIMENSION + 1, 10), "white").save(path)

    assert game_logo.load_logo(path) is None


def test_load_logo_devolve_caminho_e_largura():
    from PIL import Image

    shared.logos_dir.mkdir(parents=True, exist_ok=True)
    path = shared.logos_dir / "wide.png"
    Image.new("RGBA", (400, 100), "white").save(path)

    assert game_logo.load_logo(path) == (path, 288)
    assert game_logo.load_logo(shared.logos_dir / "ausente.png") is None


def test_load_logo_arquivo_ilegivel(tmp_path):
    ruim = tmp_path / "ruim.png"
    ruim.write_bytes(b"nao e imagem")
    assert game_logo.load_logo(ruim) is None


def test_game_logo_sem_gi():
    import subprocess
    import sys
    from pathlib import Path

    codigo = (
        "import builtins, sys; builtins._ = lambda m: m; "
        "import kyron.utils.game_logo, kyron.utils.desfoque; "
        "assert 'gi' not in sys.modules"
    )
    subprocess.run([sys.executable, "-c", codigo], check=True, cwd=Path(__file__).resolve().parent.parent)


def _logo(tmp_path, nome="logo.png", tamanho=(90, 30)):
    from PIL import Image  # noqa: PLC0415

    caminho = tmp_path / nome
    Image.new("RGB", tamanho, "white").save(caminho)
    return caminho


@pytest.fixture
def remoto(monkeypatch, tmp_path):
    """O SteamGridDB com um logo só; `baixar` devolve os bytes dele."""
    from types import SimpleNamespace  # noqa: PLC0415

    estado = SimpleNamespace(baixar=_logo(tmp_path).read_bytes)
    monkeypatch.setattr(game_logo.SgdbHelper, "get_game_id", lambda *_a: 1)
    monkeypatch.setattr(game_logo.SgdbHelper, "get_logos", lambda *_a: [{"url": "https://x/l.png"}])
    monkeypatch.setattr(game_logo, "download_bytes", lambda *_a, **_k: estado.baixar())
    return estado


def test_logo_baixado_e_gravado(make_game, remoto):
    jogo = make_game()
    assert game_logo.fetch_logo(jogo) == shared.logos_dir / f"{jogo.game_id}.png"
    assert game_logo.logo_lookup_needed(jogo) is False


@pytest.mark.parametrize("falha", ["sumiu", "disco", "escolha"])
def test_logo_escolhido_que_nao_grava_mantem_o_anterior(app_dirs, tmp_path, monkeypatch, make_game, falha):
    jogo = make_game()
    game_logo.save_manual_logo(jogo.game_id, "J", _logo(tmp_path))
    novo = _logo(tmp_path, "novo.jpg")

    def cheio(*_a, **_k):
        raise OSError(28, "disco cheio")

    if falha == "sumiu":
        novo.unlink()
    else:
        monkeypatch.setattr(game_logo, "copiar_atomico" if falha == "disco" else "gravar_atomico", cheio)
    assert game_logo.save_manual_logo(jogo.game_id, "J", novo) is None
    assert game_logo.cached_logo_path(jogo) == app_dirs.logos / f"{jogo.game_id}.png"


def test_usar_o_titulo_que_nao_grava_levanta_e_mantem_o_logo(app_dirs, tmp_path, monkeypatch, make_game):
    jogo = make_game()
    game_logo.save_manual_logo(jogo.game_id, "J", _logo(tmp_path))

    def cheio(*_a, **_k):
        raise OSError(28, "disco cheio")

    monkeypatch.setattr(game_logo, "gravar_atomico", cheio)
    with pytest.raises(OSError):
        game_logo.use_title_instead(jogo.game_id, "J")
    assert game_logo.logo_choice(jogo) == "manual"


def test_usar_o_titulo_tira_o_logo(tmp_path, make_game):
    jogo = make_game()
    game_logo.save_manual_logo(jogo.game_id, "J", _logo(tmp_path))
    game_logo.use_title_instead(jogo.game_id, "J")
    assert game_logo.logo_choice(jogo) == "title"
    assert [p.suffix for p in shared.logos_dir.iterdir()] == [".json"]


def test_resposta_que_nao_e_do_site_nao_vira_sem_logo_por_uma_semana(monkeypatch, make_game):
    from types import SimpleNamespace  # noqa: PLC0415

    from kyron.utils import steamgriddb  # noqa: PLC0415

    def json_de_portal():
        raise ValueError

    monkeypatch.setattr(steamgriddb, "get_capped", lambda *_a, **_k: SimpleNamespace(status_code=200, json=json_de_portal))
    jogo = make_game()
    assert game_logo.fetch_logo(jogo) is None
    assert game_logo.logo_lookup_needed(jogo) is True


def test_jogo_que_o_site_nao_conhece_vira_sem_logo(monkeypatch, make_game):
    from kyron.utils.steamgriddb import SgdbGameNotFound  # noqa: PLC0415

    def nao_ha(*_a):
        raise SgdbGameNotFound

    monkeypatch.setattr(game_logo.SgdbHelper, "get_game_id", nao_ha)
    jogo = make_game()
    assert game_logo.fetch_logo(jogo) is None
    assert game_logo.logo_lookup_needed(jogo) is False


def test_pagina_de_erro_no_lugar_do_logo_mantem_o_atual(make_game, remoto):
    jogo = make_game()
    bom = game_logo.fetch_logo(jogo)
    conteudo = bom.read_bytes()
    remoto.baixar = lambda: b"<html>portal</html>"
    assert game_logo.fetch_logo(jogo) == bom
    assert bom.read_bytes() == conteudo


def test_logo_escolhido_durante_o_download_fica(make_game, remoto, tmp_path):
    jogo = make_game()
    meu, bom = _logo(tmp_path, "meu.jpg"), remoto.baixar
    remoto.baixar = lambda: game_logo.save_manual_logo(jogo.game_id, jogo.name, meu) and bom()
    assert game_logo.fetch_logo(jogo).suffix == ".jpg"
    assert game_logo.logo_choice(jogo) == "manual"


def test_escolha_de_logo_que_nao_pode_ser_lida_nao_e_substituida(make_game, remoto, sidecar, monkeypatch):
    jogo = make_game()
    sidecar(jogo.game_id, filename=f"{jogo.game_id}.png", locked=True)

    def presa(_caminho):
        raise PermissionError(13, "preso")

    monkeypatch.setattr(game_logo, "ler_json", presa)
    assert game_logo.logo_lookup_needed(jogo) is False
    game_logo.fetch_logo(jogo)
    assert (shared.logos_dir / f"{jogo.game_id}.png").read_bytes() == b"logo"
