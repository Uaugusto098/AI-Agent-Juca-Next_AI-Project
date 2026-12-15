"""Contratos do domínio. Módulo puro: sem banco, API, CLI ou LLM."""

from datetime import date, datetime
from decimal import Decimal
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

TipoDocumento = Literal["CPF", "CNPJ"]
Forma = Literal["PIX", "TED", "BOLETO"]
OrigemCentroCusto = Literal["arquivo", "fornecedor_padrao"]

PADRAO_PROTOCOLO = r"^PAG-\d{4}-\d{6}$"
PADRAO_CENTRO_CUSTO = r"^CC-[A-Z]{2,4}-\d{2}$"


class Comprovante(BaseModel):
    """Um comprovante normalizado. A conta de destino fica completa; quem mascara é a resposta."""

    model_config = ConfigDict(frozen=True)

    protocolo: str = Field(pattern=PADRAO_PROTOCOLO)
    data: date
    valor: Decimal = Field(gt=0, max_digits=14, decimal_places=2)
    favorecido: str = Field(min_length=1)
    favorecido_normalizado: str = Field(min_length=1)
    documento: str | None = Field(default=None, pattern=r"^(\d{11}|\d{14})$")
    tipo_documento: TipoDocumento | None = None
    centro_custo: str = Field(pattern=PADRAO_CENTRO_CUSTO)
    cc_origem: OrigemCentroCusto
    forma: Forma | None = None
    conta_destino: str | None = None
    codigo_barras: str | None = None
    via: Literal[1, 2] = 1
    emitido: datetime | None = None
    descricao: str | None = None
    autenticacao: str | None = None
    arquivo: str
    linha_origem: int
    aba: str | None = None
    layout: str


class CentroCusto(BaseModel):
    """Centro de custo do cadastro. `restrito` guarda o texto original (ex.: "sim (...)")."""

    model_config = ConfigDict(frozen=True)

    codigo: str = Field(min_length=1)
    descricao: str
    area_dona: str = Field(min_length=1)
    restrito: str = ""

    @property
    def e_restrito(self) -> bool:
        """Lido só da coluna `restrito`: qualquer valor que comece com "sim" restringe."""
        return self.restrito.strip().lower().startswith("sim")


class Solicitante(BaseModel):
    """Quem pede. `email` é a chave oficial única e serve de `Pedido.solicitante_id`."""

    model_config = ConfigDict(frozen=True)

    nome: str = Field(min_length=1)
    email: str = Field(min_length=1)  # domínio `.example`: sem validação estrita de TLD
    area: str = Field(min_length=1)
    id_slack: str | None = None

    @property
    def chave(self) -> str:
        return self.email.strip().lower()


Canal = Literal["csv", "slack", "email"]


class Pedido(BaseModel):
    """Pedido no formato único dos três canais. O texto fica bruto, sem interpretação."""

    model_config = ConfigDict(frozen=True)

    id_pedido: str = Field(min_length=1)
    canal: Canal
    solicitante_id: str | None = None  # `None` = solicitante_desconhecido
    texto: str
    data_envio: datetime

    @property
    def solicitante_desconhecido(self) -> bool:
        return self.solicitante_id is None


class Fornecedor(BaseModel):
    model_config = ConfigDict(frozen=True)

    razao_social: str
    documento: str | None = None
    centro_custo_padrao: str | None = None


class Pagamento(BaseModel):
    """Registro consolidado da visão `pagamentos` (1 por protocolo, 2ª via vence)."""

    model_config = ConfigDict(frozen=True)

    protocolo: str = Field(pattern=PADRAO_PROTOCOLO)
    data: date
    valor: Decimal = Field(gt=0, max_digits=14, decimal_places=2)
    fornecedor: str = Field(min_length=1)
    favorecido_normalizado: str = Field(min_length=1)
    documento: str | None = Field(default=None, pattern=r"^(\d{11}|\d{14})$")
    tipo_documento: TipoDocumento | None = None
    centro_custo: str = Field(pattern=PADRAO_CENTRO_CUSTO)
    cc_origem: OrigemCentroCusto
    forma: Forma | None = None
    conta_destino: str | None = None
    codigo_barras: str | None = None
    via: Literal[1, 2] = 1
    emitido: datetime | None = None
    arquivo: str = Field(min_length=1)

    @model_validator(mode="after")
    def _tipo_documento_coerente(self) -> Self:
        if self.documento is None:
            esperado: TipoDocumento | None = None
        else:
            esperado = "CPF" if len(self.documento) == 11 else "CNPJ"
        if self.tipo_documento != esperado:
            raise ValueError(
                f"tipo_documento {self.tipo_documento!r} incoerente com o documento "
                f"(esperado {esperado!r})"
            )
        return self


OrigemCampo = Literal["regex", "cadastro", "alias", "llm"]


class CampoExtraido[T](BaseModel):
    """Valor extraído do pedido e de onde ele veio."""

    model_config = ConfigDict(frozen=True)

    valor: T
    origem: OrigemCampo


class CamposExtraidos(BaseModel):
    """O que se conseguiu extrair do texto do pedido. Tudo opcional."""

    model_config = ConfigDict(frozen=True)

    protocolo: CampoExtraido[str] | None = None
    fornecedor: CampoExtraido[str] | None = None
    valor: CampoExtraido[Decimal] | None = None
    data: CampoExtraido[date] | None = None


TipoPedido = Literal["normal", "varios_pagamentos", "fora_do_escopo"]


class ResultadoExtracao(BaseModel):
    """Retorno do fallback de extração (LLM ou outro provedor)."""

    model_config = ConfigDict(frozen=True)

    campos: CamposExtraidos
    tipo_pedido: TipoPedido = "normal"


Acao = Literal["enviar", "pedir_informacao", "escalar"]
MAX_LINHAS_RESPOSTA = 5


class Decisao(BaseModel):
    """Veredito do agente. Fora de `enviar`, protocolo e arquivo são sempre vazios."""

    model_config = ConfigDict(frozen=True)

    acao: Acao
    protocolo: str = ""
    arquivo: str = ""
    motivo: str
    regra: str
    resposta_rascunho: str = ""

    @model_validator(mode="after")
    def _invariantes(self) -> Self:
        if self.acao == "enviar":
            if not self.protocolo or not self.arquivo:
                raise ValueError("enviar exige protocolo e arquivo preenchidos")
        elif self.protocolo or self.arquivo:
            raise ValueError(f"{self.acao} não pode carregar protocolo nem arquivo")
        linhas = [linha for linha in self.resposta_rascunho.splitlines() if linha.strip()]
        if len(linhas) > MAX_LINHAS_RESPOSTA:
            raise ValueError(f"resposta_rascunho excede {MAX_LINHAS_RESPOSTA} linhas")
        return self
