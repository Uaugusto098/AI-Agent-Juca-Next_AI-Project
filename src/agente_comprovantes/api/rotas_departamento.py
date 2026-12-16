"""Rotas do app de departamento. Só chamam o `GerenciadorSessoes`: nenhuma regra aqui."""

from typing import Annotated

from fastapi import APIRouter, Depends, Request

from agente_comprovantes.agente.sessao import GerenciadorSessoes, ResumoConversa
from agente_comprovantes.api.esquemas import (
    ConversaResponse,
    CriarPedidoRequest,
    EscolherOpcaoRequest,
    ResponderMensagemRequest,
    SolicitanteItem,
)

router = APIRouter(tags=["departamento"])


def obter_gerenciador(request: Request) -> GerenciadorSessoes:
    gerenciador: GerenciadorSessoes = request.app.state.gerenciador
    return gerenciador


GerenciadorDep = Annotated[GerenciadorSessoes, Depends(obter_gerenciador)]


def _resposta(resumo: ResumoConversa) -> ConversaResponse:
    return ConversaResponse.model_validate(resumo)


@router.post("/pedidos", response_model=ConversaResponse)
def criar_pedido(corpo: CriarPedidoRequest, g: GerenciadorDep) -> ConversaResponse:
    return _resposta(g.iniciar_conversa(corpo.solicitante_id, corpo.texto, canal=corpo.canal))


@router.get("/conversas/{id_conversa}", response_model=ConversaResponse)
def obter_conversa(id_conversa: str, g: GerenciadorDep) -> ConversaResponse:
    return _resposta(g.obter_conversa(id_conversa) or _inexistente(id_conversa))


def _inexistente(id_conversa: str) -> ResumoConversa:
    raise LookupError(f"conversa não encontrada: {id_conversa}")


@router.post("/conversas/{id_conversa}/mensagens", response_model=ConversaResponse)
def responder_mensagem(
    id_conversa: str,
    corpo: ResponderMensagemRequest,
    g: GerenciadorDep,
) -> ConversaResponse:
    return _resposta(
        g.responder_mensagem(id_conversa, corpo.texto, solicitante_id=corpo.solicitante_id)
    )


@router.post("/conversas/{id_conversa}/escolher", response_model=ConversaResponse)
def escolher_opcao(
    id_conversa: str,
    corpo: EscolherOpcaoRequest,
    g: GerenciadorDep,
) -> ConversaResponse:
    return _resposta(
        g.escolher_opcao(id_conversa, corpo.indice, solicitante_id=corpo.solicitante_id)
    )


@router.get("/solicitantes", response_model=list[SolicitanteItem])
def listar_solicitantes(request: Request) -> list[SolicitanteItem]:
    itens: list[SolicitanteItem] = request.app.state.solicitantes
    return itens
