"""Nó `identificar`: o solicitante vem do cadastro, pela chave oficial do pedido."""

from agente_comprovantes.agente.estado import EstadoPedido, encerrar, registrar
from agente_comprovantes.dominio.modelos import Decisao
from agente_comprovantes.dominio.politica import REGRA_SOLICITANTE
from agente_comprovantes.dominio.portas import RepositorioComprovantes
from agente_comprovantes.resposta.templates import gerar_resposta_escalar

NO = "identificar"


def identificar(estado: EstadoPedido, *, repositorio: RepositorioComprovantes) -> EstadoPedido:
    chave = estado.pedido.solicitante_id
    solicitante = repositorio.obter_solicitante(chave) if chave is not None else None
    if solicitante is None:
        return encerrar(
            estado,
            NO,
            Decisao(
                acao="escalar",
                motivo="Solicitante não identificado pela chave oficial; escalar ao financeiro.",
                regra=REGRA_SOLICITANTE,
                resposta_rascunho=gerar_resposta_escalar(),
            ),
        )
    estado.solicitante = solicitante
    registrar(estado, NO, f"área {solicitante.area}")
    return estado
