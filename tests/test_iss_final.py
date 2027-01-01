# test_iss_final.py
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""O `.iss` do canal final, que roda por cima da versão anterior (GTK) em modo silencioso pelo atualizador.

Lê o texto renderizado e resolve os `#ifdef` à mão, sem o ISCC: um `[InstallDelete]` a mais apaga algo do usuário,
um a menos mistura as árvores e uma página ou `MsgBox` trava a atualização.
"""

import importlib.util
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from kyron import shared
from kyron.logging import detalhado
from kyron.utils import app_updater, single_instance

_RAIZ = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("montar_app_qt", _RAIZ / "build-aux" / "windows" / "montar_app_qt.py")
montar_app_qt = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(montar_app_qt)

_DIRETIVA = re.compile(r"^#(ifdef|ifndef|else|endif)\b\s*(\w*)")


def _ramo(texto: str, *definidos: str) -> str:
    """O texto depois do pré-processador do Inno para os `#ifdef`, sem as linhas das diretivas."""
    vivos: list[bool] = []
    saida = []
    for linha in texto.splitlines():
        achou = _DIRETIVA.match(linha)
        if not achou:
            if all(vivos):
                saida.append(linha)
        elif achou[1] == "ifdef":
            vivos.append(achou[2] in definidos)
        elif achou[1] == "ifndef":
            vivos.append(achou[2] not in definidos)
        elif achou[1] == "else":
            vivos[-1] = not vivos[-1]
        else:
            vivos.pop()
    assert not vivos, "#ifdef sem #endif"
    return "\n".join(saida)


def _secao(texto: str, nome: str) -> str:
    achou = re.search(rf"^\[{nome}\]\n(.*?)(?=^\[\w+\]$|\Z)", texto, re.M | re.S)
    return achou[1] if achou else ""


def _sem_comentarios(secao: str) -> list[str]:
    return [l for l in secao.splitlines() if l.strip() and not l.startswith(";")]


@pytest.fixture
def renderizado(tmp_path):
    return montar_app_qt.renderizar_iss(tmp_path / "qt-final").read_text(encoding="utf-8-sig")


@pytest.fixture
def final(renderizado):
    return _ramo(renderizado, "Repo", "PastaApp")


@pytest.fixture
def instalacao(final):
    """O `[Code]` que roda ao instalar, sem comentários: tudo antes do desinstalador."""
    antes, separador, _ = _secao(final, "Code").partition("procedure CurUninstallStepChanged")
    assert separador
    return "\n".join(l for l in antes.splitlines() if not l.lstrip().startswith("//"))


def _apagados(iss: str) -> set[str]:
    linhas = [l for l in _sem_comentarios(_secao(iss, "InstallDelete")) if l.startswith("Type: filesandordirs")]
    pastas = {re.fullmatch(r'Type: filesandordirs; Name: "\{app\}\\(\w+)"', l)[1] for l in linhas}
    assert len(pastas) == len(linhas)
    return pastas


def _arquivos_apagados(iss: str) -> list[str]:
    return re.findall(r'^Type: files; Name: "([^"]+)"$', _secao(iss, "InstallDelete"), re.M)


def test_iss_final_apaga_a_arvore_do_gtk_e_a_do_qt(final):
    assert _apagados(final) == {"bin", "etc", "lib", "share", "python", "app", "licencas"}


def test_iss_de_desenvolvimento_apaga_so_a_arvore_do_qt(renderizado):
    assert _apagados(_ramo(renderizado, "DESENVOLVIMENTO", "Repo", "PastaApp")) == {"bin", "python", "lib", "app"}


def test_iss_final_nao_apaga_dados_nem_registro_ao_instalar(final, instalacao):
    # Fica a migração da instalação "só para mim", que lê {localappdata} só para não apagar os dados e
    # só toca a chave de desinstalação dela no HKCU.
    assert not _secao(final, "Registry") and not _secao(final, "UninstallDelete")
    assert "GSettings" not in instalacao
    for secao in ("Setup", "InstallDelete", "Files", "Icons", "Run"):
        texto = _secao(final, secao)
        assert "{localappdata}" not in texto and "HKCU" not in texto and "HKEY_CURRENT_USER" not in texto
    dados = [l.strip() for l in instalacao.splitlines() if "{localappdata}" in l]
    assert dados == ["Dados := Normalizar(ExpandConstant('{localappdata}\\io.github.joaomgabaldi.Cartridges'));"]
    assert "(Pos(Pasta, Dados) = 1) or (Pos(Dados, Pasta) = 1)" in instalacao
    # `Dados` só aparece na guarda: nada a apaga.
    assert not re.search(r"\b(?:DelTree|ApagarItem|ApagarInstalacaoAntiga|DeleteFile)\(Dados", instalacao)
    registro = [l.strip() for l in instalacao.splitlines() if re.search(r"\bHKCU\b", l)]
    assert registro and all("ChaveDoUsuario" in l for l in registro), registro
    assert "HKEY_CURRENT_USER" not in instalacao


@pytest.mark.parametrize("definidos", [("Repo", "PastaApp"), ("DESENVOLVIMENTO", "Repo", "PastaApp")])
def test_desinstalacao_silenciosa_nao_pergunta_nem_apaga_dados(renderizado, definidos):
    codigo = _secao(_ramo(renderizado, *definidos), "Code")
    _, separador, desinstalador = codigo.partition("procedure CurUninstallStepChanged")
    assert separador
    guarda = "if (CurUninstallStep = usPostUninstall) and not UninstallSilent then"
    assert guarda in desinstalador
    # A guarda vem antes da pergunta, e os dados só saem depois dela.
    assert desinstalador.index(guarda) < desinstalador.index("MsgBox(") < desinstalador.index("DelTree(")
    assert desinstalador.count("DelTree(") == 1


def test_iss_final_sem_nvidia_nem_pagina_extra(final, instalacao):
    assert "nvidia" not in final.lower()
    assert not re.search(r"Create\w*Page\b|\bInitializeWizard\b|\bShouldSkipPage\b", final)
    # A única caixa é a do app aberto, e só com alguém na frente da tela.
    assert instalacao.count("MsgBox(") == 1
    inicio = instalacao[instalacao.index("function InitializeSetup"):instalacao.index("function PrepareToInstall")]
    silencio, separador, interativo = inicio.partition("    Exit;\n  end;")
    assert separador and "if WizardSilent then" in silencio and "MsgBox(" not in silencio and "MsgBox(" in interativo
    # Nada de esperar um programa externo no meio da instalação silenciosa: o único é o próprio app, reaberto sem espera.
    [execucao] = re.findall(r"\b\w*Exec\w*\(.*", final)
    assert "{app}\\bin\\" in execucao and "ewNoWait" in execucao


def test_iss_final_reabre_o_app_tambem_em_silencio(final):
    # O atualizador conta com o app reaberto no fim da instalação silenciosa.
    assert "skipifsilent" not in _secao(final, "Run")


def test_iss_final_mantem_o_appid_e_o_exe(final):
    assert "AppId={{88FC7AF8-9F74-40EC-AAED-FA6356261CBB}\n" in final
    assert "DefaultDirName={autopf64}\\Kyron\n" in final
    assert '#define MyAppExeName "Kyron.exe"' in final
    assert 'Filename: "{app}\\bin\\{#MyAppExeName}"' in _secao(final, "Run")
    for linha in _sem_comentarios(_secao(final, "Icons")):
        assert 'Filename: "{app}\\bin\\{#MyAppExeName}"' in linha
    assert '#define MyAppName "Kyron"' in final
    assert "OutputBaseFilename=Kyron Windows\n" in final
    assert "VersionInfoOriginalFileName=Kyron Windows.exe\n" in final
    assert "UsePreviousAppDir=no" not in final


def test_iss_de_desenvolvimento_usa_os_nomes_novos(renderizado):
    dev = _ramo(renderizado, "DESENVOLVIMENTO", "Repo", "PastaApp")
    assert '#define MyAppName "Kyron (desenvolvimento)"' in dev
    assert "DefaultDirName={autopf64}\\Kyron (desenvolvimento)\n" in dev
    assert "OutputBaseFilename=Kyron desenvolvimento\n" in dev
    assert "AppId={{3C2D6B0E-5F71-4A8B-9E24-7D1A0C9B6F35}\n" in dev


def test_iss_apaga_atalhos_antigos_e_o_marcador(final, renderizado):
    # As versões até a 2.3.0 instalavam o marcador da montagem.
    marcador = f"{{app}}\\{montar_app_qt.MARCADOR}"
    assert _arquivos_apagados(final) == [
        marcador,
        "{autoprograms}\\Cartridges.lnk",
        "{autodesktop}\\Cartridges.lnk",
    ]
    dev = _ramo(renderizado, "DESENVOLVIMENTO", "Repo", "PastaApp")
    assert _arquivos_apagados(dev) == [
        marcador,
        "{autoprograms}\\Cartridges Qt (desenvolvimento).lnk",
        "{autodesktop}\\Cartridges Qt (desenvolvimento).lnk",
    ]
    # A migração da instalação "só para mim" também procura o atalho pelo nome antigo.
    assert "{userprograms}\\Cartridges.lnk" in final and "{userdesktop}\\Cartridges.lnk" in final


def test_iss_atalhos_e_exe_kyron(final):
    linhas = _sem_comentarios(_secao(final, "Icons"))
    assert len(linhas) == 2
    # {#MyAppExeName} é Kyron.exe (conferido em test_iss_final_mantem_o_appid_e_o_exe)
    assert all('Filename: "{app}\\bin\\{#MyAppExeName}"' in l for l in linhas)
    assert "AppId={{88FC7AF8-9F74-40EC-AAED-FA6356261CBB}\n" in final


def test_iss_corrige_fixados_do_cartridges_exe(instalacao):
    assert "CartridgesExe := Lowercase(ExpandConstant('{app}\\bin\\cartridges.exe'));" in instalacao
    # Forma (x86) que o instalador de 32 bits enxerga, calculada como a do pythonw.exe
    assert "CartridgesExeX86 := Normalizar(ExpandConstant('{commonpf32}')) + Copy(CartridgesExe," in instalacao
    assert "(Alvo = CartridgesExe) or (Alvo = CartridgesExeX86)" in instalacao
    # E o fixado corrigido passa a abrir o Kyron.exe
    assert "ExpandConstant('{app}\\bin\\{#MyAppExeName}')" in instalacao


def test_iss_encerra_o_exe_antigo(final):
    # Nada no [Setup] desliga o Restart Manager do Inno (CloseApplications=yes é o padrão).
    assert not re.search(r"^CloseApplications\s*=\s*(no|false|0)", _secao(final, "Setup"), re.I | re.M)
    # O atualizador o força em modo silencioso: com isso o Cartridges.exe aberto de uma 2.0.0 sai, pois
    # segura o python315.dll que o [Files] troca, e o instalador termina com bin\\Kyron.exe.
    assert "/FORCECLOSEAPPLICATIONS" in app_updater.INSTALLER_ARGUMENTS
    assert "/SILENT" in app_updater.INSTALLER_ARGUMENTS
    assert 'Source: "{#PastaApp}\\*"; DestDir: "{app}"; Flags: recursesubdirs' in _secao(final, "Files")
    assert 'Type: filesandordirs; Name: "{app}\\bin"' in _secao(final, "InstallDelete")


def test_iss_final_empacota_a_pasta_montada(final, renderizado):
    assert 'Source: "{#PastaApp}\\*"; DestDir: "{app}"' in _secao(final, "Files")
    assert "..\\..\\" not in final
    # Os dois canais exigem os /D: sem eles o ISCC para, em vez de empacotar outra pasta.
    assert renderizado.index("#ifndef Repo") < renderizado.index("#ifdef DESENVOLVIMENTO")


@pytest.mark.parametrize("definidos", [("Repo", "PastaApp"), ("DESENVOLVIMENTO", "Repo", "PastaApp")])
def test_iss_nao_instala_o_marcador_da_montagem(renderizado, definidos):
    iss = _ramo(renderizado, *definidos)
    pasta = next(l for l in _secao(iss, "Files").splitlines() if "{#PastaApp}" in l)
    assert f'Excludes: "\\{montar_app_qt.MARCADOR}"' in pasta


def test_iss_usa_a_versao_do_shared(renderizado):
    assert "@VERSION@" not in renderizado
    assert f'#define MyAppVersion "{shared.VERSION}"' in renderizado


def test_workflow_final_monta_o_canal_final_so_na_main():
    """O `instalador.yml` não pode rodar aqui: o que dá para garantir é o texto."""
    texto = (_RAIZ / ".github" / "workflows" / "instalador.yml").read_text(encoding="utf-8")
    assert "if: github.ref == 'refs/heads/main'" in texto
    assert "--canal final" in texto and "DESENVOLVIMENTO" not in texto and "--canal desenvolvimento" not in texto
    assert texto.index("data_da_release.py") < texto.index("--canal final")
    assert not re.search(r"msys|meson|gtk-corrigido|patched-gtk|versao_do_dia", texto, re.I)
    # A pasta montada roda sozinha na CI antes de virar instalador.
    verificacao = r"_dist\qt-final\python\python.exe -B build-aux\windows\verificar_pasta.py _dist\qt-final"
    assert texto.index("--canal final") < texto.index(verificacao) < texto.index("ISCC.exe")
    assert "py7zr" not in texto


def _job(texto: str, nome: str) -> str:
    """O trecho de um job do workflow, sem os comentários."""
    achou = re.search(rf"^  {nome}:\n(.*?)(?=^  \w+:\n|\Z)", texto.split("\njobs:\n")[1], re.M | re.S)
    return "\n".join(l for l in achou[1].splitlines() if not l.lstrip().startswith("#"))


_WORKFLOWS = _RAIZ / ".github" / "workflows"


def test_workflow_que_monta_nao_escreve_e_o_que_publica_nao_executa_nada_do_projeto():
    texto = (_WORKFLOWS / "instalador.yml").read_text(encoding="utf-8")
    assert re.search(r"^permissions: \{\}$", texto, re.M)
    assert texto.count("contents: write") == 1
    montar, publicar = _job(texto, "montar"), _job(texto, "publicar")
    assert "contents: read" in montar and "git push" not in montar and not re.search(r"\bpush\b", montar)
    assert "contents: write" in publicar
    # A lista de arquivos e as mensagens de erro citam caminhos, mas não rodam nada.
    comandos = re.sub(r"permitidos='.*'|echo \"::error::.*", "", publicar)
    assert not re.search(r"python|\bpip\b|\.ps1|\.py\b|powershell|pwsh|\./", comandos)
    # Nada que rode código de terceiros tem token no ambiente, e o que vai para a main sai da máquina antes dele.
    terceiros = montar[montar.index("name: publicacao"):]
    assert "github.token" not in terceiros and "baixar_qt_sdk.py" in terceiros and "pytest" in terceiros
    assert texto.count("persist-credentials: false") == texto.count("uses: actions/checkout@") == 2


def test_workflow_final_etiqueta_o_commit_montado_e_nao_roda_em_dobro():
    texto = (_WORKFLOWS / "instalador.yml").read_text(encoding="utf-8")
    assert re.search(r"^concurrency:\n  group: instalador\n  cancel-in-progress: false$", texto, re.M)
    assert 'git tag -f "$TAG" "$COMMIT"' in _job(texto, "publicar")
    assert "--verify-tag" in texto and "git rev-parse HEAD)\" --title" not in texto


def test_workflow_final_so_envia_os_arquivos_que_o_atualizador_reescreve():
    sys.path.insert(0, str(_RAIZ / "build-aux" / "windows"))
    import atualizar_versoes as av

    texto = (_WORKFLOWS / "instalador.yml").read_text(encoding="utf-8")
    permitidos = re.search(r"permitidos='([^']+)'", texto)[1].split("|")
    assert {p.replace("\\.", ".") for p in permitidos} == {
        av.PYTHON_VERSION, av.README, av.README_PT, av.REQ, av.REQ_DEV, av.MONTAR, av.QT_SDK, av.INNO, av.METAINFO,
        "kyron/shared.py",
    }  # fmt: skip
    assert all("." not in p.replace("\\.", "") for p in permitidos)


@pytest.mark.parametrize("nome", ["instalador.yml", "instalador-qt-dev.yml"])
def test_acoes_dos_workflows_fixadas_pelo_commit(nome):
    texto = (_WORKFLOWS / nome).read_text(encoding="utf-8")
    acoes = re.findall(r"uses: (.+)$", texto, re.M)
    assert acoes
    for acao in acoes:
        assert re.fullmatch(r"actions/[a-z-]+@[0-9a-f]{40} # v\d+\.\d+\.\d+", acao), acao
    assert nome == "instalador.yml" or ("contents: read" in texto and "write" not in texto)


def test_urgente_chega_ao_atualizador():
    texto = (_WORKFLOWS / "instalador.yml").read_text(encoding="utf-8")
    assert "URGENTE: ${{ inputs.urgente }}" in texto and "opcoes+=(--urgente)" in texto
    local = (_RAIZ / "build-aux" / "windows" / "build-installer.ps1").read_text(encoding="utf-8-sig")
    assert "param([switch]$Urgente)" in local and "if ($Urgente) { $opcoes += '--urgente' }" in local


def test_log_detalhado_nunca_vai_ligado_para_quem_instala():
    assert detalhado.ATIVO is False
    texto = (_RAIZ / "build-aux" / "windows" / "verificar_pasta.py").read_text(encoding="utf-8")
    assert "assert detalhado.ATIVO is False" in texto


def test_iss_confere_a_trava_do_app_sem_desistir_em_silencio(final, renderizado, monkeypatch):
    monkeypatch.setattr(shared, "canal", lambda: "final")
    monkeypatch.delenv("KYRON_DADOS", raising=False)
    codigo = _secao(final, "Code")
    assert f"CheckForMutexes('{single_instance.nomes()[0]}')" in codigo
    # O AppMutex desiste na hora em silêncio, e o atualizador abre o instalador com o app ainda saindo.
    assert not re.search(r"^AppMutex", _secao(final, "Setup"), re.M)
    inicio = codigo[codigo.index("function InitializeSetup"):codigo.index("function PrepareToInstall")]
    assert "for Tentativa := 1 to 60 do" in inicio and "Sleep(500)" in inicio and "Result := False" not in inicio
    # Desinstalar com o app aberto deixaria arquivos e dados regravados; em silêncio, nem começa.
    fim = codigo[codigo.index("function InitializeUninstall"):]
    assert re.search(r"if UninstallSilent then\s+Result := False", fim) and "MsgBox(CustomMessage('AppAberto')" in fim
    assert "CheckForMutexes" not in _ramo(renderizado, "DESENVOLVIMENTO", "Repo", "PastaApp")


def test_iss_confere_o_espaco_antes_de_apagar(final, tmp_path):
    codigo = _secao(final, "Code")
    # O PrepareToInstall vem antes do [InstallDelete]; devolver texto cancela a instalação.
    preparo = codigo[codigo.index("function PrepareToInstall"):codigo.index("const\n  ChaveDoUsuario")]
    assert "GetSpaceOnDisk64(" in preparo and "CustomMessage('SemEspaco')" in preparo
    # Recusada em silêncio, a atualização devolve o app que o atualizador fechou.
    assert re.search(r"if \(Result <> ''\) and WizardSilent then\s+try\s+ExecAsOriginalUser\(", preparo)
    pasta = tmp_path / "montada"
    (pasta / "bin").mkdir(parents=True)
    (pasta / "bin" / "a").write_bytes(b"x" * 5000)
    (pasta / "b").write_bytes(b"x")
    iss = montar_app_qt.renderizar_iss(pasta).read_text(encoding="utf-8-sig")
    assert '#define TamanhoDaPasta "12288"' in iss  # três blocos de 4 KiB


def test_iss_so_migra_as_pastas_do_instalador_antigo(instalacao):
    """A pasta vem do HKCU, que qualquer programa da pessoa grava, e aqui se apaga como administrador."""
    guarda = instalacao.index("(Pasta <> Programas + 'cartridges\\') and (Pasta <> Programas + 'cartridges revamped\\')")
    assert "Programas := Normalizar(ExpandConstant('{userpf}'));" in instalacao
    assert "EhJuncao(Programas) or EhJuncao(Pasta)" in instalacao
    assert guarda < instalacao.index("Result := Pasta;") < instalacao.index("if ApagarInstalacaoAntiga(Pasta) then")


def test_verificacao_exige_o_que_a_capa_de_video_usa():
    texto = (_RAIZ / "build-aux" / "windows" / "verificar_pasta.py").read_text(encoding="utf-8")
    for exigido in ("libwebp_anim", "capa_video.converter(", "pyca/cryptography", "KYRON_DADOS", "KYRON_REGISTRO"):
        assert exigido in texto, exigido


def test_verificacao_recusa_o_canal_final_fora_da_ci(tmp_path):
    # A pasta do canal final aponta para os dados reais: nesta máquina ela nunca roda.
    pacote = tmp_path / "app" / "kyron"
    pacote.mkdir(parents=True)
    (pacote / "instalacao.json").write_text(json.dumps({"canal": "final"}), encoding="utf-8")
    ambiente = {k: v for k, v in os.environ.items() if k != "GITHUB_ACTIONS"}
    resultado = subprocess.run(
        [sys.executable, "-I", "-X", "utf8", str(_RAIZ / "build-aux" / "windows" / "verificar_pasta.py"), str(tmp_path)],
        env=ambiente, capture_output=True, encoding="utf-8", timeout=60, check=False,
    )  # fmt: skip
    assert resultado.returncode != 0
    assert "só roda na CI" in resultado.stderr


def test_iss_de_desenvolvimento_tambem_corrige_os_fixados(renderizado, final):
    dev = _ramo(renderizado, "DESENVOLVIMENTO", "Repo", "PastaApp")
    assert re.search(r"CorrigirFixados\(''\);\s*Exit;", dev)
    assert "CorrigirFixados(MigrarInstalacaoDoUsuario);" in final
