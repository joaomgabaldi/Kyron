# gravar_atomico.py
#
# Copyright 2026 joaomgabaldi
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""Gravação por temporário + ``replace``, a contraparte de `ler_json`.

Quem lê nunca vê o arquivo pela metade; uma queda no meio deixa só um ``.tmp`` órfão.
O nome do temporário é único por gravação, porque duas threads podem gravar o mesmo destino.

- `gravar_atomico`: conteúdo em memória;
- `copiar_atomico`: um arquivo que já existe (imagens);
- `trocar_insistindo`: só a troca, para quem grava um arquivo grande por temporário próprio;
- `apagar_insistindo`: apagar. Para substituir um arquivo por outro de nome diferente, grave o novo e só depois apague o velho.

Todas levantam ``OSError`` se não deu certo, com o destino como estava.
"""

import os
import shutil
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Callable, Iterator, TypeVar, Union

# No Windows abrir, trocar ou apagar falha com PermissionError enquanto o antivírus ou o indexador segura o arquivo (meio segundo no máximo).
_TENTATIVAS = 5
_PAUSA = 0.08

_T = TypeVar("_T")


def insistir(acao: Callable[[], _T]) -> _T:
    """O resultado de ``acao()``, repetida enquanto o arquivo está preso; a última falha é levantada.

    Só o bloqueio passageiro merece nova tentativa; disco cheio e afins falham na hora.
    """
    for _tentativa in range(_TENTATIVAS - 1):
        try:
            return acao()
        except PermissionError:
            time.sleep(_PAUSA)
    return acao()


def trocar_insistindo(origem: Path, destino: Path) -> None:
    """Põe ``origem`` no lugar de ``destino`` (mesmo volume). Se falhar, os dois ficam como estavam."""
    insistir(lambda: origem.replace(destino))


def apagar_insistindo(caminho: Path) -> None:
    """Apaga o arquivo; já não existir não é erro."""
    insistir(lambda: caminho.unlink(missing_ok=True))


@contextmanager
def _temporario_de(destino: Path) -> Iterator[Path]:
    destino.parent.mkdir(parents=True, exist_ok=True)
    temporario = destino.with_name(f"{destino.name}.{uuid.uuid4().hex}.tmp")
    try:
        yield temporario
    finally:
        try:
            temporario.unlink(missing_ok=True)
        except OSError:
            pass


def _levar_ao_disco(arquivo) -> None:  # noqa: ANN001
    # Sem isto, numa queda de energia a troca de nome pode chegar ao disco antes do conteúdo, e o arquivo fica vazio.
    arquivo.flush()
    os.fsync(arquivo.fileno())


def gravar_atomico(destino: Path, conteudo: Union[str, bytes], outro_igual_basta: bool = False) -> None:
    """Grava ``conteudo`` (UTF-8 ou bytes) em ``destino``. Levanta OSError.

    ``outro_igual_basta``: para conteúdo fixo por destino (ícone nomeado pelo hash da origem);
    se o ``replace`` de outra thread falhar e o arquivo já existir, basta.
    """
    with _temporario_de(destino) as temporario:
        binario = isinstance(conteudo, bytes)
        with temporario.open("wb" if binario else "w", encoding=None if binario else "utf-8") as arquivo:
            arquivo.write(conteudo)
            _levar_ao_disco(arquivo)

        def trocar() -> None:
            try:
                temporario.replace(destino)
            except OSError:
                if not (outro_igual_basta and destino.is_file()):
                    raise

        insistir(trocar)


def copiar_atomico(origem: Path, destino: Path) -> None:
    """Copia o conteúdo de ``origem`` para ``destino``, sem carregá-lo na memória. Levanta OSError."""
    with _temporario_de(destino) as temporario:
        with origem.open("rb") as entrada, temporario.open("wb") as saida:
            shutil.copyfileobj(entrada, saida)
            _levar_ao_disco(saida)
        trocar_insistindo(temporario, destino)
