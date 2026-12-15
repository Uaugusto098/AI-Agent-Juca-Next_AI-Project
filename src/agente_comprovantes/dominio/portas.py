"""As 4 portas do agente. Só assinaturas: o "como" fica nos adaptadores."""

from collections.abc import Sequence
from datetime import date, datetime
from decimal import Decimal
from typing import Protocol, runtime_checkable

from agente_comprovantes.dominio.modelos import (
    CentroCusto,
    Decisao,
    Pagamento,
    Pedido,
    ResultadoExtracao,
    Solicitante,
)


@runtime_checkable
class ProvedorLLM(Protocol):
    """Extração estruturada de fallback. Nunca decide permissão nem escolhe protocolo."""

    def extrair(self, texto: str, data_envio: datetime) -> ResultadoExtracao: ...


@runtime_checkable
class RepositorioComprovantes(Protocol):
    """Acesso a cadastros e à visão `pagamentos` (1 registro por protocolo)."""

    def obter_solicitante(self, chave: str) -> Solicitante | None: ...

    def listar_centros(self) -> Sequence[CentroCusto]: ...

    def buscar_pagamentos(
        self,
        *,
        protocolo: str | None = None,
        fornecedor: str | None = None,
        valor: Decimal | None = None,
        tolerancia_valor: Decimal = Decimal(0),
        data_inicio: date | None = None,
        data_fim: date | None = None,
    ) -> Sequence[Pagamento]: ...


@runtime_checkable
class MemoriaCasos(Protocol):
    """Aliases e casos aprendidos. Gravar exige confirmação humana do financeiro."""

    def buscar_alias(self, texto: str) -> str | None: ...

    def registrar_alias(self, alias: str, fornecedor: str, *, confirmado_por: str) -> None: ...

    def buscar_caso(self, id_pedido: str) -> Decisao | None: ...

    def registrar_caso(self, pedido: Pedido, decisao: Decisao, *, confirmado_por: str) -> None: ...


@runtime_checkable
class CanalNotificacao(Protocol):
    """Saída: resposta ao solicitante original ou fila do financeiro."""

    def responder_solicitante(self, pedido: Pedido, decisao: Decisao) -> None: ...

    def enfileirar_financeiro(self, pedido: Pedido, decisao: Decisao) -> None: ...
