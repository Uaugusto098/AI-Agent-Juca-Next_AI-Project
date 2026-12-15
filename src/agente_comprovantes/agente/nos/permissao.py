"""Nó `permissao`: Regras 1 e 2. Roda antes de `ambiguidade` para nunca expor o proibido."""

from collections.abc import Mapping

from agente_comprovantes.agente.estado import EstadoPedido, encerrar, registrar
from agente_comprovantes.dominio.modelos import CentroCusto, Decisao
from agente_comprovantes.dominio.politica import REGRA_1, REGRA_2, tem_permissao
from agente_comprovantes.resposta.templates import gerar_resposta_escalar

NO = "permissao"


def permissao(estado: EstadoPedido, *, centros: Mapping[str, CentroCusto]) -> EstadoPedido:
    solicitante = estado.solicitante
    if solicitante is None:
        raise ValueError("permissao exige solicitante identificado")

    permitidos = []
    regras_bloqueio: set[str] = set()
    for pagamento in estado.candidatos:
        ok, regra = tem_permissao(solicitante, pagamento, centros)
        if ok:
            permitidos.append(pagamento)
        else:
            regras_bloqueio.add(regra)
    estado.candidatos_permitidos = permitidos

    if permitidos:
        registrar(estado, NO, f"{len(permitidos)} permitido(s) de {len(estado.candidatos)}")
        return estado

    regra = REGRA_1 if REGRA_1 in regras_bloqueio else REGRA_2
    estado.regra_bloqueio = regra
    motivo = (
        f"Centro de custo restrito; a área {solicitante.area} não está entre as autorizadas."
        if regra == REGRA_1
        else f"Pagamento fora da área do solicitante ({solicitante.area}); "
        "escalar para o financeiro."
    )
    return encerrar(
        estado,
        NO,
        Decisao(
            acao="escalar", motivo=motivo, regra=regra, resposta_rascunho=gerar_resposta_escalar()
        ),
    )
