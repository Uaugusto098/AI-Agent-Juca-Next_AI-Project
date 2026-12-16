"""Evento do painel (WebSocket) e o callback que liga o grafo ao barramento.

Todo texto sai por `sanitizar_texto_log`: nunca conta completa nem código de barras.
O callback só espelha o que o grafo já decidiu; não aplica regra nenhuma.
"""

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from agente_comprovantes.agente.estado import EstadoPedido, EventoNo
from agente_comprovantes.dominio.portas import CanalNotificacao
from agente_comprovantes.resposta.mascaramento import sanitizar_texto_log

TipoEvento = Literal["no_grafo", "notificacao_solicitante", "escalado_financeiro"]
EstimadorCusto = Callable[[EstadoPedido], float]


def _agora() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


class EventoPainel(BaseModel):
    tipo: TipoEvento
    id_pedido: str
    departamento: str = ""
    no: str = ""
    detalhe: str = ""
    acao: str = ""
    regra: str = ""
    uso_llm: bool = False
    custo_estimado_usd: float = 0.0
    timestamp: datetime = Field(default_factory=_agora)

    @field_validator("id_pedido", "departamento", "no", "detalhe", "acao", "regra")
    @classmethod
    def _sanitizar(cls, valor: str) -> str:
        return sanitizar_texto_log(valor)


def criar_ao_evento(
    publicar: Callable[[EventoPainel], None],
    canal: CanalNotificacao,
    estimador_custo: EstimadorCusto | None = None,
) -> Callable[[EstadoPedido, EventoNo], None]:
    """Callback do `GrafoAgente`: um `no_grafo` por nó e, na decisão final, as notificações."""

    def ao_evento(estado: EstadoPedido, evento: EventoNo) -> None:
        decisao = estado.decisao
        publicar(
            EventoPainel(
                tipo="no_grafo",
                id_pedido=estado.pedido.id_pedido,
                departamento=estado.solicitante.area if estado.solicitante else "",
                no=evento.no,
                detalhe=evento.detalhe,
                acao=decisao.acao if decisao else "",
                regra=decisao.regra if decisao else "",
                uso_llm=estado.uso_llm,
                custo_estimado_usd=estimador_custo(estado) if estimador_custo else 0.0,
                timestamp=evento.timestamp.replace(tzinfo=None),
            )
        )
        if decisao is not None and evento is estado.eventos[-1]:
            canal.responder_solicitante(estado.pedido, decisao)
            if decisao.acao == "escalar":
                canal.enfileirar_financeiro(estado.pedido, decisao)

    return ao_evento
