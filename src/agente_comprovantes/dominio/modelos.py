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
