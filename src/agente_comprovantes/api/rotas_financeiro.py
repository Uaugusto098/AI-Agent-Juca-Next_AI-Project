"""Rotas do app do financeiro. Só chamam o `GerenciadorSessoes`: nenhuma regra aqui."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request

from agente_comprovantes.adaptadores.canal.websocket import CanalWebSocket
from agente_comprovantes.agente.copiloto_llm import (
    GeradorTexto,
    OrcamentoRascunho,
    sugerir_aliases_candidatos,
    sugerir_rascunho_com_origem,
)
from agente_comprovantes.agente.sessao import ItemEscalado
from agente_comprovantes.api.esquemas import (
    AliasResponse,
    CandidatoAliasResponse,
    EscaladoResponse,
    PagamentoPainelResponse,
    RascunhoResponse,
    ResolverEscaladoRequest,
    SugerirAliasRequest,
    SugerirRascunhoRequest,
    SugestaoAliasResponse,
)
from agente_comprovantes.api.rotas_departamento import GerenciadorDep
from agente_comprovantes.resposta.mascaramento import sanitizar_texto_log

router = APIRouter(prefix="/financeiro", tags=["financeiro"])


def obter_canal(request: Request) -> CanalWebSocket:
    canal: CanalWebSocket = request.app.state.canal
    return canal


CanalDep = Annotated[CanalWebSocket, Depends(obter_canal)]


def obter_gerador(request: Request) -> GeradorTexto | None:
    gerador: GeradorTexto | None = request.app.state.gerador_texto
    return gerador


def obter_orcamento(request: Request) -> OrcamentoRascunho:
    orcamento: OrcamentoRascunho = request.app.state.orcamento_rascunho
    return orcamento


def obter_fornecedores(request: Request) -> list[str]:
    fornecedores: list[str] = request.app.state.fornecedores
    return fornecedores


GeradorDep = Annotated[GeradorTexto | None, Depends(obter_gerador)]
OrcamentoDep = Annotated[OrcamentoRascunho, Depends(obter_orcamento)]
FornecedoresDep = Annotated[list[str], Depends(obter_fornecedores)]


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
        justificativa_interna=corpo.justificativa_interna,
        mensagem_solicitante=corpo.mensagem_solicitante,
        resolvido_por=corpo.resolvido_por,
        alias_aprendido=corpo.alias_aprendido,
    )
    conversa = g.obter_conversa(item.id_conversa)
    if conversa is not None:
        canal.notificar_resolucao(
            conversa.id_pedido, conversa.solicitante_id, conversa.acao or "", conversa.resposta
        )
    return EscaladoResponse.model_validate(item)


@router.post("/escalados/{id_escalonamento}/sugerir-rascunho", response_model=RascunhoResponse)
def sugerir_rascunho(
    id_escalonamento: str,
    corpo: SugerirRascunhoRequest,
    g: GerenciadorDep,
    gerador: GeradorDep,
    orcamento: OrcamentoDep,
) -> RascunhoResponse:
    """Sob demanda (clique do analista). Só sugere: nada é enviado nem gravado aqui."""
    item = g.obter_escalado(id_escalonamento) or _inexistente(id_escalonamento)
    sugerido = sugerir_rascunho_com_origem(
        item, corpo.topicos_analista, provedor=gerador, orcamento=orcamento
    )
    return RascunhoResponse(
        rascunho=sugerido.texto, origem=sugerido.origem, motivo_fallback=sugerido.motivo_fallback
    )


@router.post("/escalados/{id_escalonamento}/sugerir-alias", response_model=SugestaoAliasResponse)
def sugerir_alias(
    id_escalonamento: str,
    corpo: SugerirAliasRequest,
    g: GerenciadorDep,
    fornecedores: FornecedoresDep,
) -> SugestaoAliasResponse:
    """Até 5 candidatos pré-filtrados. Não grava: o apelido só entra pelo `resolver`."""
    item = g.obter_escalado(id_escalonamento) or _inexistente(id_escalonamento)
    termo = sanitizar_texto_log((corpo.termo or item.texto_pedido).strip())
    candidatos = sugerir_aliases_candidatos(termo, fornecedores)
    return SugestaoAliasResponse(
        termo=termo,
        candidatos=[CandidatoAliasResponse.model_validate(c) for c in candidatos],
    )


@router.get("/pagamentos", response_model=list[PagamentoPainelResponse])
def pesquisar_pagamentos(
    g: GerenciadorDep,
    q: Annotated[str, Query(max_length=100)] = "",
    limite: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[PagamentoPainelResponse]:
    """Consulta segura (visão `pagamentos`), conta mascarada e sem código de barras."""
    return [
        PagamentoPainelResponse.model_validate(p) for p in g.pesquisar_pagamentos(q, limite=limite)
    ]


@router.get("/aliases", response_model=list[AliasResponse])
def listar_aliases(g: GerenciadorDep) -> list[AliasResponse]:
    return [AliasResponse.model_validate(a) for a in g.listar_aliases()]
