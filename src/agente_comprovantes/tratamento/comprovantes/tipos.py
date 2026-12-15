"""Saída dos leitores: campos brutos, ainda sem normalização nem validação de contrato."""

from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field

ValorBruto = str | int | float | datetime | date | None


class RegistroBruto(BaseModel):
    """Um comprovante como apareceu na origem. A conta de destino fica completa."""

    model_config = ConfigDict(frozen=True)

    protocolo: str
    data: ValorBruto = None
    valor: ValorBruto = None
    favorecido: str | None = None
    documento: ValorBruto = None
    centro_custo: str | None = None
    forma: str | None = None
    conta_destino: str | None = None
    codigo_barras: str | None = None
    via: ValorBruto = None
    emitido: ValorBruto = None
    descricao: str | None = None
    autenticacao: str | None = None
    arquivo: str
    linha_origem: int
    aba: str | None = None
    layout: str


class LinhaRejeitada(BaseModel):
    """Linha ou elemento que o leitor não conseguiu recuperar (vai para quarentena)."""

    model_config = ConfigDict(frozen=True)

    arquivo: str
    linha_origem: int
    conteudo: str
    motivo: str
    aba: str | None = None


class ResultadoLeitura(BaseModel):
    """Resultado de um arquivo: registros + rejeitadas + ignoradas = total lido."""

    registros: list[RegistroBruto] = Field(default_factory=list)
    rejeitadas: list[LinhaRejeitada] = Field(default_factory=list)
    ignoradas: int = 0
