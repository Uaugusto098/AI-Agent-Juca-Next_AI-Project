"""Casos inéditos: o que a LLM classifica como fora do roteiro nunca é resolvido sozinho.

Na dúvida, `escalar`. Sem protocolo, sem arquivo e sem dado de pagamento na resposta.
"""

from agente_comprovantes.agente.estado import EstadoPedido, encerrar
from agente_comprovantes.dominio.modelos import Decisao, TipoPedido
from agente_comprovantes.resposta.templates import gerar_resposta_escalar

REGRA_INEDITO = "caso_inedito"
NO = "extrair"  # o rastro só tem nomes de nós; o inédito é decidido durante a extração

_MOTIVOS: dict[str, str] = {
    "varios_pagamentos": "Pedido de vários pagamentos de uma vez; escalar para o financeiro.",
    "fora_do_escopo": "Pedido fora do escopo de comprovantes; escalar para o financeiro.",
}


def tratar_caso_inedito(estado: EstadoPedido, tipo_pedido: TipoPedido) -> EstadoPedido:
    """`normal` devolve o estado intacto; qualquer outro tipo encerra em `escalar`."""
    if tipo_pedido == "normal":
        return estado
    estado.tipo_pedido = tipo_pedido
    motivo = _MOTIVOS.get(tipo_pedido, "Caso inédito; escalar para o financeiro.")
    return encerrar(
        estado,
        NO,
        Decisao(
            acao="escalar",
            protocolo="",
            arquivo="",
            regra=REGRA_INEDITO,
            motivo=motivo,
            resposta_rascunho=gerar_resposta_escalar(),
        ),
    )
