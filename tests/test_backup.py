# test_backup.py
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""O backup como retrato completo do app: a pasta de dados e as configurações
num .zip, restaurado com o app fechado (`agendar` + `aplicar_pendente`)."""

import _winapi
import builtins
import errno
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from kyron import shared
from kyron.saves import backup_de_saves
from kyron.store.managers import async_manager
from kyron.utils import backup, copias_da_importacao, session_log

_PASTAS_DO_APP = (
    "app_dir", "games_dir", "covers_dir", "logos_dir", "wallpapers_dir", "log_dir",
    "fitas_dir", "conquistas_dir", "conquistas_cache_dir", "capas_animadas_dir",
    "contas_dir", "fitas_arquivo", "tuya_conta_arquivo",
)


@pytest.fixture(autouse=True)
def _app_isolado(tmp_path, monkeypatch, app_dirs):
    """A pasta do app dentro de ``tmp_path/app``, com as configurações de verdade.

    O conftest põe ``app_dir`` no próprio ``tmp_path``, e a restauração cria irmãs dele (``.anterior``,
    ``.restaurando``, ``.lixo``) em ``tmp_path.parent``, compartilhada por todos os testes da sessão. Um nível a mais
    e as irmãs ficam na pasta deste teste, sem varrer o que ele guarda ao lado (o backup exportado, os schemas).
    """
    raiz = tmp_path / "app"
    for nome in _PASTAS_DO_APP:
        monkeypatch.setattr(shared, nome, raiz / getattr(shared, nome).relative_to(tmp_path))
    for pasta in (shared.games_dir, shared.covers_dir, shared.logos_dir,
                  shared.wallpapers_dir, shared.log_dir):
        pasta.mkdir(parents=True)
        # As do conftest, vazias e agora fora do app.
        (tmp_path / pasta.name).rmdir()


# Backup completo (.zip)


def test_an_old_json_backup_is_not_a_full_backup(tmp_path) -> None:
    old = tmp_path / "antigo.zip"
    with zipfile.ZipFile(old, "w") as archive:
        archive.writestr("backup.json", json.dumps({"version": 2, "games": {}}))
    with pytest.raises(ValueError):
        backup.validar(old)


def test_a_setting_the_schema_does_not_accept_falls_back_to_default(schema, state_schema) -> None:
    """Um valor editado à mão com tipo errado, ou fora das opções do schema,
    volta ao padrão em vez de ser gravado; o resto do backup entra; a chave
    que o backup não tem também volta ao padrão."""
    main, state = schema, state_schema
    main["library-rows"] = 2
    main.set_boolean("gamepad-rumble", False)
    main.set_boolean("gamepad", True)
    state.set_string("sort-mode", "a-z")
    backup.aplicar_configuracoes(
        {
            "settings": {"library-rows": "três", "sgdb": True, "gamepad-rumble": "sim"},
            "state": {"sort-mode": "inexistente"},
        }
    )
    assert main.get_uint("library-rows") == 0
    assert main.get_boolean("sgdb") is True
    assert main.get_boolean("gamepad-rumble") is True
    assert main.get_boolean("gamepad") is False
    assert state.get_string("sort-mode") == "last_played"


def test_a_setting_removed_from_the_schema_is_ignored(schema) -> None:
    """Backup de uma versão que ainda tinha "Capa inicia o jogo"."""
    main = schema
    backup.aplicar_configuracoes(
        {"settings": {"cover-launches-game": True, "sgdb": True}, "state": {}}
    )
    assert main.get_boolean("sgdb") is True


# Exportar e validar


def _sobrou(pasta):
    """Se ``pasta`` ainda guarda alguma coisa. No Windows, o antivírus ou o indexador seguram uma pasta recém-gravada
    por alguns milissegundos e a remoção deixa a pasta já vazia: o que importa é que não sobre dado nela."""
    return pasta.exists() and any(pasta.iterdir())


def _encher_pasta_do_app():
    (shared.games_dir / "shortcuts_1.json").write_text(
        json.dumps({"game_id": "shortcuts_1", "source": "shortcuts", "name": "Jogo"}),
        encoding="utf-8",
    )
    (shared.games_dir / "imported_1.json").write_text(
        json.dumps({"game_id": "imported_1", "source": "imported", "name": "Manual"}),
        encoding="utf-8",
    )
    (shared.games_dir / "shortcuts_1.json.tmp").write_text("sobra", encoding="utf-8")
    (shared.covers_dir / "shortcuts_1.tiff").write_bytes(b"capa")
    (shared.logos_dir / "shortcuts_1.png").write_bytes(b"logo")
    (shared.wallpapers_dir / "shortcuts_1.jpg").write_bytes(b"parede")
    shared.fitas_dir.mkdir(exist_ok=True)
    (shared.fitas_dir / "shortcuts_1.json").write_text("{}", encoding="utf-8")
    shared.fitas_arquivo.write_text('{"fitas": []}', encoding="utf-8")
    shared.tuya_conta_arquivo.write_text("{}", encoding="utf-8")
    (shared.app_dir / "sessions.jsonl").write_text("", encoding="utf-8")
    (shared.log_dir / "cartridges.log").write_text("log", encoding="utf-8")


def _exportar_e_avisar(tmp_path):
    """Exporta e devolve o destino e o aviso de `exportar`."""
    destino = tmp_path / "saida" / "backup.zip"
    destino.parent.mkdir()
    aviso = backup.exportar(
        destino, {"settings": {"sgdb": True}, "state": {"sort-mode": "a-z"}}
    )
    return destino, aviso


def _exportar(tmp_path):
    return _exportar_e_avisar(tmp_path)[0]


def test_exportar_leva_a_capa_apng(tmp_path):
    _encher_pasta_do_app()
    (shared.covers_dir / "imported_1.apng").write_bytes(b"capa animada")

    with zipfile.ZipFile(_exportar(tmp_path)) as arquivo:
        assert "covers/imported_1.apng" in arquivo.namelist()


def test_exportar_leva_a_pasta_do_app_e_as_configuracoes(tmp_path):
    _encher_pasta_do_app()
    destino = _exportar(tmp_path)
    with zipfile.ZipFile(destino) as arquivo:
        nomes = set(arquivo.namelist())
        manifesto = json.loads(arquivo.read("configuracoes.json"))
    assert nomes == {
        "configuracoes.json",
        "games/shortcuts_1.json",
        "games/imported_1.json",
        "covers/shortcuts_1.tiff",
        "logos/shortcuts_1.png",
        "wallpapers/shortcuts_1.jpg",
        "fitas/shortcuts_1.json",
        "fitas.json",
        "tuya_conta.json",
        "sessions.jsonl",
    }
    assert manifesto["version"] == backup.VERSAO
    assert manifesto["settings"] == {"sgdb": True}
    assert manifesto["state"] == {"sort-mode": "a-z"}


def test_backup_inclui_playstation(tmp_path):
    _encher_pasta_do_app()
    (shared.app_dir / "playstation.json").write_text('{"versao": 1}', encoding="utf-8")
    (shared.app_dir / "playstation_sessions.jsonl").write_text("", encoding="utf-8")

    with zipfile.ZipFile(_exportar(tmp_path)) as arquivo:
        nomes = set(arquivo.namelist())
    assert {"playstation.json", "playstation_sessions.jsonl"} <= nomes


def test_backup_leva_as_copias(tmp_path):
    _encher_pasta_do_app()
    shared.capas_animadas_dir.mkdir(parents=True)
    (shared.capas_animadas_dir / "g1_200x300.webp").write_bytes(b"copia")
    (shared.capas_animadas_dir / "g1_200x300.webp.tmp").write_bytes(b"sobra")

    destino = _exportar(tmp_path)

    with zipfile.ZipFile(destino) as arquivo:
        nomes = arquivo.namelist()
    assert "cache/capas_animadas/g1_200x300.webp" in nomes
    assert not any(nome.endswith(".tmp") for nome in nomes)
    # Uma pasta aninhada não pode tornar o próprio backup inválido.
    assert backup.validar(destino)["version"] == backup.VERSAO


def test_restaurar_traz_as_copias_de_volta(tmp_path, monkeypatch):
    aplicadas = _preparar_restauracao(tmp_path, monkeypatch, com_copias=True)

    assert backup.aplicar_pendente() is True

    assert aplicadas
    assert (shared.capas_animadas_dir / "g1_200x300.webp").read_bytes() == b"copia"


def test_exportar_deixa_de_fora_o_agendado_e_as_pendencias(tmp_path):
    _encher_pasta_do_app()
    (shared.app_dir / "restaurar.zip").write_bytes(b"zip")
    (shared.app_dir / "restauracao_pendente.json").write_text("{}", encoding="utf-8")
    with zipfile.ZipFile(_exportar(tmp_path)) as arquivo:
        nomes = arquivo.namelist()
    assert "restaurar.zip" not in nomes
    assert "restauracao_pendente.json" not in nomes
    assert not any(nome.startswith("logs/") for nome in nomes)


def test_configuracoes_levam_a_pasta_de_atalhos_e_o_monitor():
    assert backup._filtrar_chaves(
        ["shortcuts-location", "session-monitor", "session-wallpaper-saved", "fita-estado-anterior"]
    ) == ["shortcuts-location", "session-monitor"]


def _zip(caminho, entradas):
    with zipfile.ZipFile(caminho, "w") as arquivo:
        for nome, conteudo in entradas.items():
            arquivo.writestr(nome, conteudo)
    return caminho


_MANIFESTO = json.dumps({"version": backup.VERSAO, "settings": {}, "state": {}})


@pytest.mark.parametrize(
    "nome",
    ["../fora.json", "/games/x.json", "games/../x.json", "games\\..\\x.json", "C:x.json",
     "games/x.exe", "outra/x.json", "games/sub/x.json", "logs/cartridges.log",
     "cache/x.webp", "cache/capas_animadas/x.exe", "cache/capas_animadas/sub/x.webp",
     "cache/capas_animadas/../x.webp"],
)
def test_validar_recusa_nome_inesperado(tmp_path, nome):
    caminho = _zip(tmp_path / "b.zip", {"configuracoes.json": _MANIFESTO, nome: "x"})
    with pytest.raises(backup.BackupInvalido):
        backup.validar(caminho)


def test_validar_recusa_o_formato_4(tmp_path):
    antigo = json.dumps({"version": 4, "settings": {}, "jogos": {}})
    with pytest.raises(backup.BackupInvalido):
        backup.validar(_zip(tmp_path / "b.zip", {"backup.json": antigo}))
    with pytest.raises(backup.BackupInvalido):
        backup.validar(_zip(tmp_path / "c.zip", {"configuracoes.json": antigo}))


def test_validar_recusa_entrada_corrompida(tmp_path):
    _encher_pasta_do_app()
    destino = _exportar(tmp_path)
    dados = bytearray(destino.read_bytes())
    posicao = dados.find(b"capa")
    dados[posicao] ^= 0xFF
    destino.write_bytes(bytes(dados))
    with pytest.raises(backup.BackupInvalido):
        backup.validar(destino)


def test_validar_aceita_o_que_exportar_grava(tmp_path):
    _encher_pasta_do_app()
    assert backup.validar(_exportar(tmp_path))["version"] == backup.VERSAO


# Os saves no backup


def _guardar_saves(raiz, jogo="X", mapping="mapping", backup_1="save"):
    (raiz / jogo).mkdir(parents=True, exist_ok=True)
    (raiz / jogo / "mapping.yaml").write_text(mapping, encoding="utf-8")
    (raiz / jogo / "backup-1.zip").write_bytes(backup_1.encode())


def _exportar_avisando(tmp_path):
    avisos = []
    destino = tmp_path / "saida" / "backup.zip"
    destino.parent.mkdir()
    backup.exportar(destino, {"settings": {}, "state": {}}, progresso=lambda: avisos.append(1))
    with zipfile.ZipFile(destino) as arquivo:
        return avisos, arquivo.namelist()


def test_exportar_avisa_o_progresso_a_cada_arquivo(tmp_path):
    _encher_pasta_do_app()
    _guardar_saves(shared.app_dir / "saves")
    avisos, nomes = _exportar_avisando(tmp_path)
    # Um aviso por arquivo gravado (o manifesto não conta); os dois saves cabem num bloco cada.
    assert len(nomes) > 3
    assert len(avisos) == len(nomes) - 1


def test_exportar_avisa_o_progresso_a_cada_bloco_do_save(tmp_path, monkeypatch):
    monkeypatch.setattr(backup, "_BLOCO", 4)
    _guardar_saves(shared.app_dir / "saves", backup_1="0123456789")  # 10 bytes: 3 blocos; o mapping (7 bytes), 2
    avisos, nomes = _exportar_avisando(tmp_path)
    assert len(nomes) == 3
    assert len(avisos) == 3 + 2


def test_exportar_na_fila_da_trava_avisa_o_progresso(tmp_path, monkeypatch):
    """Esperar a trava dos saves (presa pelo Ludusavi por minutos) também conta como progresso."""
    monkeypatch.setattr(backup, "_ESPERA_DA_TRAVA_S", 0.02)
    avisos, destino = [], tmp_path / "backup.zip"
    thread = threading.Thread(
        target=backup.exportar, args=(destino, {"settings": {}, "state": {}}, lambda: avisos.append(1)), daemon=True
    )
    trava = backup_de_saves.trava_dos_saves()
    with trava:
        thread.start()
        fim = time.monotonic() + 5
        while len(avisos) < 3 and time.monotonic() < fim:
            time.sleep(0.01)
        assert len(avisos) >= 3 and thread.is_alive()
    thread.join(5)
    assert not thread.is_alive() and destino.is_file()
    assert not trava.locked()


def test_exporta_saves_da_pasta_padrao(tmp_path):
    _guardar_saves(shared.app_dir / "saves")
    with zipfile.ZipFile(_exportar(tmp_path)) as arquivo:
        nomes = set(arquivo.namelist())
    assert {"saves/X/mapping.yaml", "saves/X/backup-1.zip"} <= nomes


def test_exporta_saves_de_pasta_fora(tmp_path):
    fora = tmp_path / "meus_saves"
    _guardar_saves(fora)
    shared.schema.set_string("pasta-dos-saves", str(fora))
    with zipfile.ZipFile(_exportar(tmp_path)) as arquivo:
        nomes = set(arquivo.namelist())
    assert {"saves/X/mapping.yaml", "saves/X/backup-1.zip"} <= nomes


def test_exporta_so_o_que_validar_aceita_dos_saves(tmp_path):
    saves = shared.app_dir / "saves"
    _guardar_saves(saves)
    (saves / "X" / "lixo.txt").write_text("x", encoding="utf-8")
    (saves / "X" / "sub").mkdir()
    (saves / "X" / "sub" / "a.zip").write_bytes(b"x")
    (saves / "solto.zip").write_bytes(b"x")
    destino = _exportar(tmp_path)
    with zipfile.ZipFile(destino) as arquivo:
        saves_no_zip = {n for n in arquivo.namelist() if n.startswith("saves/")}
        compressao = {i.filename: i.compress_type for i in arquivo.infolist()}
    assert saves_no_zip == {"saves/X/mapping.yaml", "saves/X/backup-1.zip"}
    # O .zip já vem comprimido; o texto do mapping, não.
    assert compressao["saves/X/backup-1.zip"] == zipfile.ZIP_STORED
    assert compressao["saves/X/mapping.yaml"] == zipfile.ZIP_DEFLATED
    assert backup.validar(destino)["version"] == backup.VERSAO


def test_exporta_so_as_pastas_de_jogo_com_mapping(tmp_path):
    """A pasta dos saves pode ser a raiz do OneDrive: subpasta sem `mapping.yaml`
    não é save e não vai para o backup, mesmo com um .zip dentro."""
    fora = tmp_path / "OneDrive"
    _guardar_saves(fora)
    (fora / "Fotos").mkdir()
    (fora / "Fotos" / "ferias.zip").write_bytes(b"x")
    (fora / "notas.txt").write_text("x", encoding="utf-8")
    shared.schema.set_string("pasta-dos-saves", str(fora))
    with zipfile.ZipFile(_exportar(tmp_path)) as arquivo:
        saves_no_zip = {n for n in arquivo.namelist() if n.startswith("saves/")}
    assert saves_no_zip == {"saves/X/mapping.yaml", "saves/X/backup-1.zip"}


def _sem_saves_no_zip(destino):
    with zipfile.ZipFile(destino) as arquivo:
        assert not any(n.startswith("saves/") for n in arquivo.namelist())
    assert backup.validar(destino)["version"] == backup.VERSAO


def test_pasta_dos_saves_sumiu_exporta_sem_saves(tmp_path):
    _encher_pasta_do_app()
    shared.schema.set_string("pasta-dos-saves", str(tmp_path / "apagada"))
    destino, aviso = _exportar_e_avisar(tmp_path)
    assert aviso == "ausente"
    _sem_saves_no_zip(destino)


def test_exportar_com_pasta_padrao_ausente_nao_avisa(tmp_path):
    assert not (shared.app_dir / "saves").exists()
    assert _exportar_e_avisar(tmp_path)[1] is None


def test_exportar_com_saves_nao_avisa(tmp_path):
    fora = tmp_path / "meus_saves"
    _guardar_saves(fora)
    shared.schema.set_string("pasta-dos-saves", str(fora))
    assert _exportar_e_avisar(tmp_path)[1] is None


def test_exportar_com_pasta_escolhida_sem_saves_avisa(tmp_path):
    """Existe, mas não tem nenhuma pasta de jogo do Ludusavi (só o que não é do app)."""
    fora = tmp_path / "OneDrive"
    (fora / "Fotos").mkdir(parents=True)
    (fora / "Fotos" / "ferias.zip").write_bytes(b"x")
    shared.schema.set_string("pasta-dos-saves", str(fora))
    destino, aviso = _exportar_e_avisar(tmp_path)
    assert aviso == "vazia"
    _sem_saves_no_zip(destino)


def test_exportar_pula_a_juncao_da_pasta_escolhida(tmp_path, monkeypatch):
    """A raiz escolhida pode ser Documentos, cujas junções antigas ("Minhas Músicas"…) negam
    acesso: junção não é jogo do Ludusavi e nem é consultada, então o save de verdade sai."""
    fora = tmp_path / "Documentos"
    _guardar_saves(fora)
    alvo = tmp_path / "Musicas"
    alvo.mkdir()
    juncao = fora / "Minhas Músicas"
    _winapi.CreateJunction(str(alvo), str(juncao))
    assert juncao.is_junction()
    shared.schema.set_string("pasta-dos-saves", str(fora))
    stat = Path.stat

    def stat_(self, *args, **kwargs):
        if self.parent == juncao:
            raise PermissionError(13, "Acesso negado")
        return stat(self, *args, **kwargs)

    monkeypatch.setattr(Path, "stat", stat_)

    destino, aviso = _exportar_e_avisar(tmp_path)

    assert aviso is None
    with zipfile.ZipFile(destino) as arquivo:
        saves_no_zip = {n for n in arquivo.namelist() if n.startswith("saves/")}
    assert saves_no_zip == {"saves/X/mapping.yaml", "saves/X/backup-1.zip"}
    juncao.rmdir()


def test_exportar_com_pasta_padrao_sem_saves_nao_avisa(tmp_path):
    (shared.app_dir / "saves").mkdir(parents=True)
    assert _exportar_e_avisar(tmp_path)[1] is None


def test_pasta_que_aparece_depois_da_checagem_nao_entra_pela_metade(tmp_path, monkeypatch):
    """O aviso e o conteúdo do .zip contam a mesma história: a pasta é lida uma vez, e
    ausente nessa leitura é "ausente" e sem saves, mesmo que ela apareça logo em seguida
    (nem a listagem nem o aviso podem lê-la de novo)."""
    fora = tmp_path / "meus_saves"
    shared.schema.set_string("pasta-dos-saves", str(fora))
    is_dir = Path.is_dir
    criada = []

    def aparece_depois(self):
        resultado = is_dir(self)
        if self == fora and not criada:
            criada.append(True)
            _guardar_saves(fora)
        return resultado

    monkeypatch.setattr(Path, "is_dir", aparece_depois)
    destino, aviso = _exportar_e_avisar(tmp_path)
    assert aviso == "ausente"
    _sem_saves_no_zip(destino)


def test_pasta_que_some_depois_da_checagem_e_ausente_e_nao_vazia(tmp_path, monkeypatch):
    """Existia na checagem e sumiu antes da listagem: fora de alcance é "ausente"."""
    fora = tmp_path / "meus_saves"
    fora.mkdir()
    shared.schema.set_string("pasta-dos-saves", str(fora))
    is_dir = Path.is_dir

    def some_depois(self):
        resultado = is_dir(self)
        if self == fora and resultado:
            shutil.rmtree(fora)
        return resultado

    monkeypatch.setattr(Path, "is_dir", some_depois)
    destino, aviso = _exportar_e_avisar(tmp_path)
    assert aviso == "ausente"
    _sem_saves_no_zip(destino)


@pytest.mark.parametrize("nome", ["mapping.yaml", "backup-1.zip"], ids=["mapping", "arquivo"])
def test_exportar_com_leitura_que_falha_num_save_nao_o_deixa_de_fora(tmp_path, monkeypatch, nome):
    """Um erro de leitura (rede, acesso negado) ao olhar um save não é "isto não é um
    save": a exportação falha, em vez de sair sem ele com "Backup exportado"."""
    saves = shared.app_dir / "saves"
    _guardar_saves(saves, "A")
    _guardar_saves(saves, "B")
    stat = Path.stat

    def stat_(self, *args, **kwargs):
        if self.name == nome and self.parent.name == "B":
            raise PermissionError(13, "Acesso negado")
        return stat(self, *args, **kwargs)

    monkeypatch.setattr(Path, "stat", stat_)

    erro = _exportar_que_falha(tmp_path)

    assert isinstance(erro, backup.SavesInacessiveis)
    assert isinstance(erro.__cause__, PermissionError)


def test_exportar_com_a_pasta_que_some_no_meio_falha(tmp_path, monkeypatch):
    """A pasta escolhida some (pen drive, rede) depois da checagem: nenhum .zip pela
    metade sai com "Backup exportado"."""
    fora = tmp_path / "meus_saves"
    _guardar_saves(fora)
    shared.schema.set_string("pasta-dos-saves", str(fora))
    copiar = backup._incluir_save

    def some_e_copia(arquivo, caminho, nome, progresso):
        shutil.rmtree(fora)
        copiar(arquivo, caminho, nome, progresso)

    monkeypatch.setattr(backup, "_incluir_save", some_e_copia)

    erro = _exportar_que_falha(tmp_path)

    assert isinstance(erro, backup.SavesInacessiveis)
    assert isinstance(erro.__cause__, FileNotFoundError)


def _abrir_save_que_falha(monkeypatch, erro, ao_ler=False):
    """Ler um arquivo de `saves/` falha com ``erro``: ao abrir ou, com ``ao_ler``, no meio da leitura."""
    abrir = builtins.open
    saves = shared.app_dir / "saves"

    class Leitura:
        def __init__(self, real):
            self.real = real

        def read(self, *_args):
            raise erro

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            self.real.close()

    def open_(arquivo, modo="r", *args, **kwargs):
        if isinstance(arquivo, (str, os.PathLike)) and Path(arquivo).parent.parent == saves:
            if not ao_ler:
                raise erro
            return Leitura(abrir(arquivo, modo, *args, **kwargs))
        return abrir(arquivo, modo, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", open_)


def _gravacao_dos_saves_que_falha(monkeypatch, erro):
    """Gravar um arquivo de `saves/` no .zip de destino falha com ``erro``."""
    abrir = zipfile.ZipFile.open

    class Gravacao:
        def write(self, _bloco):
            raise erro

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

    def open_(self, name, mode="r", *args, **kwargs):
        if mode == "w" and str(getattr(name, "filename", name)).startswith("saves/"):
            return Gravacao()
        return abrir(self, name, mode, *args, **kwargs)

    monkeypatch.setattr(zipfile.ZipFile, "open", open_)


def _exportar_que_falha(tmp_path):
    """A pasta de destino fica sem o backup e sem o `.tmp`."""
    destino = tmp_path / "saida" / "backup.zip"
    destino.parent.mkdir()
    with pytest.raises(Exception) as excecao:
        backup.exportar(destino, {"settings": {}, "state": {}})
    assert list(destino.parent.iterdir()) == []
    return excecao.value


@pytest.mark.parametrize("ao_ler", [False, True], ids=["ao_abrir", "no_meio_da_leitura"])
def test_exportar_com_save_ilegivel_levanta_saves_inacessiveis(tmp_path, monkeypatch, ao_ler):
    _encher_pasta_do_app()
    _guardar_saves(shared.app_dir / "saves")
    _abrir_save_que_falha(monkeypatch, PermissionError(13, "Acesso negado"), ao_ler)

    erro = _exportar_que_falha(tmp_path)

    assert isinstance(erro, backup.SavesInacessiveis)
    assert isinstance(erro.__cause__, PermissionError)


def test_exportar_com_pasta_dos_saves_ilegivel_levanta_saves_inacessiveis(tmp_path, monkeypatch):
    """Listar a pasta (um OneDrive sem conexão) também conta, não só ler um arquivo."""
    def listar(_pasta):
        raise PermissionError(13, "Acesso negado")

    (shared.app_dir / "saves").mkdir(parents=True)
    monkeypatch.setattr(backup, "_entradas_dos_saves", listar)

    assert isinstance(_exportar_que_falha(tmp_path), backup.SavesInacessiveis)


def test_exportar_com_disco_cheio_nao_culpa_os_saves(tmp_path, monkeypatch):
    """Falta de espaço no destino é erro de gravação: a mensagem de antes, do destino."""
    _guardar_saves(shared.app_dir / "saves")
    _gravacao_dos_saves_que_falha(monkeypatch, OSError(errno.ENOSPC, "Sem espaço"))

    erro = _exportar_que_falha(tmp_path)

    assert not isinstance(erro, backup.SavesInacessiveis)
    assert erro.errno == errno.ENOSPC


def test_exportar_com_outro_erro_de_gravacao_nao_culpa_os_saves(tmp_path, monkeypatch):
    """Rede caindo no meio da gravação do destino, por exemplo: o erro não é dos saves."""
    _guardar_saves(shared.app_dir / "saves")
    _gravacao_dos_saves_que_falha(monkeypatch, OSError(errno.EIO, "Erro de E/S"))

    erro = _exportar_que_falha(tmp_path)

    assert not isinstance(erro, backup.SavesInacessiveis)
    assert erro.errno == errno.EIO


def test_exportar_com_pasta_de_jogo_que_some_na_listagem_falha(tmp_path, monkeypatch):
    """A pasta de um jogo some entre `saves_em` e a leitura dela: a pasta dos saves ficou
    fora de alcance, não o destino."""
    saves = shared.app_dir / "saves"
    _guardar_saves(saves)
    listar = backup.pasta_dos_saves.saves_em

    def lista_e_apaga(raiz, *args):
        jogos = listar(raiz, *args)
        shutil.rmtree(saves / "X")
        return jogos

    monkeypatch.setattr(backup.pasta_dos_saves, "saves_em", lista_e_apaga)

    erro = _exportar_que_falha(tmp_path)

    assert isinstance(erro, backup.SavesInacessiveis)
    assert isinstance(erro.__cause__, FileNotFoundError)


def test_exportar_com_save_que_sumiu_no_meio_falha(tmp_path, monkeypatch):
    """Apagado entre a listagem e a leitura: com a trava dos saves nada some de forma
    legítima, então o backup não sai sem ele em silêncio."""
    saves = shared.app_dir / "saves"
    _guardar_saves(saves)
    listar = backup._entradas_dos_saves

    def lista_e_apaga(pasta):
        entradas = listar(pasta)
        (saves / "X" / "backup-1.zip").unlink()
        return entradas

    monkeypatch.setattr(backup, "_entradas_dos_saves", lista_e_apaga)

    erro = _exportar_que_falha(tmp_path)

    assert isinstance(erro, backup.SavesInacessiveis)
    assert isinstance(erro.__cause__, FileNotFoundError)


def test_exporta_save_com_data_anterior_a_1980(tmp_path):
    """O formato zip não representa a data: o arquivo entra com 1980, em vez de abortar tudo."""
    _guardar_saves(shared.app_dir / "saves")
    os.utime(shared.app_dir / "saves" / "X" / "backup-1.zip", (0, 0))

    with zipfile.ZipFile(_exportar(tmp_path)) as arquivo:
        assert arquivo.getinfo("saves/X/backup-1.zip").date_time == (1980, 1, 1, 0, 0, 0)


@pytest.mark.parametrize("nome", ["saves/X/mapping.yaml", "saves/X/a.zip", "saves/X/A.ZIP"])
def test_valida_nomes_de_saves(tmp_path, nome):
    caminho = _zip(tmp_path / "b.zip", {"configuracoes.json": _MANIFESTO, nome: "x"})
    assert backup.validar(caminho)["version"] == backup.VERSAO


@pytest.mark.parametrize(
    "nome",
    ["saves/a.zip", "saves/mapping.yaml", "saves/X/Y/a.zip", "saves/X/a.exe",
     "saves/../a.zip", "saves/X/outro.yaml", "saves/X/.a.zip", "saves/X/",
     "/saves/X/a.zip", "saves2/X/a.zip"],
)
def test_recusa_nomes_de_saves_inesperados(tmp_path, nome):
    caminho = _zip(tmp_path / "b.zip", {"configuracoes.json": _MANIFESTO, nome: "x"})
    with pytest.raises(backup.BackupInvalido):
        backup.validar(caminho)


def test_sem_limite_de_tamanho(tmp_path, monkeypatch):
    """Um save de jogo pode ter gigabytes: o tamanho não invalida o backup."""
    monkeypatch.setattr(backup.shutil, "disk_usage", lambda _p: SimpleNamespace(free=10**12))
    caminho = tmp_path / "b.zip"
    with zipfile.ZipFile(caminho, "w") as arquivo:
        arquivo.writestr("configuracoes.json", _MANIFESTO)
        arquivo.writestr("saves/X/a.zip", "x")
        # Declarada no cabeçalho com 600 MB, sem escrever os 600 MB.
        arquivo.filelist[-1].file_size = 600 * 1024 * 1024
    assert backup.validar(caminho)["version"] == backup.VERSAO


def test_aceita_versao_5(tmp_path):
    antigo = json.dumps({"version": 5, "settings": {}, "state": {}})
    assert backup.validar(_zip(tmp_path / "b.zip", {"configuracoes.json": antigo}))["version"] == 5


def test_recusa_versao_futura(tmp_path):
    futuro = json.dumps({"version": backup.VERSAO + 1, "settings": {}, "state": {}})
    with pytest.raises(backup.BackupInvalido):
        backup.validar(_zip(tmp_path / "b.zip", {"configuracoes.json": futuro}))


def test_marca_do_assistente_fica_fora_do_backup():
    assert backup._filtrar_chaves(["assistente-concluido", "sgdb"]) == ["sgdb"]


def test_pasta_dos_saves_nao_vai_nas_configuracoes():
    assert backup._filtrar_chaves(["pasta-dos-saves", "sgdb"]) == ["sgdb"]
    assert "pasta-dos-saves" not in backup.ler_configuracoes()["settings"]


def test_restaura_saves_na_padrao_e_zera_a_chave(tmp_path, monkeypatch):
    fora = tmp_path / "meus_saves"
    _guardar_saves(fora, mapping="do backup")
    shared.schema.set_string("pasta-dos-saves", str(fora))
    _preparar_restauracao(tmp_path, monkeypatch)
    # Depois do backup, a pasta de fora muda: a restauração não pode tocá-la.
    (fora / "X" / "mapping.yaml").write_text("de depois", encoding="utf-8")
    (fora / "Y").mkdir()

    assert backup.aplicar_pendente() is True

    padrao = shared.app_dir / "saves"
    assert (padrao / "X" / "mapping.yaml").read_text("utf-8") == "do backup"
    assert (padrao / "X" / "backup-1.zip").read_bytes() == b"save"
    assert shared.schema.get_string("pasta-dos-saves") == ""
    assert (fora / "X" / "mapping.yaml").read_text("utf-8") == "de depois"
    assert (fora / "Y").is_dir()


def test_restaurar_com_saves_e_pasta_fora_guarda_a_pasta_desfeita(tmp_path, monkeypatch):
    monkeypatch.setattr(backup, "pasta_dos_saves_desfeita", None)
    fora = tmp_path / "meus_saves"
    _guardar_saves(fora)
    shared.schema.set_string("pasta-dos-saves", str(fora))
    _preparar_restauracao(tmp_path, monkeypatch)

    assert backup.aplicar_pendente() is True

    assert shared.schema.get_string("pasta-dos-saves") == ""
    assert backup.pasta_dos_saves_desfeita == str(fora)


def test_restaurar_com_saves_sem_pasta_escolhida_nao_guarda_pasta_desfeita(tmp_path, monkeypatch):
    monkeypatch.setattr(backup, "pasta_dos_saves_desfeita", None)
    _guardar_saves(shared.app_dir / "saves")
    _preparar_restauracao(tmp_path, monkeypatch)

    assert backup.aplicar_pendente() is True

    assert backup.pasta_dos_saves_desfeita is None


def test_restaurar_sem_saves_no_backup_nao_guarda_pasta_desfeita(tmp_path, monkeypatch):
    """A pasta escolhida continua valendo: não há o que avisar."""
    monkeypatch.setattr(backup, "pasta_dos_saves_desfeita", None)
    monkeypatch.setattr(backup, "aplicar_configuracoes", lambda _c: None)
    monkeypatch.setattr(backup, "ler_configuracoes", lambda: {"settings": {}, "state": {}})
    fora = tmp_path / "meus_saves"
    _guardar_saves(fora)
    shared.schema.set_string("pasta-dos-saves", str(fora))
    _backup_sem_saves(tmp_path, 5)

    assert backup.aplicar_pendente() is True

    assert backup.pasta_dos_saves_desfeita is None


def test_restauracao_que_falha_nao_guarda_pasta_desfeita(tmp_path, monkeypatch):
    monkeypatch.setattr(backup, "pasta_dos_saves_desfeita", None)
    fora = tmp_path / "meus_saves"
    _guardar_saves(fora)
    shared.schema.set_string("pasta-dos-saves", str(fora))
    _preparar_restauracao(tmp_path, monkeypatch)
    monkeypatch.setattr(backup, "aplicar_configuracoes", lambda _c: 1 / 0)

    assert backup.aplicar_pendente() is False

    assert shared.schema.get_string("pasta-dos-saves") == str(fora)
    assert backup.pasta_dos_saves_desfeita is None


def test_pasta_desfeita_de_uma_restauracao_nao_vale_na_seguinte(monkeypatch):
    monkeypatch.setattr(backup, "pasta_dos_saves_desfeita", "D:/Velha")

    assert backup.aplicar_pendente() is None

    assert backup.pasta_dos_saves_desfeita is None


def test_restauracao_que_falha_nao_mexe_na_pasta_dos_saves(tmp_path, monkeypatch):
    fora = tmp_path / "meus_saves"
    _guardar_saves(fora)
    shared.schema.set_string("pasta-dos-saves", str(fora))
    aplicadas = _preparar_restauracao(tmp_path, monkeypatch)
    _guardar_saves(shared.app_dir / "saves", mapping="de antes")

    def aplicar(configuracoes):
        aplicadas.append(configuracoes)
        if configuracoes["settings"] != {"antes": 1}:
            raise OSError("registro travado")

    monkeypatch.setattr(backup, "aplicar_configuracoes", aplicar)

    assert backup.aplicar_pendente() is False

    assert shared.schema.get_string("pasta-dos-saves") == str(fora)
    assert (shared.app_dir / "saves" / "X" / "mapping.yaml").read_text("utf-8") == "de antes"


def _backup_sem_saves(tmp_path, versao):
    """Um backup agendado sem nenhuma entrada `saves/` (todo o da versão 5)."""
    manifesto = json.dumps({"version": versao, "settings": {"sgdb": True}, "state": {}})
    origem = _zip(
        tmp_path / "sem_saves.zip",
        {"configuracoes.json": manifesto, "games/shortcuts_1.json": "{}"},
    )
    backup.agendar(origem)


@pytest.mark.parametrize("versao", [5, 6])
def test_backup_sem_saves_deixa_os_saves_atuais(tmp_path, monkeypatch, versao):
    monkeypatch.setattr(backup, "aplicar_configuracoes", lambda _c: None)
    monkeypatch.setattr(backup, "ler_configuracoes", lambda: {"settings": {}, "state": {}})
    _guardar_saves(shared.app_dir / "saves", mapping="atual")
    _backup_sem_saves(tmp_path, versao)

    assert backup.aplicar_pendente() is True

    assert (shared.app_dir / "saves" / "X" / "mapping.yaml").read_text("utf-8") == "atual"
    assert [p.name for p in shared.games_dir.iterdir()] == ["shortcuts_1.json"]
    # Nada do mecanismo da troca sobra na pasta do app.
    assert not (shared.app_dir / backup._SAVES_FICAM).exists()


def test_backup_sem_saves_mantem_a_pasta_escolhida(tmp_path, monkeypatch):
    monkeypatch.setattr(backup, "aplicar_configuracoes", lambda _c: None)
    monkeypatch.setattr(backup, "ler_configuracoes", lambda: {"settings": {}, "state": {}})
    fora = tmp_path / "meus_saves"
    _guardar_saves(fora)
    shared.schema.set_string("pasta-dos-saves", str(fora))
    _backup_sem_saves(tmp_path, 5)

    assert backup.aplicar_pendente() is True

    assert shared.schema.get_string("pasta-dos-saves") == str(fora)
    assert (fora / "X" / "mapping.yaml").is_file()


def test_backup_com_saves_continua_substituindo_a_pasta_padrao(tmp_path, monkeypatch):
    _guardar_saves(shared.app_dir / "saves", mapping="do backup")
    _preparar_restauracao(tmp_path, monkeypatch)
    _guardar_saves(shared.app_dir / "saves", jogo="Z")
    (shared.app_dir / "saves" / "X" / "mapping.yaml").write_text("de depois", encoding="utf-8")

    assert backup.aplicar_pendente() is True

    saves = shared.app_dir / "saves"
    assert sorted(p.name for p in saves.iterdir()) == ["X"]
    assert (saves / "X" / "mapping.yaml").read_text("utf-8") == "do backup"


def test_falha_na_restauracao_sem_saves_no_backup_mantem_os_saves(tmp_path, monkeypatch):
    aplicadas = []
    monkeypatch.setattr(backup, "ler_configuracoes", lambda: {"settings": {"antes": 1}, "state": {}})

    def aplicar(configuracoes):
        aplicadas.append(configuracoes)
        if configuracoes["settings"] != {"antes": 1}:
            raise OSError("registro travado")

    monkeypatch.setattr(backup, "aplicar_configuracoes", aplicar)
    _guardar_saves(shared.app_dir / "saves", mapping="atual")
    (shared.games_dir / "atual.json").write_text("{}", encoding="utf-8")
    _backup_sem_saves(tmp_path, 5)

    assert backup.aplicar_pendente() is False

    assert (shared.app_dir / "saves" / "X" / "mapping.yaml").read_text("utf-8") == "atual"
    assert [p.name for p in shared.games_dir.iterdir()] == ["atual.json"]
    assert aplicadas[-1] == {"settings": {"antes": 1}, "state": {}}
    assert not (shared.app_dir / backup._SAVES_FICAM).exists()


def test_queda_no_meio_da_troca_sem_saves_no_backup_nao_apaga_os_saves(tmp_path, monkeypatch):
    """Depois da marca de que tudo saiu, a limpeza apaga o que veio do backup;
    os saves nunca saíram, então ficam."""
    _preparar_restauracao(tmp_path, monkeypatch)
    anterior = shared.app_dir.with_name(shared.app_dir.name + ".anterior")
    anterior.mkdir()
    shared.games_dir.replace(anterior / "games")
    (anterior / ".completo").write_text("", encoding="utf-8")
    (anterior / backup._SAVES_FICAM).write_text("", encoding="utf-8")
    (shared.app_dir / "games").mkdir()
    (shared.app_dir / "games" / "do_backup.json").write_text("{}", encoding="utf-8")
    _guardar_saves(shared.app_dir / "saves", mapping="atual")
    (shared.app_dir / "restaurar.zip").unlink()

    assert backup.aplicar_pendente() is None

    assert (shared.app_dir / "saves" / "X" / "mapping.yaml").read_text("utf-8") == "atual"
    assert [p.name for p in shared.games_dir.iterdir()] == ["atual.json"]
    assert not (shared.app_dir / backup._SAVES_FICAM).exists()


def _temporario_que_some(monkeypatch):
    """Na listagem da pasta do app, um temporário que já sumiu ao ser tocado —
    como o ``RESTAURAR.ZIP.tmp`` que o antivírus cria e apaga logo depois."""
    listar = Path.iterdir

    def iterdir(pasta):
        yield from listar(pasta)
        if pasta == shared.app_dir:
            yield pasta / "RESTAURAR.ZIP.tmp"

    monkeypatch.setattr(type(shared.app_dir), "iterdir", iterdir)


def test_queda_no_meio_da_troca_com_temporario_que_some_recupera(tmp_path, monkeypatch):
    _preparar_restauracao(tmp_path, monkeypatch)
    anterior = shared.app_dir.with_name(shared.app_dir.name + ".anterior")
    anterior.mkdir()
    shared.games_dir.replace(anterior / "games")
    (anterior / ".completo").write_text("", encoding="utf-8")
    (shared.app_dir / "games").mkdir()
    (shared.app_dir / "games" / "do_backup.json").write_text("{}", encoding="utf-8")
    (shared.app_dir / "restaurar.zip").unlink()
    _temporario_que_some(monkeypatch)

    assert backup.aplicar_pendente() is None

    assert [p.name for p in shared.games_dir.iterdir()] == ["atual.json"]


def test_aplicar_pendente_com_temporario_que_some_restaura(tmp_path, monkeypatch):
    _preparar_restauracao(tmp_path, monkeypatch)
    _temporario_que_some(monkeypatch)

    assert backup.aplicar_pendente() is True

    assert sorted(p.name for p in shared.games_dir.iterdir()) == ["imported_1.json", "shortcuts_1.json"]


def test_aplicar_pendente_com_falha_ao_mover_dado_que_ficou_nao_o_apaga(tmp_path, monkeypatch):
    """`FileNotFoundError` com o item ainda no lugar (no Windows, um caminho
    longo demais) não é um temporário que sumiu: a troca para antes de apagar."""
    _preparar_restauracao(tmp_path, monkeypatch)
    mover = Path.replace

    def replace(origem, destino):
        if origem.name == "games" and destino.parent.name.endswith(".anterior"):
            raise FileNotFoundError(3, "caminho não encontrado", str(destino))
        return mover(origem, destino)

    monkeypatch.setattr(type(shared.app_dir), "replace", replace)

    assert backup.aplicar_pendente() is False

    assert [p.name for p in shared.games_dir.iterdir()] == ["atual.json"]


def test_exportar_espera_a_trava_dos_saves(tmp_path):
    """Um backup de save em andamento não pode entrar pela metade no backup do app."""
    _guardar_saves(shared.app_dir / "saves")
    terminou = threading.Event()

    def exportar():
        _exportar(tmp_path)
        terminou.set()

    with backup_de_saves.trava_dos_saves():
        thread = threading.Thread(target=exportar, daemon=True)
        thread.start()
        assert not terminou.wait(0.5)
    assert terminou.wait(10)
    thread.join()


def test_pasta_ludusavi_fica(tmp_path, monkeypatch):
    _preparar_restauracao(tmp_path, monkeypatch)
    (shared.app_dir / "ludusavi").mkdir()
    (shared.app_dir / "ludusavi" / "config.yaml").write_text("config", encoding="utf-8")

    assert backup.aplicar_pendente() is True

    assert (shared.app_dir / "ludusavi" / "config.yaml").read_text("utf-8") == "config"


# Restaurar


def test_agendar_copia_para_a_pasta_do_app(tmp_path):
    origem = _zip(tmp_path / "b.zip", {"configuracoes.json": _MANIFESTO})
    backup.agendar(origem)
    assert (shared.app_dir / "restaurar.zip").read_bytes() == origem.read_bytes()
    assert origem.is_file()


def test_cancelar_agendado_desfaz_o_agendamento(tmp_path):
    backup.cancelar_agendado()  # sem nada agendado, não faz nada
    backup.agendar(_zip(tmp_path / "b.zip", {"configuracoes.json": _MANIFESTO}))
    backup.cancelar_agendado()
    assert not (shared.app_dir / "restaurar.zip").exists()
    assert backup.aplicar_pendente() is None


def test_aplicar_pendente_sem_nada_agendado():
    assert backup.aplicar_pendente() is None


def _preparar_restauracao(tmp_path, monkeypatch, com_copias=False):
    """Exporta um backup, troca a pasta do app por outra biblioteca e agenda."""
    aplicadas = []
    monkeypatch.setattr(backup, "aplicar_configuracoes", aplicadas.append)
    monkeypatch.setattr(
        backup, "ler_configuracoes", lambda: {"settings": {"antes": 1}, "state": {}}
    )
    _encher_pasta_do_app()
    if com_copias:
        shared.capas_animadas_dir.mkdir(parents=True)
        (shared.capas_animadas_dir / "g1_200x300.webp").write_bytes(b"copia")
    destino = _exportar(tmp_path)
    if com_copias:
        (shared.capas_animadas_dir / "g1_200x300.webp").unlink()
    for arquivo in shared.games_dir.iterdir():
        arquivo.unlink()
    (shared.games_dir / "atual.json").write_text("{}", encoding="utf-8")
    backup.agendar(destino)
    return aplicadas


def test_aplicar_pendente_troca_tudo_e_cria_as_pendencias(tmp_path, monkeypatch):
    from kyron.utils import restauracao  # noqa: PLC0415

    aplicadas = _preparar_restauracao(tmp_path, monkeypatch)

    assert backup.aplicar_pendente() is True

    assert sorted(p.name for p in shared.games_dir.iterdir()) == [
        "imported_1.json", "shortcuts_1.json"
    ]
    assert (shared.log_dir / "cartridges.log").read_text("utf-8") == "log"
    assert not (shared.app_dir / "restaurar.zip").exists()
    assert not (shared.app_dir / "configuracoes.json").exists()
    assert not _sobrou(shared.app_dir.with_name(shared.app_dir.name + ".anterior"))
    assert not _sobrou(shared.app_dir.with_name(shared.app_dir.name + ".restaurando"))
    assert aplicadas[-1]["settings"] == {"sgdb": True}
    assert restauracao.ids() == frozenset({"shortcuts_1"})


def test_restaurar_marca_os_comandos_a_conferir(tmp_path, monkeypatch):
    """O comando de um jogo do backup pode ter sido escrito por outra pessoa."""
    monkeypatch.setattr(backup, "aplicar_configuracoes", lambda _c: None)
    _encher_pasta_do_app()
    (shared.games_dir / "imported_1.json").write_text(
        json.dumps({"game_id": "imported_1", "source": "imported", "name": "M", "executable": "x", "inis": ["C:/a.ini"]}),
        encoding="utf-8",
    )
    destino = _exportar(tmp_path)
    for arquivo in shared.games_dir.iterdir():
        arquivo.unlink()
    backup.agendar(destino)

    assert backup.aplicar_pendente() is True

    dados = json.loads((shared.games_dir / "imported_1.json").read_text("utf-8"))
    assert dados["comando_a_conferir"] is True
    assert dados["inis"] is None


def test_restaurar_mantem_a_conta_microsoft_deste_pc(tmp_path, monkeypatch):
    """A pasta `contas` é desta máquina e deste usuário do Windows (o DPAPI não
    abre em outro PC): restaurar um backup não a leva nem a apaga."""
    _preparar_restauracao(tmp_path, monkeypatch)
    shared.contas_dir.mkdir()
    (shared.contas_dir / "microsoft.json").write_text('{"gamertag": "Jogador"}', encoding="utf-8")

    assert backup.aplicar_pendente() is True

    assert (shared.contas_dir / "microsoft.json").read_text("utf-8") == '{"gamertag": "Jogador"}'
    assert sorted(p.name for p in shared.games_dir.iterdir()) == ["imported_1.json", "shortcuts_1.json"]


def test_aplicar_pendente_que_falha_devolve_tudo(tmp_path, monkeypatch):
    aplicadas = _preparar_restauracao(tmp_path, monkeypatch)

    def aplicar(configuracoes):
        # Falha só com as do backup; as de antes, na volta atrás, gravam.
        aplicadas.append(configuracoes)
        if configuracoes["settings"] != {"antes": 1}:
            raise OSError("registro travado")

    monkeypatch.setattr(backup, "aplicar_configuracoes", aplicar)

    assert backup.aplicar_pendente() is False

    assert [p.name for p in shared.games_dir.iterdir()] == ["atual.json"]
    assert not (shared.app_dir / "restauracao_pendente.json").exists()
    assert not (shared.app_dir / "restaurar.zip").exists()
    assert not _sobrou(shared.app_dir.with_name(shared.app_dir.name + ".anterior"))
    # As configurações de antes voltam ao registro.
    assert aplicadas[-1] == {"settings": {"antes": 1}, "state": {}}


def test_queda_no_meio_da_troca_e_recuperada(tmp_path, monkeypatch):
    """Uma abertura que acha `.anterior` devolve os dados de antes."""
    _preparar_restauracao(tmp_path, monkeypatch)
    anterior = shared.app_dir.with_name(shared.app_dir.name + ".anterior")
    anterior.mkdir()
    shared.games_dir.replace(anterior / "games")
    (anterior / ".completo").write_text("", encoding="utf-8")
    (shared.app_dir / "games").mkdir()
    (shared.app_dir / "games" / "do_backup.json").write_text("{}", encoding="utf-8")
    (shared.app_dir / "restaurar.zip").unlink()

    assert backup.aplicar_pendente() is None

    assert [p.name for p in shared.games_dir.iterdir()] == ["atual.json"]
    assert not _sobrou(anterior)


def test_falha_ao_apagar_a_pasta_anterior_nao_apaga_o_que_voltou(tmp_path, monkeypatch):
    """A volta atrás devolve os dados e, ao apagar `.anterior`, o antivírus
    segura um arquivo. Na abertura seguinte, o que voltou não pode ser tomado
    por dado do backup e apagado."""
    aplicadas = _preparar_restauracao(tmp_path, monkeypatch)

    def aplicar(configuracoes):
        aplicadas.append(configuracoes)
        if configuracoes["settings"] != {"antes": 1}:
            raise OSError("registro travado")

    monkeypatch.setattr(backup, "aplicar_configuracoes", aplicar)
    rmtree_original = shutil.rmtree

    def rmtree_que_trava(caminho, *args, **kwargs):
        if str(caminho).endswith(".anterior") and Path(caminho).exists():
            raise OSError("arquivo em uso")
        return rmtree_original(caminho, *args, **kwargs)

    with monkeypatch.context() as travado:
        travado.setattr(shutil, "rmtree", rmtree_que_trava)
        travado.setattr(backup, "sleep", lambda _s: None)
        assert backup.aplicar_pendente() is False

    # Mesmo sem conseguir apagar `.anterior`, as configurações de antes voltam.
    assert aplicadas[-1] == {"settings": {"antes": 1}, "state": {}}
    assert backup.aplicar_pendente() is None
    assert [p.name for p in shared.games_dir.iterdir()] == ["atual.json"]


def test_falha_ao_apagar_a_pasta_anterior_na_abertura_so_registra(tmp_path, monkeypatch):
    """Os dados já voltaram: a pasta vazia que sobrou não derruba a abertura."""
    _preparar_restauracao(tmp_path, monkeypatch)
    anterior = shared.app_dir.with_name(shared.app_dir.name + ".anterior")
    anterior.mkdir()
    shared.games_dir.replace(anterior / "games")
    (shared.app_dir / "restaurar.zip").unlink()
    rmtree_original = shutil.rmtree

    def rmtree_que_trava(caminho, *args, **kwargs):
        if str(caminho).endswith(".anterior"):
            raise OSError("arquivo em uso")
        return rmtree_original(caminho, *args, **kwargs)

    monkeypatch.setattr(shutil, "rmtree", rmtree_que_trava)
    monkeypatch.setattr(backup, "sleep", lambda _s: None)

    assert backup.aplicar_pendente() is None
    assert [p.name for p in shared.games_dir.iterdir()] == ["atual.json"]


def test_pasta_anterior_que_demora_a_esvaziar_e_apagada_na_segunda_tentativa(
    tmp_path, monkeypatch
):
    """O antivírus segura um arquivo por instantes: a remoção insiste."""
    _preparar_restauracao(tmp_path, monkeypatch)
    rmtree_original = shutil.rmtree
    recusas = []

    def rmtree_que_recusa_uma_vez(caminho, *args, **kwargs):
        if str(caminho).endswith(".anterior") and not recusas:
            recusas.append(caminho)
            raise OSError("A pasta não está vazia")
        return rmtree_original(caminho, *args, **kwargs)

    anterior = shared.app_dir.with_name(shared.app_dir.name + ".anterior")
    anterior.mkdir()
    shared.games_dir.replace(anterior / "games")
    (shared.app_dir / "restaurar.zip").unlink()
    monkeypatch.setattr(shutil, "rmtree", rmtree_que_recusa_uma_vez)
    monkeypatch.setattr(backup, "sleep", lambda _s: None)

    assert backup.aplicar_pendente() is None

    assert recusas
    assert [p.name for p in shared.games_dir.iterdir()] == ["atual.json"]
    assert not anterior.exists()


def test_sobra_de_lixo_e_apagada_na_abertura():
    lixo = shared.app_dir.with_name(shared.app_dir.name + ".lixo")
    (lixo / "games").mkdir(parents=True)
    assert backup.aplicar_pendente() is None
    assert not lixo.exists()


def test_restauracao_concluida_nao_e_desfeita_se_a_pasta_antiga_nao_sai(tmp_path, monkeypatch):
    """Antivírus segurando um arquivo trava a renomeação de `.anterior`: a
    abertura seguinte não pode tomá-la por uma troca interrompida."""
    _preparar_restauracao(tmp_path, monkeypatch)
    replace_original = Path.replace

    def replace_que_trava(self, alvo):
        if str(alvo).endswith(".lixo"):
            raise PermissionError("arquivo em uso")
        return replace_original(self, alvo)

    with monkeypatch.context() as travado:
        travado.setattr(Path, "replace", replace_que_trava)
        travado.setattr(shutil, "rmtree", lambda *_a, **_k: None)
        assert backup.aplicar_pendente() is True

    (shared.games_dir / "jogado_depois.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(backup, "aplicar_configuracoes", lambda _c: None)
    monkeypatch.setattr(backup, "ler_configuracoes", lambda: {"settings": {}, "state": {}})

    assert backup.aplicar_pendente() is None
    assert sorted(p.name for p in shared.games_dir.iterdir()) == [
        "imported_1.json", "jogado_depois.json", "shortcuts_1.json"
    ]
    assert not _sobrou(shared.app_dir.with_name(shared.app_dir.name + ".anterior"))


# A restauração na abertura: uma passada pelo zip, com progresso


def test_ha_pendente(tmp_path, monkeypatch):
    assert backup.ha_pendente() is False
    _preparar_restauracao(tmp_path, monkeypatch)
    assert backup.ha_pendente() is True


def test_progresso_da_restauracao_so_cresce_e_termina_em_um(tmp_path, monkeypatch):
    _preparar_restauracao(tmp_path, monkeypatch)
    fracoes = []
    assert backup.aplicar_pendente(fracoes.append) is True
    assert fracoes == sorted(fracoes) and fracoes[-1] == 1.0


def test_progresso_anda_dentro_de_uma_entrada_grande(tmp_path, monkeypatch):
    _encher_pasta_do_app()
    (shared.games_dir / "grande.json").write_bytes(b"x" * (3 * 1024 * 1024))
    destino = _exportar(tmp_path)
    monkeypatch.setattr(backup, "aplicar_configuracoes", lambda _c: None)
    backup.agendar(destino)
    fracoes = []
    assert backup.aplicar_pendente(fracoes.append) is True
    assert len([f for f in fracoes if f < 1.0]) >= 2  # mesmo se a grande for a última entrada


def test_backup_so_com_o_manifesto_vai_a_um(tmp_path, monkeypatch):
    monkeypatch.setattr(backup, "aplicar_configuracoes", lambda _c: None)
    backup.agendar(_zip(tmp_path / "b.zip", {"configuracoes.json": _MANIFESTO}))
    fracoes = []
    assert backup.aplicar_pendente(fracoes.append) is True
    assert fracoes == [1.0]


def test_restauracao_le_cada_entrada_uma_vez_e_sem_testzip(tmp_path, monkeypatch):
    _preparar_restauracao(tmp_path, monkeypatch)
    abertas = []
    abrir = zipfile.ZipFile.open

    def contar(self, nome, *args, **kwargs):
        abertas.append(getattr(nome, "filename", nome))
        return abrir(self, nome, *args, **kwargs)

    monkeypatch.setattr(zipfile.ZipFile, "open", contar)
    monkeypatch.setattr(zipfile.ZipFile, "testzip", lambda self: pytest.fail("testzip na abertura"))
    assert backup.aplicar_pendente() is True
    assert abertas and len(abertas) == len(set(abertas))


def test_byte_trocado_na_restauracao_nao_muda_nada(tmp_path, monkeypatch):
    monkeypatch.setattr(backup, "aplicar_configuracoes", lambda _c: None)
    _encher_pasta_do_app()
    destino = _exportar(tmp_path)
    dados = bytearray(destino.read_bytes())
    dados[dados.find(b"capa")] ^= 0xFF
    destino.write_bytes(bytes(dados))
    for arquivo in shared.games_dir.iterdir():
        arquivo.unlink()
    (shared.games_dir / "atual.json").write_text("{}", encoding="utf-8")
    backup.agendar(destino)
    assert backup.aplicar_pendente() is False
    assert [p.name for p in shared.games_dir.iterdir()] == ["atual.json"]
    assert not _sobrou(shared.app_dir.with_name(shared.app_dir.name + ".restaurando"))


def test_entrada_que_sai_da_pasta_e_recusada(tmp_path, monkeypatch):
    monkeypatch.setattr(backup, "aplicar_configuracoes", lambda _c: None)
    monkeypatch.setattr(backup, "_nome_valido", lambda _n, _e: True)
    backup.agendar(
        _zip(tmp_path / "b.zip", {"configuracoes.json": _MANIFESTO, "../fora.json": "x"})
    )
    assert backup.aplicar_pendente() is False
    assert not (shared.app_dir.parent / "fora.json").exists()


def test_sobra_de_restaurando_que_resiste_uma_vez_nao_impede(tmp_path, monkeypatch):
    """Uma queda deixou `.restaurando`, e o antivírus segura um arquivo dela por
    um instante: a restauração tenta de novo em vez de falhar na hora."""
    _preparar_restauracao(tmp_path, monkeypatch)
    sobra = shared.app_dir.with_name(shared.app_dir.name + ".restaurando")
    (sobra / "games").mkdir(parents=True)
    (sobra / "games" / "velho.json").write_text("{}", encoding="utf-8")
    apagar = shutil.rmtree
    recusas = []

    def rmtree(caminho, *args, **kwargs):
        if Path(caminho) == sobra and not recusas:
            recusas.append(caminho)
            if not kwargs.get("ignore_errors"):
                raise OSError("arquivo em uso")
            return None
        return apagar(caminho, *args, **kwargs)

    monkeypatch.setattr(backup.shutil, "rmtree", rmtree)
    monkeypatch.setattr(backup, "sleep", lambda _s: None)
    assert backup.aplicar_pendente() is True
    assert recusas
    assert not (shared.games_dir / "velho.json").exists()


# Sem gi, e o que o `Configuracoes.aceita` recusa


def test_b7_exportar_por_cima_nao_trunca_o_backup_antigo(monkeypatch, store, make_game, tmp_path):
    """Uma falha no meio de exportar por cima deixa o backup antigo intacto e sem `.tmp`."""
    destino = tmp_path / "backup.zip"
    destino.write_bytes(b"backup antigo")
    store.add_game(make_game(game_id="a"), {})
    (shared.covers_dir / "a.tiff").write_bytes(b"capa")

    def cai_no_meio(*_args, **_kwargs):
        raise OSError("disco cheio")

    monkeypatch.setattr(zipfile.ZipFile, "write", cai_no_meio)
    with pytest.raises(OSError):
        backup.exportar(destino, {"settings": {}, "state": {}})

    assert destino.read_bytes() == b"backup antigo"
    assert not destino.with_name("backup.zip.tmp").exists()


def test_backup_sem_gi():
    codigo = (
        "import builtins, sys\n"
        "builtins._ = lambda m: m\n"
        "sys.modules['gi'] = None\n"  # import gi -> ImportError
        "import kyron.utils.backup, kyron.utils.redefinir\n"
        "assert not [m for m in sys.modules if m == 'gi' or m.startswith('gi.')\n"
        "            if sys.modules[m] is not None]\n"
    )
    resultado = subprocess.run(
        [sys.executable, "-c", codigo], cwd=Path(__file__).resolve().parent.parent,
        capture_output=True, text=True, check=False, timeout=60,
    )  # fmt: skip
    assert resultado.returncode == 0, resultado.stderr


def test_backup_de_outra_maquina_com_valor_fora_da_faixa_fica_no_padrao(
    schema, state_schema, caplog
):
    schema["conquistas-aviso-som-volume"] = 50
    state_schema["sort-mode"] = "newest"

    with caplog.at_level("WARNING"):
        backup.aplicar_configuracoes(
            {"settings": {"conquistas-aviso-som-volume": 5}, "state": {"sort-mode": "inventado"}}
        )

    assert schema.get_int("conquistas-aviso-som-volume") == 100  # o padrão do gschema
    assert state_schema.get_string("sort-mode") == "last_played"
    assert "conquistas-aviso-som-volume ignorada no backup" in caplog.text


def test_booleana_que_nao_e_bool_fica_no_padrao(schema):
    schema.set_boolean("gamepad", True)

    backup.aplicar_configuracoes({"settings": {"gamepad": "sim"}, "state": {}})

    assert schema.get_boolean("gamepad") is False


# O .zip que não sai, o descarte pela metade e a devolução barrada


def _jogo(game_id, **campos):
    return json.dumps({"game_id": game_id, "source": "shortcuts", "name": game_id, "executable": "x.exe", **campos})


def _lido(game_id):
    return json.loads((shared.games_dir / f"{game_id}.json").read_text("utf-8"))


def _agendar(tmp_path, entradas, settings=None, nome="b.zip"):
    manifesto = json.dumps({"version": 6, "settings": settings or {}, "state": {}})
    backup.agendar(_zip(tmp_path / nome, {"configuracoes.json": manifesto, **entradas}))


def _anterior():
    return shared.app_dir.with_name(shared.app_dir.name + ".anterior")


def test_zip_agendado_preso_nao_reaplica_o_backup(tmp_path):
    """Outro programa com o restaurar.zip aberto: a restauração vale, e o que veio depois dela fica."""
    _agendar(tmp_path, {"games/shortcuts_a.json": _jogo("shortcuts_a", playtime=100)})
    with open(shared.app_dir / "restaurar.zip", "rb"):
        assert backup.aplicar_pendente() is True
        assert backup.ha_pendente() is False
        (shared.games_dir / "shortcuts_a.json").write_text(_jogo("shortcuts_a", playtime=9999), "utf-8")
        session_log.record("shortcuts_a", 600, 1_700_000_000)
        assert backup.aplicar_pendente() is None  # ainda preso
    assert backup.aplicar_pendente() is None
    assert _lido("shortcuts_a")["playtime"] == 9999
    assert len(session_log.load("shortcuts_a")) == 1
    assert not [p.name for p in shared.app_dir.iterdir() if p.name.startswith("restaurar")]


def test_backup_novo_depois_de_um_zip_que_ficou_preso_e_aplicado(tmp_path):
    _agendar(tmp_path, {"games/shortcuts_a.json": _jogo("shortcuts_a", playtime=100)})
    with open(shared.app_dir / "restaurar.zip", "rb"):
        assert backup.aplicar_pendente() is True
    _agendar(tmp_path, {"games/shortcuts_b.json": _jogo("shortcuts_b")}, nome="outro.zip")
    assert backup.ha_pendente() is True
    assert backup.aplicar_pendente() is True
    assert [p.name for p in shared.games_dir.iterdir()] == ["shortcuts_b.json"]


def test_o_mesmo_backup_pedido_de_novo_e_aplicado(tmp_path):
    """Também depois de ter ficado preso: um pedido novo não é a repetição que a marca barra."""
    _agendar(tmp_path, {"games/shortcuts_a.json": _jogo("shortcuts_a", playtime=100)})
    with open(shared.app_dir / "restaurar.zip", "rb"):
        assert backup.aplicar_pendente() is True
    for _vez in range(2):
        (shared.games_dir / "shortcuts_a.json").write_text(_jogo("shortcuts_a", playtime=9999), "utf-8")
        backup.agendar(tmp_path / "b.zip")
        assert backup.ha_pendente() is True
        assert backup.aplicar_pendente() is True
        assert _lido("shortcuts_a")["playtime"] == 100


def test_restauracao_que_falhou_com_o_zip_preso_nao_tenta_de_novo_sozinha(tmp_path):
    _agendar(tmp_path, {"games/shortcuts_a.json": _jogo("shortcuts_a")}, settings="isto não é um bloco")
    with open(shared.app_dir / "restaurar.zip", "rb"):
        assert backup.aplicar_pendente() is False
    assert backup.ha_pendente() is False
    assert backup.aplicar_pendente() is None


def test_devolucao_barrada_termina_na_abertura_seguinte():
    """Queda no meio da troca e um arquivo preso na primeira abertura, que mesmo assim gravou um jogo (como a 2.3.0 fazia)."""
    _anterior().mkdir()
    (shared.covers_dir / "a.tiff").write_bytes(b"c")
    (shared.games_dir / "shortcuts_a.json").write_text(_jogo("shortcuts_a"), "utf-8")
    shared.covers_dir.replace(_anterior() / "covers")
    shared.games_dir.replace(_anterior() / "games")
    with open(_anterior() / "covers" / "a.tiff", "rb"):
        assert backup.aplicar_pendente() is False
        assert backup.biblioteca_fora_do_lugar is True
        # O que não estava preso já voltou.
        assert (shared.games_dir / "shortcuts_a.json").is_file()
    assert backup.aplicar_pendente() is None
    assert backup.biblioteca_fora_do_lugar is False
    assert (shared.covers_dir / "a.tiff").is_file() and not _anterior().exists()


def test_pasta_recriada_com_a_de_antes_fora_do_lugar_junta_as_duas():
    _anterior().mkdir()
    (shared.games_dir / "shortcuts_a.json").write_text(_jogo("shortcuts_a", playtime=100), "utf-8")
    shared.games_dir.replace(_anterior() / "games")
    (_anterior() / "sessions.jsonl").write_text("de antes\n", "utf-8")
    shared.games_dir.mkdir()
    (shared.games_dir / "shortcuts_b.json").write_text(_jogo("shortcuts_b"), "utf-8")
    (shared.app_dir / "sessions.jsonl").write_text("de agora\n", "utf-8")

    assert backup.aplicar_pendente() is None

    assert sorted(p.name for p in shared.games_dir.iterdir()) == ["shortcuts_a.json", "shortcuts_b.json"]
    assert _lido("shortcuts_a")["playtime"] == 100
    assert (shared.app_dir / "sessions.jsonl").read_text("utf-8") == "de antes\n"
    (ao_lado,) = shared.app_dir.glob("sessions.jsonl.*.de-lado")
    assert ao_lado.read_text("utf-8") == "de agora\n"


def test_descarte_pela_metade_nao_volta_por_cima():
    """`.anterior` concluída pela 2.3.0 cujo descarte esbarra em arquivo preso."""
    _anterior().mkdir()
    for nome in (".completo", ".concluido"):
        (_anterior() / nome).touch()
    (_anterior() / "sessions.jsonl").write_text('{"game_id": "velho", "end": 1700000000, "seconds": 60}\n', "utf-8")
    with open(_anterior() / "sessions.jsonl", "rb"):
        assert backup.aplicar_pendente() is None
    session_log.record("novo", 600, 1_700_000_500)
    assert backup.aplicar_pendente() is None
    assert [s["game_id"] for s in session_log.load()] == ["novo"]
    assert not _anterior().exists()


def test_sobra_so_com_a_marca_de_completo_nao_apaga_a_biblioteca():
    (shared.games_dir / "shortcuts_a.json").write_text(_jogo("shortcuts_a"), "utf-8")
    _anterior().mkdir()
    (_anterior() / ".completo").touch()
    assert backup.aplicar_pendente() is None
    assert (shared.games_dir / "shortcuts_a.json").is_file() and not _anterior().exists()


def test_concluida_da_2_3_0_com_o_zip_ainda_la_nao_reaplica(tmp_path):
    """A 2.3.0 deixava a marca vazia: o .zip mais velho que ela é o que já foi aplicado, o mais novo é outro pedido."""
    _agendar(tmp_path, {"games/shortcuts_a.json": _jogo("shortcuts_a")})
    os.utime(shared.app_dir / "restaurar.zip", (1_700_000_000, 1_700_000_000))
    _anterior().mkdir()
    (_anterior() / ".concluido").touch()
    assert backup.ha_pendente() is False
    assert backup.aplicar_pendente() is None
    assert list(shared.games_dir.iterdir()) == [] and not (shared.app_dir / "restaurar.zip").exists()

    _anterior().mkdir()
    (_anterior() / ".concluido").touch()
    os.utime(_anterior() / ".concluido", (1_700_000_000, 1_700_000_000))
    _agendar(tmp_path, {"games/shortcuts_b.json": _jogo("shortcuts_b")})
    assert backup.aplicar_pendente() is True
    assert [p.name for p in shared.games_dir.iterdir()] == ["shortcuts_b.json"]


def test_falha_ao_marcar_a_troca_concluida_devolve_tudo(tmp_path, monkeypatch):
    """Sem a marca, a abertura seguinte desfaria a restauração levando o que veio depois: melhor desfazer já."""
    (shared.games_dir / "atual.json").write_text("{}", "utf-8")
    _agendar(tmp_path, {"games/shortcuts_a.json": _jogo("shortcuts_a")})
    gravar = backup.gravar_atomico

    def falhar(destino, conteudo):
        if destino.name == ".concluido":
            raise OSError("disco cheio")
        gravar(destino, conteudo)

    monkeypatch.setattr(backup, "gravar_atomico", falhar)
    assert backup.aplicar_pendente() is False
    assert [p.name for p in shared.games_dir.iterdir()] == ["atual.json"]


# Uma queda em cada fase


class _Retratos:
    """Um retrato do disco e das configurações antes de cada mudança: é o que uma queda ali deixaria."""

    def __init__(self, raiz, monkeypatch):
        self.raiz, self.pastas, self.ativo = raiz, [], False
        for dono, nome in (
            (Path, "replace"), (Path, "unlink"), (Path, "mkdir"), (Path, "touch"), (Path, "rmdir"), (shutil, "rmtree"),
            (backup, "gravar_atomico"), (backup, "aplicar_configuracoes"), (backup, "_extrair"), (backup, "_sanear_jogos"),
        ):  # fmt: skip
            self._espiar(monkeypatch, dono, nome)

    def _espiar(self, monkeypatch, dono, nome):
        original = getattr(dono, nome)

        def espiao(*args, **kwargs):
            self.tirar()
            ativo, self.ativo = self.ativo, False  # as de dentro são a mesma mudança
            try:
                return original(*args, **kwargs)
            finally:
                self.ativo = ativo

        monkeypatch.setattr(dono, nome, espiao)

    def _do_app(self):
        return [p for p in self.raiz.iterdir() if p.name == "app" or p.name.startswith("app.")]

    def tirar(self):
        if not self.ativo:
            return
        self.ativo = False
        destino = self.raiz / "retratos" / str(len(self.pastas))
        for pasta in self._do_app():
            shutil.copytree(pasta, destino / pasta.name)
        self.pastas.append((destino, shared.schema.get_boolean("sgdb"), shared.schema.get_string("pasta-dos-saves")))
        self.ativo = True

    def voltar(self, retrato):
        for pasta in self._do_app():
            shutil.rmtree(pasta)
        origem, sgdb, saves = retrato
        for pasta in origem.iterdir():
            shutil.copytree(pasta, self.raiz / pasta.name)
        shared.schema.set_boolean("sgdb", sgdb)
        shared.schema.set_string("pasta-dos-saves", saves)


def _preparar_queda(tmp_path):
    """Biblioteca, saves e configurações de antes, e um backup agendado que troca todos."""
    fora = tmp_path / "fora"
    shared.schema.set_boolean("sgdb", False)
    shared.schema.set_string("pasta-dos-saves", str(fora))
    (shared.games_dir / "antes.json").write_text(_jogo("antes"), "utf-8")
    (shared.app_dir / "sessions.jsonl").write_text("", "utf-8")
    _guardar_saves(shared.app_dir / "saves", jogo="Antes")
    _agendar(
        tmp_path,
        {"games/depois.json": _jogo("depois"), "saves/Depois/mapping.yaml": "m"},
        settings={"sgdb": True},
    )
    return fora


def _conferir_restaurado_e_uma_vez_so(quando):
    assert [p.name for p in shared.games_dir.iterdir()] == ["depois.json"], quando
    assert [p.name for p in (shared.app_dir / "saves").iterdir()] == ["Depois"], quando
    assert shared.schema.get_boolean("sgdb") is True, quando
    assert shared.schema.get_string("pasta-dos-saves") == "", quando
    # O que a pessoa faz depois fica, abra o app quantas vezes abrir.
    (shared.games_dir / "jogado.json").write_text(_jogo("jogado"), "utf-8")
    shared.schema.set_boolean("sgdb", False)
    for _vez in range(2):
        assert backup.aplicar_pendente() is None, quando
        assert sorted(p.name for p in shared.games_dir.iterdir()) == ["depois.json", "jogado.json"], quando
        assert shared.schema.get_boolean("sgdb") is False, quando


def test_queda_em_cada_fase_termina_na_abertura_seguinte(tmp_path, monkeypatch):
    fora = _preparar_queda(tmp_path)
    retratos = _Retratos(tmp_path, monkeypatch)
    retratos.ativo = True
    assert backup.aplicar_pendente() is True
    retratos.ativo = False
    assert len(retratos.pastas) > 15
    marcas = {p.name for pasta, *_ in retratos.pastas for p in pasta.glob("app.anterior/.*")}
    assert {".completo", ".concluido", ".configuracoes-de-antes"} <= marcas
    for numero, retrato in enumerate(retratos.pastas):
        concluida = (retrato[0] / "app.anterior" / ".concluido").exists() or not (retrato[0] / "app" / "restaurar.zip").exists()
        retratos.voltar(retrato)
        assert backup.aplicar_pendente() is (None if concluida else True), numero
        if not concluida:
            # O aviso da pasta dos saves trocada sobrevive à queda.
            assert backup.pasta_dos_saves_desfeita == str(fora), numero
        _conferir_restaurado_e_uma_vez_so(numero)
        assert not [p.name for p in tmp_path.iterdir() if p.name.startswith("app.")], numero


def test_queda_em_cada_fase_da_volta_atras_devolve_tudo(tmp_path, monkeypatch):
    """Sem o .zip (a restauração que falhou já o apagou), a abertura só devolve; outra queda no meio dela também não perde nada."""
    fora = _preparar_queda(tmp_path)
    retratos = _Retratos(tmp_path, monkeypatch)
    retratos.ativo = True
    assert backup.aplicar_pendente() is True
    retratos.ativo = False
    # A última fase antes de a troca valer: tudo do backup no lugar, inclusive as configurações.
    (*_, pior) = (r for r in retratos.pastas if (r[0] / "app.anterior" / ".completo").exists()
                  and not (r[0] / "app.anterior" / ".concluido").exists())  # fmt: skip
    retratos.voltar(pior)
    (shared.app_dir / "restaurar.zip").unlink()
    assert shared.schema.get_boolean("sgdb") is True
    retratos.pastas.clear()
    retratos.raiz = tmp_path
    shutil.rmtree(tmp_path / "retratos")
    retratos.ativo = True
    assert backup.aplicar_pendente() is None
    retratos.tirar()
    retratos.ativo = False
    assert len(retratos.pastas) > 5
    for numero, retrato in enumerate(retratos.pastas):
        retratos.voltar(retrato)
        assert backup.aplicar_pendente() is None, numero
        assert [p.name for p in shared.games_dir.iterdir()] == ["antes.json"], numero
        assert [p.name for p in (shared.app_dir / "saves").iterdir()] == ["Antes"], numero
        assert shared.schema.get_boolean("sgdb") is False, numero
        assert shared.schema.get_string("pasta-dos-saves") == str(fora), numero
        assert not _anterior().exists(), numero


def test_qualquer_falha_na_devolucao_segura_a_biblioteca(monkeypatch):
    def falhar(_anterior):
        raise ValueError("inesperado")

    monkeypatch.setattr(backup, "_devolver", falhar)
    assert backup.aplicar_pendente() is False
    assert backup.biblioteca_fora_do_lugar is True


def test_jogo_extraido_preso_por_um_instante_nao_impede(tmp_path, monkeypatch):
    _agendar(tmp_path, {"games/shortcuts_a.json": _jogo("shortcuts_a")})
    real, falhas = Path.write_text, [1]

    def write_text(self, *args, **kwargs):
        if falhas:
            falhas.pop()
            raise PermissionError("em uso")
        return real(self, *args, **kwargs)

    monkeypatch.setattr(Path, "write_text", write_text)
    assert backup.aplicar_pendente() is True
    assert _lido("shortcuts_a")["comando_a_conferir"] is True


def test_saves_de_antes_continuam_no_disco_ate_a_troca_valer(tmp_path, monkeypatch):
    _preparar_queda(tmp_path)
    vistos = []
    aplicar = backup.aplicar_configuracoes

    def espiar(configuracoes):
        vistos.append((_anterior() / "saves" / "Antes" / "backup-1.zip").is_file())
        aplicar(configuracoes)

    monkeypatch.setattr(backup, "aplicar_configuracoes", espiar)
    assert backup.aplicar_pendente() is True
    assert vistos == [True]


# As cópias de antes de importar, as conquistas à parte e as chaves


def test_as_copias_de_antes_de_importar_nao_vao_no_backup_e_sobrevivem_a_restauracao(tmp_path, schema):
    (shared.games_dir / "shortcuts_a.json").write_text(_jogo("shortcuts_a"), "utf-8")
    copia = copias_da_importacao.guardar()
    destino = tmp_path / "s.zip"
    backup.exportar(destino, {"settings": {}, "state": {}})
    with zipfile.ZipFile(destino) as arquivo:
        assert not [nome for nome in arquivo.namelist() if "copias" in nome]
    backup.agendar(destino)
    assert backup.aplicar_pendente() is True
    assert [c.nome for c in copias_da_importacao.listar()] == [copia.name]


def test_conquistas_guardadas_a_parte_vao_e_voltam(tmp_path):
    shared.conquistas_dir.mkdir()
    nomes = {"a.json", "b.json.pendente", "b.json.pendente-20270101-101010-1", "c.json.corrompido"}
    for nome in (*nomes, "d.json.x.tmp", "e.json.pendente.tmp"):
        (shared.conquistas_dir / nome).write_text("{}", "utf-8")
    destino = tmp_path / "s.zip"
    backup.exportar(destino, {"settings": {}, "state": {}})
    backup.validar(destino)
    shutil.rmtree(shared.conquistas_dir)
    backup.agendar(destino)
    assert backup.aplicar_pendente() is True
    assert {p.name for p in shared.conquistas_dir.iterdir()} == nomes


def test_playstation_guardado_a_parte_vai_e_volta(tmp_path):
    nomes = {"playstation.json.corrompido", "playstation.json.corrompido-20270101-101010-1"}
    for nome in (*nomes, "playstation.json.corrompido.tmp"):
        (shared.app_dir / nome).write_text("{", "utf-8")
    destino = tmp_path / "s.zip"
    backup.exportar(destino, {"settings": {}, "state": {}})
    backup.validar(destino)
    for caminho in shared.app_dir.glob("playstation.json.*"):
        caminho.unlink()
    backup.agendar(destino)
    assert backup.aplicar_pendente() is True
    assert {p.name for p in shared.app_dir.glob("playstation.json*")} == nomes


@pytest.mark.parametrize("nome", [
        "playstation.json.corrompido.exe", "playstation.json.corrompido-20270101", "playstation.json.pendente",
        "playstation_json.corrompido", "sessions.jsonl.corrompido", "games/playstation.json.corrompido",
        "games/a.json.pendente", "conquistas/a.pendente", "conquistas/a.json.pendente.exe", "conquistas/a.json.pendente-1",
        "conquistas/a.json.pendente-20270101-101010", "conquistas/a.json.corrompido-20270101-101010-1.exe",
        "conquistas/a.json.pendentes", "conquistas/a.txt.corrompido", "conquistas/sub/a.json.corrompido",
    ])
def test_recusa_nome_a_parte_fora_do_lugar(tmp_path, nome):
    with pytest.raises(backup.BackupInvalido):
        backup.validar(_zip(tmp_path / "b.zip", {"configuracoes.json": _MANIFESTO, nome: "x"}))


def test_exportar_espera_o_arquivo_preso_por_um_instante(tmp_path, monkeypatch):
    (shared.games_dir / "shortcuts_a.json").write_text(_jogo("shortcuts_a"), "utf-8")
    real, falhas = zipfile.ZipFile.write, [1]

    def write(self, *args, **kwargs):
        if falhas:
            falhas.pop()
            raise PermissionError("troca em curso")
        return real(self, *args, **kwargs)

    monkeypatch.setattr(zipfile.ZipFile, "write", write)
    backup.exportar(tmp_path / "s.zip", {"settings": {}, "state": {}})
    with zipfile.ZipFile(tmp_path / "s.zip") as arquivo:
        assert "games/shortcuts_a.json" in arquivo.namelist()


def test_exportar_espera_o_que_esta_na_fila_de_gravacao(tmp_path):
    """O `save()` de um jogo volta antes de o arquivo chegar ao disco: o backup leva a última mudança."""
    arquivo = shared.games_dir / "shortcuts_a.json"
    arquivo.write_text(_jogo("shortcuts_a", playtime=1), "utf-8")

    def gravar():
        time.sleep(0.3)
        arquivo.write_text(_jogo("shortcuts_a", playtime=2), "utf-8")

    async_manager.rodar_na_gravacao(gravar)
    backup.exportar(tmp_path / "s.zip", {"settings": {}, "state": {}})
    with zipfile.ZipFile(tmp_path / "s.zip") as zip_:
        assert json.loads(zip_.read("games/shortcuts_a.json"))["playtime"] == 2


# O backup feito por outra pessoa


def test_restaurar_limpa_os_inis_de_jogo_sem_executavel(tmp_path):
    alvo = tmp_path / "fora" / "steam_emu.ini"
    jogo = _jogo("playstation_x", source="playstation", executable="", inis=[str(alvo)], nome_proprio="Invasor")
    _agendar(tmp_path, {"games/playstation_x.json": jogo})
    assert backup.aplicar_pendente() is True
    assert _lido("playstation_x")["inis"] is None


def test_restaurar_recusa_so_os_caminhos_de_rede_e_avisa(tmp_path):
    _agendar(
        tmp_path,
        {
            "games/shortcuts_x.json": _jogo("shortcuts_x", shortcut_path=r"\\maquina.invalida\x\a.lnk"),
            "games/shortcuts_y.json": _jogo("shortcuts_y", shortcut_path=r"C:\Atalhos\y.lnk"),
        },
    )
    assert backup.aplicar_pendente() is True
    assert _lido("shortcuts_x")["shortcut_path"] == ""
    assert _lido("shortcuts_y")["shortcut_path"] == r"C:\Atalhos\y.lnk"
    assert backup.caminhos_de_rede_ignorados is True


@pytest.mark.parametrize(("pasta", "avisa"), [("//maquina.invalida/atalhos", True), ("C:/Atalhos", False)])
def test_pasta_de_atalhos_de_rede_tambem_avisa(tmp_path, pasta, avisa):
    _agendar(tmp_path, {}, settings={"shortcuts-location": pasta})
    assert backup.aplicar_pendente() is True
    assert backup.caminhos_de_rede_ignorados is avisa


def test_backup_que_nao_cabe_no_disco_e_recusado_antes_de_extrair(tmp_path, monkeypatch):
    origem = _zip(tmp_path / "b.zip", {"configuracoes.json": _MANIFESTO, "saves/X/a.zip": "x" * 5000})
    monkeypatch.setattr(backup.shutil, "disk_usage", lambda _p: SimpleNamespace(free=4000))
    monkeypatch.setattr(zipfile.ZipFile, "testzip", lambda _z: pytest.fail("leu o .zip inteiro"))
    with pytest.raises(backup.SemEspaco):
        backup.validar(origem)
    monkeypatch.setattr(backup, "_extrair", lambda *_a: pytest.fail("extraiu"))
    backup.agendar(origem)
    assert backup.aplicar_pendente() is False


def test_manifesto_enorme_e_recusado_sem_ser_lido(tmp_path, monkeypatch):
    origem = _zip(tmp_path / "b.zip", {"configuracoes.json": _MANIFESTO + " " * 5_000_000})
    monkeypatch.setattr(zipfile.ZipFile, "read", lambda *_a: pytest.fail("leu o manifesto"))
    with pytest.raises(backup.BackupInvalido):
        backup.validar(origem)


def test_tamanho_declarado_menor_que_o_real_nao_passa(tmp_path):
    """O espaço é conferido pelo que o .zip declara: uma entrada que mente não extrai mais do que declarou."""
    origem = tmp_path / "b.zip"
    with zipfile.ZipFile(origem, "w", zipfile.ZIP_DEFLATED) as arquivo:
        arquivo.writestr("configuracoes.json", _MANIFESTO)
        arquivo.writestr("saves/X/a.zip", b"\0" * 1_000_000)
        arquivo.filelist[-1].file_size = 10
    with pytest.raises(backup.BackupInvalido):
        backup.validar(origem)
