"""Nó `verificar_info`: Regra 6, precisa haver ao menos uma chave de busca."""

from agente_comprovantes.agente.estado import EstadoPedido, encerrar, registrar
from agente_comprovantes.dominio.modelos import Decisao
from agente_comprovantes.dominio.politica import REGRA_6, tem_chave_de_busca
from agente_comprovantes.resposta.templates import gerar_resposta_pedir_informacao

NO = "verificar_info"


def verificar_info(estado: EstadoPedido) -> EstadoPedido:
    if not tem_chave_de_busca(estado.campos):
        return encerrar(
            estado,
            NO,
            Decisao(
                acao="pedir_informacao",
                motivo="Pedido sem dados para identificar o pagamento; perguntar data ou valor.",
                regra=REGRA_6,
                resposta_rascunho=gerar_resposta_pedir_informacao(
                    "o protocolo, o fornecedor, a data ou o valor do pagamento"
                ),
            ),
        )
    registrar(estado, NO, "chave de busca presente")
    return estado
