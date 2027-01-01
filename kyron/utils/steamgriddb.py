# steamgriddb.py
#
# Copyright 2022-2023 kramo
# Copyright 2023 Geoffrey Coulaud
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program.  If not, see <http://www.gnu.org/licenses/>.
#
# SPDX-License-Identifier: GPL-3.0-or-later

import contextlib
import logging
import threading
from pathlib import Path
from typing import Any, Optional
from urllib.parse import quote

import requests
from requests.exceptions import RequestException

from kyron import shared
from kyron.jogo import Jogo
from kyron.utils.download import (
    MAX_ANIMATED_IMAGE_BYTES,
    MAX_IMAGE_BYTES,
    download_bytes,
    get_capped,
)
from kyron.utils.constantes import SUFIXOS_DE_CAPA
from kyron.utils.name_cleaner import clean_for_search
from kyron.utils.pausa_geral import PausaGeral
from kyron.utils.save_cover import _temporario, convert_cover, save_cover  # noqa: PLC2701
from kyron.utils.title_match import rank_candidates


_downloads_animados = threading.BoundedSemaphore(2)

# Uma capa animada pode ter 200 MB, e só duas baixam por vez: um servidor que pinga bytes não pode ocupar a vaga para sempre.
PRAZO_DA_ANIMADA = 10 * 60

_pausa = PausaGeral()


class SgdbError(Exception):
    pass


class SgdbAuthError(SgdbError):
    pass


class SgdbGameNotFound(SgdbError):
    pass


class SgdbBadRequest(SgdbError):
    """Veio uma resposta, mas não a do SteamGridDB (um portal de rede, um proxy): não diz nada sobre o jogo."""


class SgdbNoImageFound(SgdbError):
    pass


def chave_aceita(chave: str) -> bool:
    """A chave cabe num cabeçalho HTTP? Com aspas curvas ou uma quebra de linha no meio, o pedido nem sairia. Vazia vale."""
    return chave.isascii() and chave.isprintable() and " " not in chave


def auth_error(res: requests.Response) -> SgdbAuthError:
    """O erro de um 401, qualquer que seja o corpo.

    Uma chave ruim costuma receber 401 do Cloudflare, em HTML: lido como JSON dava JSONDecodeError, que está em
    `SgdbManager.retryable_on`, e o caso era repetido três vezes e virava falha genérica, sem o diálogo que diria o que corrigir.
    """
    try:
        message = str(res.json()["errors"][0])
    except (ValueError, LookupError, TypeError):
        message = "SteamGridDB rejected the API key"
    return SgdbAuthError(message)


def _data_list(res: requests.Response) -> list:
    """O ``data`` de um 200 do SGDB, exigindo o formato documentado.

    Um 200 de outro formato (``{"success": false}`` de um proxy) levantava ``KeyError``, que os pickers não tratam:
    a thread morria e o diálogo ficava no spinner. Agora é ``SgdbBadRequest``.
    """
    try:
        payload = res.json()
    except ValueError as error:
        raise SgdbBadRequest(res.status_code) from error
    if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
        raise SgdbBadRequest(res.status_code)
    return payload["data"]


def pode_trocar_a_capa(game: Jogo) -> bool:
    """A busca automática pode pôr (ou trocar) a capa deste jogo?

    A escolhida pela pessoa fica sempre. As outras, só com "Priorizar o SteamGridDB", que não alcança os do PlayStation: lá a
    imagem oficial é a da PSN, fora de `covers_dir`, e uma capa escolhida antes de existir a marca não se distingue.
    """
    if game.blacklisted or game.capa_manual or game.capa_da_sessao is not None:
        return False
    if shared.schema.get_boolean("sgdb-prefer") and not game.do_playstation:
        return True
    return not any((shared.covers_dir / f"{game.game_id}{sufixo}").is_file() for sufixo in SUFIXOS_DE_CAPA)


class SgdbHelper:
    """Consultas ao SteamGridDB."""

    base_url = "https://www.steamgriddb.com/api/v2/"

    @property
    def auth_headers(self) -> dict[str, str]:
        key = shared.schema.get_string("sgdb-key").strip()
        if not chave_aceita(key):  # gravada por uma versão que não conferia
            raise SgdbAuthError("The API key has invalid characters")
        headers = {"Authorization": f"Bearer {key}"}
        return headers

    def get_game_id(self, game: Jogo) -> Any:
        """O id SGDB que melhor casa com o jogo. Pode levantar."""
        # A consulta é um segmento de caminho: precisa de URL-encode (espaços, ':', '&', acentos).
        query = clean_for_search(game.name)
        uri = f"{self.base_url}search/autocomplete/{quote(query, safe='')}"
        results = [r for r in self._lista(uri) if isinstance(r, dict)]
        if not results:
            raise SgdbGameNotFound(query)
        with_ids = [r for r in results if r.get("id") is not None]
        if not with_ids:
            raise SgdbBadRequest("no ids")
        # Pelo mesmo casamento de títulos da Steam, não por igualdade: a consulta é o nome *limpo* e os
        # resultados são crus. Um casamento confiante vence; senão o melhor plausível; sequência ou título alheio nunca.
        ranked = rank_candidates(query, with_ids)
        if not ranked:
            raise SgdbGameNotFound(query)
        return ranked[0][0]["id"]

    def _lista(self, uri: str, jogo: bool = True) -> list[dict]:
        """O ``data`` de uma resposta em lista; a única leitura de respostas do SteamGridDB.

        Levanta na chave recusada, com ``jogo`` no 404 (`SgdbGameNotFound`), e no que não é resposta dele (`SgdbBadRequest`).
        """
        _pausa.esperar()
        res = get_capped(uri, headers=self.auth_headers, timeout=10)
        _pausa.conferir(res)
        match res.status_code:
            case 200:
                return _data_list(res)
            case 401:
                raise auth_error(res)
            case 404 if jogo:
                raise SgdbGameNotFound(res.status_code)
            case _:
                # raise_for_status() só levanta em 4xx/5xx.
                res.raise_for_status()
                raise SgdbBadRequest(res.status_code)

    def search_games(self, query: str) -> list[dict]:
        # Busca sem resultado é lista vazia, não "jogo não encontrado": o 404 cai no `raise_for_status`.
        return self._lista(
            f"{self.base_url}search/autocomplete/{quote(query, safe='')}", jogo=False
        )

    def get_grids(
        self, game_id: str, animated: bool = False, dimensions: Optional[str] = None
    ) -> list[dict]:
        """Os grids (capas) de um jogo SGDB, com ao menos ``url`` e ``thumb``.

        ``dimensions`` (ex.: ``"600x900"``) é opcional: restringi-lo descarta a maioria das animadas, que raramente têm o tamanho exato.
        """
        params = []
        if dimensions:
            params.append(f"dimensions={dimensions}")
        if animated:
            params.append("types=animated")
        uri = f"{self.base_url}grids/game/{game_id}"
        if params:
            uri += "?" + "&".join(params)
        return self._lista(uri)

    def get_logos(self, game_id: str) -> list[dict]:
        """Os logos horizontais de um jogo SGDB, com ``url``, ``style`` e ``width``/``height``; escolher é com quem chama.

        Pede só estáticos, sem NSFW nem piada: o cabeçalho dos detalhes é marca, não lugar para animação.
        """
        return self._lista(
            f"{self.base_url}logos/game/{game_id}?types=static&nsfw=false&humor=false"
        )

    def get_image_uri(self, game_id: str, animated: bool = False) -> Any:
        uri = f"{self.base_url}grids/game/{game_id}?dimensions=600x900"
        if animated:
            uri += "&types=animated"
        data = self._lista(uri)
        if not data:
            raise SgdbNoImageFound()
        if not isinstance(data[0], dict) or not data[0].get("url"):
            raise SgdbBadRequest("no image url")
        return data[0]["url"]

    def conditionaly_update_cover(
        self, game: Jogo, additional_data: Optional[dict] = None
    ) -> bool:
        """Baixa a capa do jogo, se ele pode recebê-la (`pode_trocar_a_capa`); devolve se trocou.

        Levanta `SgdbGameNotFound` ou `SgdbNoImageFound` quando o SteamGridDB respondeu que não há; qualquer outra exceção é
        não ter conseguido perguntar ou baixar.
        """
        if not shared.schema.get_boolean("sgdb") or not pode_trocar_a_capa(game):
            return False

        try:
            sgdb_id = self.get_game_id(game)
        except (RequestException, SgdbError) as error:
            logging.warning(
                "%s while getting SGDB ID for %s", type(error).__name__, game.name
            )
            raise

        falha: Optional[Exception] = None
        for animada in (True, False) if shared.schema.get_boolean("sgdb-animated") else (False,):
            try:
                return self._baixar_capa(game, self.get_image_uri(sgdb_id, animated=animada), animada)
            except SgdbAuthError:
                raise
            except (SgdbError, RequestException) as error:
                logging.warning("%s while getting image for %s (animated=%s)", type(error).__name__, game.name, animada)
                if not isinstance(error, (SgdbGameNotFound, SgdbNoImageFound)):
                    falha = error

        if falha is not None:
            raise falha
        logging.warning(
            'No matching image found for game "%s" (SGDB ID %s)',
            game.name,
            sgdb_id,
        )
        raise SgdbNoImageFound()

    @staticmethod
    def _baixar_capa(game: Jogo, uri: str, animada: bool) -> bool:
        # Só duas capas animadas por vez: cada jogo busca numa thread própria e uma animada pode ter 200 MB (o dobro na RAM).
        with _downloads_animados if animada else contextlib.nullcontext():
            try:
                # download_bytes limita o tamanho e levanta em erro HTTP: uma página de erro nunca vira capa.
                content = download_bytes(
                    uri,
                    timeout=10,
                    max_bytes=MAX_ANIMATED_IMAGE_BYTES if animada else MAX_IMAGE_BYTES,
                    prazo_total=PRAZO_DA_ANIMADA if animada else None,
                )
            except RequestException as error:
                _pausa.conferir(error.response)
                raise
            tmp_file_path = _temporario("")
            converted = None
            try:
                tmp_file_path.write_bytes(content)
                # `convert_cover` recebe um Path (lê `.suffix`) e devolve None para o que não é imagem.
                converted = convert_cover(tmp_file_path)
                if converted is None:
                    raise SgdbBadRequest("unreadable image")
                # Conferido de novo na hora de gravar: a pessoa pode ter escolhido outra durante o download.
                return save_cover(game.game_id, converted, se=lambda: pode_trocar_a_capa(game))
            finally:
                # Remove o download e o temporário da conversão: `save_cover` copia, e ficariam no %TEMP% para sempre.
                tmp_file_path.unlink(missing_ok=True)
                if converted is not None and converted != tmp_file_path:
                    converted.unlink(missing_ok=True)
