"""Nó `responder`: um único pagamento permitido → `enviar` com a resposta do template."""

from agente_comprovantes.agente.estado import EstadoPedido, encerrar
from agente_comprovantes.dominio.modelos import Decisao
from agente_comprovantes.dominio.politica import REGRA_ENVIO
from agente_comprovantes.resposta.templates import gerar_resposta_enviar

NO = "responder"


def responder(estado: EstadoPedido) -> EstadoPedido:
    if len(estado.candidatos_permitidos) != 1:
        raise ValueError("responder exige exatamente um pagamento permitido")
    unico = estado.candidatos_permitidos[0]
    return encerrar(
        estado,
        NO,
        Decisao(
            acao="enviar",
            protocolo=unico.protocolo,
            arquivo=unico.arquivo,
            motivo="Pagamento único identificado; solicitante autorizado para o centro de custo.",
            regra=REGRA_ENVIO,
            resposta_rascunho=gerar_resposta_enviar(unico),
        ),
    )
