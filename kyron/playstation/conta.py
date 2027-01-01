# conta.py
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""A conta PSN do usuário: guarda, renovação e desconexão.

O login é o do app móvel da PlayStation: o usuário entra em playstation.com no navegador e cola o NPSSO
(``playstation/janela.py``); o app o troca por um código e o código pelas chaves. O app nunca vê a senha.

Só a chave de renovação, a validade dela, o id da conta e o Online ID são guardados, todos cifrados, em
``contas/playstation.json``, pelas regras de ``conquistas/conta_da_loja.py``. A chave dura poucos dias e cada renovação
devolve outra. Desconectar (pelo usuário ou porque a Sony recusou a chave) nunca apaga os dados do
PlayStation (``playstation/dados.py``).

Nada de token, NPSSO, código, id da conta ou corpo de resposta vai para o log: só o tipo da exceção (o resto é de
``playstation/api.py``).
"""

import json
import time
from dataclasses import dataclass

import requests

from kyron.conquistas.conta_da_loja import Acesso, ContaDaLoja, Sessao
from kyron.playstation import api, dados

PAGINA_DE_LOGIN = api.PAGINA_DE_LOGIN


@dataclass(repr=False)
class _Sessao(Sessao):
    renovacao: str = ""
    renovacao_vence: float = 0.0


class _Conta(ContaDaLoja):
    loja = "PlayStation"
    arquivo = "playstation.json"
    campo = "cifrado"
    recusas = (api.RenovacaoRecusada,)

    def _aviso(self) -> str:
        return _("A conta PlayStation foi desconectada. Entre novamente para atualizar os jogos, o tempo de jogo e os troféus.")

    def _em_claro(self, sessao: _Sessao) -> dict[str, str]:
        return {}

    def _segredo(self, sessao: _Sessao) -> str:
        return json.dumps(
            {
                "renovacao": sessao.renovacao,
                "renovacao_vence": sessao.renovacao_vence,
                "id": sessao.conta,
                "nome": sessao.nome,
            },
            ensure_ascii=False,
        )

    def _montar(self, _dados: dict, segredo: str) -> _Sessao:
        guardado = json.loads(segredo)
        renovacao, vence, conta, nome_ = (guardado[chave] for chave in ("renovacao", "renovacao_vence", "id", "nome"))
        if not (isinstance(renovacao, str) and renovacao and isinstance(nome_, str)):
            raise ValueError("chave ou nome fora do formato")
        if not isinstance(conta, str) or not api._ACCOUNT_ID.fullmatch(conta):  # noqa: SLF001
            raise ValueError("id fora do formato")
        if type(vence) not in (int, float):
            raise ValueError("validade fora do formato")
        return _Sessao(nome_[:64], conta, renovacao=renovacao, renovacao_vence=float(vence))

    def _renovar(self, sessao: _Sessao, forcar: bool) -> Acesso:
        try:
            tokens = api.renovar(sessao.renovacao)
        except requests.HTTPError as erro:
            # A validade, sozinha, não desconecta (o relógio do PC pode estar adiantado): só confirma uma recusa sem o código dela.
            if erro.response is None or erro.response.status_code not in (400, 401) or sessao.renovacao_vence > time.time():
                raise
            raise api.RenovacaoRecusada() from erro
        self._trocar(sessao, renovacao=tokens.renovacao, renovacao_vence=tokens.renovacao_vence)
        return Acesso(tokens.acesso, tokens.vence)

    def conectar(self, npsso: str) -> None:
        """Troca o NPSSO pelas chaves, confere a conta, guarda e conecta.

        Levanta ``api.NpssoRecusado``, ``requests.RequestException``, ``ValueError`` ou ``OSError`` (não gravou: a conta
        sumiria na próxima abertura); quem chama é a janela de login, que mostra o que aconteceu.
        """
        tokens = api.tokens_do_codigo(api.codigo_do_npsso(npsso))
        conta, nome_ = api.id_e_nome(tokens.acesso)
        # A primeira sincronização depois do login é só o ponto de partida. Antes de gravar a conta: se o app morrer entre os
        # dois, a marca sem a conta não faz nada, e a conta sem a marca daria o tempo do intervalo como jogado hoje.
        if not dados.marcar_partida(conta, nome_):
            raise OSError("ponto de partida do PlayStation não gravado")
        self._publicar(
            _Sessao(nome_, conta, Acesso(tokens.acesso, tokens.vence), tokens.renovacao, tokens.renovacao_vence)
        )


_conta = _Conta()
carregar = _conta.carregar
conectar = _conta.conectar
conectada = _conta.conectada
nome = _conta.nome
id_da_conta = _conta.id_da_conta
ao_mudar = _conta.ao_mudar
autorizacao = _conta.autorizacao
gravar_pendente = _conta.gravar_pendente
sair = _conta.sair
