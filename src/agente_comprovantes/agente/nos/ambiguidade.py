"""Nó `ambiguidade`: Regra 3. Mais de um pagamento distinto permitido → perguntar."""

from agente_comprovantes.agente.estado import EstadoPedido, encerrar, registrar
from agente_comprovantes.dominio.modelos import Decisao
from agente_comprovantes.dominio.politica import REGRA_3, pagamentos_distintos
from agente_comprovantes.resposta.templates import gerar_resposta_pedir_informacao

NO = "ambiguidade"


def ambiguidade(estado: EstadoPedido) -> EstadoPedido:
    distintos = pagamentos_distintos(estado.candidatos_permitidos)
    if len(distintos) > 1:
        estado.opcoes_ambiguas = distintos
        return encerrar(
            estado,
            NO,
            Decisao(
                acao="pedir_informacao",
                motivo="Há mais de um pagamento possível; perguntar data ou valor.",
                regra=REGRA_3,
                resposta_rascunho=gerar_resposta_pedir_informacao(
                    "a data ou o valor", opcoes=distintos
                ),
            ),
        )
    estado.candidatos_permitidos = distintos
    registrar(estado, NO, f"{len(distintos)} pagamento distinto")
    return estado
