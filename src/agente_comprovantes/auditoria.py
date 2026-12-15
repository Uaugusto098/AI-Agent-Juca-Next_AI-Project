"""Auditoria: 1 linha por pedido na tabela `auditoria` e log JSON com dados mascarados."""

import json
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any, TextIO

import duckdb
import structlog

from agente_comprovantes.dominio.modelos import Decisao
from agente_comprovantes.resposta.mascaramento import (
    processador_mascaramento,
    sanitizar_identificador,
    sanitizar_texto_log,
)

_CRIAR_TABELA = """
CREATE TABLE IF NOT EXISTS auditoria (
    id_pedido VARCHAR PRIMARY KEY,
    timestamp TIMESTAMP NOT NULL,
    acao VARCHAR NOT NULL,
    regra VARCHAR NOT NULL,
    protocolo VARCHAR,
    arquivo VARCHAR,
    uso_llm BOOLEAN NOT NULL,
    nos_percorridos_json VARCHAR NOT NULL,
    motivo VARCHAR
)
"""


def configurar_logging(destino: TextIO | None = None) -> None:
    """Logs JSON, um evento por linha, com o mascaramento aplicado antes de renderizar."""
    structlog.configure(
        processors=[
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            processador_mascaramento,
            structlog.processors.JSONRenderer(ensure_ascii=False),
        ],
        logger_factory=structlog.PrintLoggerFactory(file=destino),
        cache_logger_on_first_use=False,
    )


class RegistradorAuditoria:
    """Grava a decisão de cada pedido. A conexão é injetada (arquivo ou `:memory:`).

    Reprocessar o mesmo `id_pedido` substitui a linha: sempre 1 linha por pedido.
    """

    def __init__(self, conexao: duckdb.DuckDBPyConnection, logger: Any | None = None) -> None:
        self._conexao = conexao
        self._logger = logger if logger is not None else structlog.get_logger("auditoria")
        self._conexao.execute(_CRIAR_TABELA)

    def registrar(
        self,
        id_pedido: str,
        decisao: Decisao,
        *,
        nos_percorridos: Sequence[str] = (),
        uso_llm: bool = False,
        momento: datetime | None = None,
    ) -> None:
        momento = momento or datetime.now(UTC).replace(tzinfo=None)
        id_limpo = sanitizar_identificador(id_pedido)
        protocolo = sanitizar_identificador(decisao.protocolo) or None
        arquivo = sanitizar_identificador(decisao.arquivo) or None
        regra = sanitizar_texto_log(decisao.regra)
        motivo = sanitizar_texto_log(decisao.motivo)
        nos_json = sanitizar_texto_log(json.dumps(list(nos_percorridos), ensure_ascii=False))
        self._conexao.execute(
            "INSERT OR REPLACE INTO auditoria VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                id_limpo,
                momento,
                decisao.acao,
                regra,
                protocolo,
                arquivo,
                uso_llm,
                nos_json,
                motivo,
            ],
        )
        self._logger.info(
            "pedido_processado",
            id_pedido=id_limpo,
            acao=decisao.acao,
            regra=regra,
            protocolo=protocolo,
            arquivo=arquivo,
            uso_llm=uso_llm,
            nos_percorridos=list(nos_percorridos),
            motivo=motivo,
        )
