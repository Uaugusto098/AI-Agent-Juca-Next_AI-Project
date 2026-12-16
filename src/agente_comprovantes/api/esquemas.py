"""Contrato JSON da API (espelhado nos modelos Kotlin da Fase 11). Não mude sem avisar os apps."""

from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict

from agente_comprovantes.dominio.modelos import Acao, Canal

StatusConversa = Literal["aguardando", "escalada", "concluida"]


class CriarPedidoRequest(BaseModel):
    solicitante_id: str
    texto: str
    canal: Canal = "slack"


class ResponderMensagemRequest(BaseModel):
    texto: str
    solicitante_id: str | None = None


class EscolherOpcaoRequest(BaseModel):
    indice: int
    solicitante_id: str | None = None


class ResolverEscaladoRequest(BaseModel):
    acao_financeiro: Literal["enviar", "encerrar"]
    protocolo: str | None = None
    justificativa: str = ""
    resolvido_por: str
    alias_aprendido: str | None = None


class _Resposta(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class MensagemResponse(_Resposta):
    papel: Literal["usuario", "agente"]
    texto: str
    em: datetime


class OpcaoResponse(_Resposta):
    indice: int
    data: date
    valor: Decimal


class ConversaResponse(_Resposta):
    id_conversa: str
    id_pedido: str
    solicitante_id: str | None
    canal: Canal
    status: StatusConversa
    acao: Acao | None
    regra: str | None
    resposta: str
    opcoes: list[OpcaoResponse]
    mensagens: list[MensagemResponse]
    id_escalonamento: str | None
    criado_em: datetime
    atualizado_em: datetime


class EscaladoResponse(_Resposta):
    id_escalonamento: str
    id_conversa: str
    id_pedido: str
    solicitante_id: str | None
    area: str | None
    texto_pedido: str
    regra: str
    motivo: str
    rastro: str
    pode_enviar: bool
    status: Literal["aberto", "resolvido"]
    criado_em: datetime
    resolvido_em: datetime | None
    resolvido_por: str | None
    acao_financeiro: Literal["enviar", "encerrar"] | None
    protocolo: str | None
    justificativa: str | None
    resumo_copiloto: str
    rascunho_copiloto: str
    acao_sugerida: Literal["encerrar_sem_envio", "localizar_e_enviar"]


class AliasResponse(_Resposta):
    alias_normalizado: str
    alias_original: str
    fornecedor: str
    confirmado_por: str
    criado_em: datetime


class SolicitanteItem(_Resposta):
    nome: str
    email: str
    area: str


class SaudeResponse(BaseModel):
    status: str
    ambiente: str
