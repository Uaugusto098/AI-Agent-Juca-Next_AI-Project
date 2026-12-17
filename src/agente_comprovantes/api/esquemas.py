"""Contrato JSON da API (consumido pela interface Web em `web/`). Não mude sem avisar a UI."""

from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from agente_comprovantes.agente.copiloto_llm import MotivoFallback, OrigemRascunho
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
    # `justificativa` fica por retrocompatibilidade; a interna, quando preenchida, prevalece.
    justificativa: str = ""
    justificativa_interna: str | None = Field(default=None, max_length=2000)
    # Texto ao solicitante: sempre sanitizado no gerenciador; vazio mantém o padrão.
    mensagem_solicitante: str | None = Field(default=None, max_length=1000)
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


class PagamentoPainelResponse(_Resposta):
    """Consulta do financeiro: só conta mascarada; sem conta completa nem código de barras."""

    protocolo: str
    data: date
    valor: Decimal
    fornecedor: str
    centro_custo: str
    area_dona: str | None
    restrito: bool
    forma: str | None
    conta_mascarada: str | None
    arquivo: str


class SugerirRascunhoRequest(BaseModel):
    topicos_analista: str = ""


class RascunhoResponse(BaseModel):
    """Sugestão para o analista revisar: nunca é enviada nem gravada pela rota."""

    rascunho: str
    origem: OrigemRascunho
    motivo_fallback: MotivoFallback | None = None


class SugerirAliasRequest(BaseModel):
    termo: str | None = None


class CandidatoAliasResponse(_Resposta):
    fornecedor: str
    pontuacao: float


class SugestaoAliasResponse(BaseModel):
    """No máximo 5 candidatos. Gravar um apelido exige `resolver` com `confirmado_por`."""

    termo: str
    candidatos: list[CandidatoAliasResponse]
    confirmacao_obrigatoria: Literal[True] = True


class SolicitanteItem(_Resposta):
    nome: str
    email: str
    area: str


class SaudeResponse(BaseModel):
    status: str
    ambiente: str
    com_llm: bool = False
