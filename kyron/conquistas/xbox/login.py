"""O login da conta Microsoft pelo navegador padrão.

Abre a página de login da Microsoft (OAuth, código de autorização com PKCE S256) e recebe a volta numa porta livre em ``127.0.0.1`` (o Entra ignora a porta nos redirecionamentos ``localhost``). O app nunca vê a senha, e o servidor só aceita a volta com o ``state`` deste pedido.

A troca do código pelas chaves (``conta.conectar``) faz rede e roda na thread do servidor, nunca na principal. ``ao_terminar`` é chamado uma única vez, na thread principal, e o servidor sempre é fechado. Nada de código, URL com ``code=`` nem corpo de resposta vai para o log.
"""

import base64
import enum
import hashlib
import html
import http.server
import logging
import os
import secrets
import socket
import threading
import time
import urllib.parse
from typing import Callable, Optional

from kyron import idioma
from kyron.conquistas.xbox import conta
from kyron.utils.thread_principal import na_thread_principal

_TEMPO_DA_CONEXAO = 5


def _texto(ok: bool) -> str:
    """Página de retorno do login no idioma ativo (literais aqui para o extrator de traduções achá-los)."""
    if ok:
        return _("Login concluído. Pode fechar esta aba e voltar ao Kyron.")
    return _("O login não foi concluído. Pode fechar esta aba.")


class Resultado(enum.Enum):
    OK = enum.auto()
    CANCELADO = enum.auto()
    SEM_PERFIL_XBOX = enum.auto()
    CONTA_INFANTIL = enum.auto()
    FALHOU = enum.auto()
    SEM_NAVEGADOR = enum.auto()
    PRAZO_ESGOTADO = enum.auto()
    SEM_PORTA = enum.auto()


def _abrir_navegador(url: str) -> None:
    os.startfile(url)  # type: ignore[attr-defined]  # pylint: disable=no-member


_pendente: Optional["Pedido"] = None


def _pagina(texto: str) -> bytes:
    return (
        f'<!doctype html><html lang="{idioma.atual()}"><meta charset="utf-8"><title>Kyron</title>'
        f'<body style="font-family:sans-serif;margin:3em"><p>{html.escape(texto)}</p></body></html>'
    ).encode("utf-8")


class _Servidor(http.server.ThreadingHTTPServer):
    # Uma thread por conexão: a conexão ociosa não segura a volta real nem o laço do prazo, e fechar o servidor não espera por elas.
    daemon_threads = True
    block_on_close = False
    # No Windows, o `SO_REUSEADDR` do `HTTPServer` deixa outro programa escutar na mesma porta e ficar com a volta do login.
    allow_reuse_address = False

    def server_bind(self) -> None:
        self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


class Pedido:

    def __init__(self, ao_terminar: Callable[[Resultado], None], prazo: float) -> None:
        self._ao_terminar = ao_terminar
        self._prazo = time.monotonic() + prazo
        self._verificador = secrets.token_urlsafe(64)
        self._estado = secrets.token_urlsafe(24)
        self._terminou = threading.Event()
        self._fim = threading.Lock()
        pedido = self

        class _Volta(http.server.BaseHTTPRequestHandler):
            # Uma conexão aberta sem requisição (pré-conexão do navegador, outro processo local) não pode segurar a thread para sempre.
            timeout = _TEMPO_DA_CONEXAO

            def do_GET(self) -> None:  # noqa: N802
                pedido._receber(self)  # pylint: disable=protected-access

            def log_message(self, *_args) -> None:
                pass

        self._servidor = _Servidor(("127.0.0.1", 0), _Volta)
        self._servidor.timeout = 0.2
        self._trocando = False
        self.porta: int = self._servidor.server_port
        # Sem barra no fim.
        self.retorno = f"http://localhost:{self.porta}"

    def url(self) -> str:
        desafio = (
            base64.urlsafe_b64encode(hashlib.sha256(self._verificador.encode("ascii")).digest())
            .rstrip(b"=")
            .decode("ascii")
        )
        return (
            conta.AUTORIZAR
            + "?"
            + urllib.parse.urlencode(
                {
                    "client_id": conta.CLIENT_ID,
                    "response_type": "code",
                    "redirect_uri": self.retorno,
                    "scope": conta.ESCOPO,
                    "state": self._estado,
                    "code_challenge": desafio,
                    "code_challenge_method": "S256",
                    "prompt": "select_account",
                }
            )
        )

    def _servir(self) -> None:
        try:
            while not self._terminou.is_set() and time.monotonic() < self._prazo:
                self._servidor.handle_request()
            # Saiu do laço sem cancelar nem concluir: o prazo acabou. (`_terminar`
            # não faz nada se o pedido já terminou.)
            self._terminar(Resultado.PRAZO_ESGOTADO)
        except Exception:  # pylint: disable=broad-exception-caught
            # Cancelar fecha o servidor por baixo da espera: não é falha.
            if not self._terminou.is_set():
                logging.warning("Falha no retorno do login da conta Microsoft", exc_info=True)
                self._terminar(Resultado.FALHOU)
        finally:
            self._terminar(Resultado.CANCELADO)

    @staticmethod
    def _responder(pedido_http, status: int, texto: str) -> None:
        try:
            pedido_http.send_response(status)
            pedido_http.send_header("Content-Type", "text/html; charset=utf-8")
            pedido_http.end_headers()
            pedido_http.wfile.write(_pagina(texto))
        except OSError:
            pass  # a aba foi fechada antes da resposta

    def _receber(self, pedido_http) -> None:
        consulta = urllib.parse.parse_qs(urllib.parse.urlparse(pedido_http.path).query)
        valor = {chave: valores[0] for chave, valores in consulta.items() if valores}
        if self._terminou.is_set() or not secrets.compare_digest(
            valor.get("state", "").encode("utf-8"), self._estado.encode("utf-8")
        ):
            self._responder(pedido_http, 400, _texto(False))
            return
        with self._fim:
            # Com uma thread por conexão, só a primeira volta válida troca o código.
            repetida = self._trocando
            self._trocando = True
        if repetida:
            self._responder(pedido_http, 400, _texto(False))
            return
        resultado = Resultado.CANCELADO
        try:
            if "code" in valor:
                resultado = self._trocar(valor["code"])
        finally:
            self._responder(pedido_http, 200, _texto(resultado is Resultado.OK))
            # Cancelar durante a troca já entregou o CANCELADO, mas a conta ficou conectada: o OK que chega depois
            # também é entregue (quem ouve decide pelo estado da conta). Falha depois do cancelar não entrega nada.
            if not self._terminar(resultado) and resultado is Resultado.OK:
                na_thread_principal(self._entregar, resultado)

    def _trocar(self, codigo: str) -> Resultado:
        try:
            conta.conectar(codigo, self._verificador, self.retorno)
        except conta.SemPerfilXbox:
            return Resultado.SEM_PERFIL_XBOX
        except conta.ContaInfantil:
            return Resultado.CONTA_INFANTIL
        except Exception as erro:  # pylint: disable=broad-exception-caught
            # Recusada, rede fora, resposta fora do formato, o que for: o login
            # falhou e só o tipo do erro vai para o log.
            logging.info("Login da conta Microsoft falhou (%s)", type(erro).__name__)
            return Resultado.FALHOU
        return Resultado.OK

    def _terminar(self, resultado: Resultado) -> bool:
        """Entrega ``resultado`` se o pedido ainda não terminou; devolve se terminou agora."""
        global _pendente  # pylint: disable=global-statement
        with self._fim:
            if self._terminou.is_set():
                return False
            self._terminou.set()
        if _pendente is self:
            _pendente = None
        na_thread_principal(self._entregar, resultado)
        return True

    def _entregar(self, resultado: Resultado) -> None:
        try:
            self._servidor.server_close()
        except OSError:
            pass
        try:
            self._ao_terminar(resultado)
        except Exception:  # pylint: disable=broad-exception-caught
            logging.warning("Falha ao concluir o login da conta Microsoft", exc_info=True)

    def cancelar(self) -> None:
        self._terminar(Resultado.CANCELADO)
        # Já aqui, e não só no `_entregar`: no `aboutToQuit` o laço acabou e a entrega na principal não roda.
        # O `_servir` trata o fechar por baixo da espera.
        try:
            self._servidor.server_close()
        except OSError:
            pass


def entrar(
    ao_terminar: Callable[[Resultado], None],
    abrir: Callable[[str], None] = _abrir_navegador,
    prazo: float = 300,
) -> Pedido:
    """Abre o login no navegador. Thread principal; `ao_terminar` roda nela. Levanta ``OSError`` se a porta local não abriu."""
    global _pendente  # pylint: disable=global-statement
    cancelar_pendente()
    pedido = Pedido(ao_terminar, prazo)
    _pendente = pedido
    threading.Thread(target=pedido._servir, daemon=True).start()  # pylint: disable=protected-access
    try:
        abrir(pedido.url())
    except Exception as erro:  # pylint: disable=broad-exception-caught
        logging.info("Navegador não abriu para o login (%s)", type(erro).__name__)
        pedido._terminar(Resultado.SEM_NAVEGADOR)  # pylint: disable=protected-access
    return pedido


def cancelar_pendente() -> None:
    """Cancela o login em curso, se houver (fechamento do app ou das Preferências)."""
    pedido = _pendente
    if pedido is not None:
        pedido.cancelar()
