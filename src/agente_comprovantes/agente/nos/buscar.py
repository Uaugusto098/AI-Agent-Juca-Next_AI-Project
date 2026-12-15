"""Nó `buscar`: consulta a visão `pagamentos` pela chave mais forte (Regra 5 se vazio)."""

from agente_comprovantes.agente.estado import EstadoPedido, encerrar, registrar
from agente_comprovantes.dominio.modelos import Decisao
from agente_comprovantes.dominio.politica import REGRA_5
from agente_comprovantes.dominio.portas import RepositorioComprovantes
from agente_comprovantes.resposta.templates import gerar_resposta_escalar

NO = "buscar"


def buscar(estado: EstadoPedido, *, repositorio: RepositorioComprovantes) -> EstadoPedido:
    campos = estado.campos
    if campos.protocolo is not None:
        candidatos = repositorio.buscar_pagamentos(protocolo=campos.protocolo.valor)
    else:
        candidatos = repositorio.buscar_pagamentos(
            fornecedor=campos.fornecedor.valor if campos.fornecedor else None,
            valor=campos.valor.valor if campos.valor else None,
            tolerancia_valor=estado.tolerancia_valor,
            data_inicio=estado.data_inicio,
            data_fim=estado.data_fim,
        )
    estado.candidatos = list(candidatos)
    if not estado.candidatos:
        return encerrar(
            estado,
            NO,
            Decisao(
                acao="escalar",
                motivo="Nenhum comprovante correspondente nos arquivos; escalar para o financeiro.",
                regra=REGRA_5,
                resposta_rascunho=gerar_resposta_escalar(),
            ),
        )
    registrar(estado, NO, f"{len(estado.candidatos)} candidato(s)")
    return estado
