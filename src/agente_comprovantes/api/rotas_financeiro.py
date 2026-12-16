"""Rotas do app do financeiro. Só chamam o `GerenciadorSessoes`: nenhuma regra aqui."""

from typing import Annotated

from fastapi import APIRouter, Depends, Request

from agente_comprovantes.adaptadores.canal.websocket import CanalWebSocket
from agente_comprovantes.agente.sessao import ItemEscalado
from agente_comprovantes.api.esquemas import (
    AliasResponse,
    EscaladoResponse,
    ResolverEscaladoRequest,
)
from agente_comprovantes.api.rotas_departamento import GerenciadorDep

router = APIRouter(prefix="/financeiro", tags=["financeiro"])


def obter_canal(request: Request) -> CanalWebSocket:
    canal: CanalWebSocket = request.app.state.canal
    return canal


CanalDep = Annotated[CanalWebSocket, Depends(obter_canal)]


@router.get("/escalados", response_model=list[EscaladoResponse])
def listar_escalados(g: GerenciadorDep, status: str | None = "aberto") -> list[EscaladoResponse]:
    return [EscaladoResponse.model_validate(i) for i in g.listar_escalados(status)]


@router.get("/escalados/{id_escalonamento}", response_model=EscaladoResponse)
def obter_escalado(id_escalonamento: str, g: GerenciadorDep) -> EscaladoResponse:
    return EscaladoResponse.model_validate(
        g.obter_escalado(id_escalonamento) or _inexistente(id_escalonamento)
    )


def _inexistente(id_escalonamento: str) -> ItemEscalado:
    raise LookupError(f"escalado não encontrado: {id_escalonamento}")


@router.post("/escalados/{id_escalonamento}/resolver", response_model=EscaladoResponse)
def resolver_escalado(
    id_escalonamento: str,
    corpo: ResolverEscaladoRequest,
    g: GerenciadorDep,
    canal: CanalDep,
) -> EscaladoResponse:
    item = g.resolver_escalado(
        id_escalonamento,
        acao_financeiro=corpo.acao_financeiro,
        protocolo=corpo.protocolo,
        justificativa=corpo.justificativa,
        resolvido_por=corpo.resolvido_por,
        alias_aprendido=corpo.alias_aprendido,
    )
    conversa = g.obter_conversa(item.id_conversa)
    if conversa is not None:
        canal.notificar_resolucao(
            conversa.id_pedido, conversa.solicitante_id, conversa.acao or "", conversa.resposta
        )
    return EscaladoResponse.model_validate(item)


@router.get("/aliases", response_model=list[AliasResponse])
def listar_aliases(g: GerenciadorDep) -> list[AliasResponse]:
    return [AliasResponse.model_validate(a) for a in g.listar_aliases()]
