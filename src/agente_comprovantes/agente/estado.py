"""Estado que passa de nó em nó. Cada nó lê o que precisa e escreve só o seu pedaço."""

from datetime import UTC, date, datetime
from decimal import Decimal

from pydantic import BaseModel, Field

from agente_comprovantes.dominio.modelos import (
    CamposExtraidos,
    Decisao,
    Pagamento,
    Pedido,
    Solicitante,
    TipoPedido,
)


class EventoNo(BaseModel):
    """Uma passagem por um nó. Alimenta a auditoria e o rastro legível no terminal."""

    no: str
    timestamp: datetime
    detalhe: str


class EstadoPedido(BaseModel):
    """A "ficha" do pedido. Mutável: os nós atualizam e devolvem o mesmo objeto."""

    pedido: Pedido
    solicitante: Solicitante | None = None
    campos: CamposExtraidos = Field(default_factory=CamposExtraidos)
    tolerancia_valor: Decimal = Decimal(0)
    data_inicio: date | None = None
    data_fim: date | None = None
    candidatos: list[Pagamento] = Field(default_factory=list)
    candidatos_permitidos: list[Pagamento] = Field(default_factory=list)
    regra_bloqueio: str | None = None
    opcoes_ambiguas: list[Pagamento] = Field(default_factory=list)
    uso_llm: bool = False
    tipo_pedido: TipoPedido = "normal"
    decisao: Decisao | None = None
    eventos: list[EventoNo] = Field(default_factory=list)


def registrar(estado: EstadoPedido, no: str, detalhe: str) -> None:
    """Anexa o evento do nó. É o único relógio do pacote: só carimba o evento."""
    estado.eventos.append(EventoNo(no=no, timestamp=datetime.now(UTC), detalhe=detalhe))


def encerrar(estado: EstadoPedido, no: str, decisao: Decisao) -> EstadoPedido:
    """Define a decisão final do pedido e registra o evento do nó que encerrou."""
    estado.decisao = decisao
    registrar(estado, no, f"{decisao.acao} ({decisao.regra})")
    return estado
