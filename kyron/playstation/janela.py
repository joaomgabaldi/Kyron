# janela.py
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""O que a janela de login da PlayStation diz: a página da PlayStation abre no navegador, o usuário entra, abre a
página do NPSSO e cola o código que ela mostra.

A regra e a tela são de `modelos/contas.py` (`LoginDaLoja`) e de `JanelaDeLogin.qml`; aqui só os textos.
"""

from kyron.modelos.contas import Loja
from kyron.playstation import api, conta

LOJA = Loja(
    titulo=_("Entrar na conta PlayStation"),
    passos=(
        _("1. Entre na sua conta na página que foi aberta no navegador."),
        _('2. Abra o endereço abaixo e copie o código exibido em "npsso".'),
        _("3. Cole o código abaixo."),
    ),
    rotulo_do_campo=_("Código npsso"),
    multilinha=False,
    botao_da_pagina=_("Abrir o endereço"),
    url_do_botao=api.PAGINA_DO_NPSSO,
    aviso_sem_navegador=_("Não foi possível abrir o navegador. Acesse playstation.com manualmente."),
    mostra_endereco=True,
    # O passo 2 aponta para este endereço: ele fica sempre à vista, não só sem navegador.
    endereco_fixo=api.PAGINA_DO_NPSSO,
    texto_recusado=_("O código não foi aceito. Entre novamente na sua conta e copie um novo código."),
    texto_falhou=_("Não foi possível entrar na conta PlayStation."),
    log="PlayStation",
    conta=conta,
    extrair=api.extrair_npsso,
    recusa=api.NpssoRecusado,
    argumento=lambda _texto, npsso: npsso,
)
