"""Contratos do domínio. Módulo puro: sem banco, API, CLI ou LLM."""

from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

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
