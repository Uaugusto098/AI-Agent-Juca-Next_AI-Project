"""Aprendizado sem retreino: aliases e casos confirmados por humano do financeiro.

Anti-memory-poisoning: toda gravação exige `confirmado_por` preenchido. Nada aqui é chamado
a partir do chat do solicitante; só a resolução do financeiro grava.
"""

import re
import threading
from collections.abc import Callable
from datetime import datetime

import duckdb
from pydantic import BaseModel, ConfigDict

from agente_comprovantes.dominio.modelos import Acao, Decisao, Pedido
from agente_comprovantes.tratamento.normalizacao import nome_normalizado

_CRIAR_ALIASES = """
CREATE TABLE IF NOT EXISTS aliases_aprendidos (
    alias_normalizado TEXT PRIMARY KEY,
    alias_original TEXT,
    fornecedor TEXT,
    confirmado_por TEXT,
    criado_em TIMESTAMP
)
"""
_CRIAR_CASOS = """
CREATE TABLE IF NOT EXISTS memoria_casos (
    id_pedido TEXT PRIMARY KEY,
    solicitante_id TEXT,
    canal TEXT,
    acao TEXT,
    regra TEXT,
    protocolo TEXT,
    arquivo TEXT,
    motivo TEXT,
    resposta_rascunho TEXT,
    confirmado_por TEXT,
    criado_em TIMESTAMP
)
"""


class AliasAprendido(BaseModel):
    model_config = ConfigDict(frozen=True)

    alias_normalizado: str
    alias_original: str
    fornecedor: str
    confirmado_por: str
    criado_em: datetime


def _exigir(valor: str, nome: str) -> str:
    limpo = valor.strip() if isinstance(valor, str) else ""
    if not limpo:
        raise ValueError(f"{nome} é obrigatório")
    return limpo


class MemoriaCasosDuckDB:
    """Implementa a porta `MemoriaCasos` sobre uma única conexão DuckDB injetada."""

    def __init__(
        self,
        conexao: duckdb.DuckDBPyConnection,
        *,
        agora: Callable[[], datetime] = datetime.now,
    ) -> None:
        self._con = conexao
        self._agora = agora
        self._lock = threading.Lock()
        with self._lock:
            self._con.execute(_CRIAR_ALIASES)
            self._con.execute(_CRIAR_CASOS)

    # --- aliases ------------------------------------------------------------

    def registrar_alias(self, alias: str, fornecedor: str, *, confirmado_por: str) -> None:
        alias_limpo = _exigir(alias, "alias")
        fornecedor_limpo = _exigir(fornecedor, "fornecedor")
        confirmador = _exigir(confirmado_por, "confirmado_por")
        with self._lock:
            self._con.execute(
                "INSERT OR REPLACE INTO aliases_aprendidos VALUES (?, ?, ?, ?, ?)",
                [
                    nome_normalizado(alias_limpo),
                    alias_limpo,
                    nome_normalizado(fornecedor_limpo),
                    confirmador,
                    self._agora(),
                ],
            )

    def buscar_alias(self, texto: str) -> str | None:
        normalizado = nome_normalizado(texto)
        if not normalizado:
            return None
        with self._lock:
            linhas = self._con.execute(
                "SELECT alias_normalizado, fornecedor FROM aliases_aprendidos "
                "ORDER BY length(alias_normalizado) DESC, alias_normalizado"
            ).fetchall()
        for alias, fornecedor in linhas:
            if re.search(rf"(?<!\w){re.escape(alias)}(?!\w)", normalizado):
                return str(fornecedor)
        return None

    def listar_aliases(self) -> list[AliasAprendido]:
        with self._lock:
            linhas = self._con.execute(
                "SELECT alias_normalizado, alias_original, fornecedor, confirmado_por, criado_em "
                "FROM aliases_aprendidos ORDER BY criado_em, alias_normalizado"
            ).fetchall()
        return [
            AliasAprendido(
                alias_normalizado=a,
                alias_original=o,
                fornecedor=f,
                confirmado_por=c,
                criado_em=t,
            )
            for a, o, f, c, t in linhas
        ]

    # --- casos --------------------------------------------------------------

    def registrar_caso(self, pedido: Pedido, decisao: Decisao, *, confirmado_por: str) -> None:
        confirmador = _exigir(confirmado_por, "confirmado_por")
        with self._lock:
            self._con.execute(
                "INSERT OR REPLACE INTO memoria_casos VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [
                    pedido.id_pedido,
                    pedido.solicitante_id,
                    pedido.canal,
                    decisao.acao,
                    decisao.regra,
                    decisao.protocolo,
                    decisao.arquivo,
                    decisao.motivo,
                    decisao.resposta_rascunho,
                    confirmador,
                    self._agora(),
                ],
            )

    def buscar_caso(self, id_pedido: str) -> Decisao | None:
        with self._lock:
            linha = self._con.execute(
                "SELECT acao, regra, protocolo, arquivo, motivo, resposta_rascunho "
                "FROM memoria_casos WHERE id_pedido = ?",
                [id_pedido],
            ).fetchone()
        if linha is None:
            return None
        acao: Acao = linha[0]
        return Decisao(
            acao=acao,
            regra=linha[1],
            protocolo=linha[2] or "",
            arquivo=linha[3] or "",
            motivo=linha[4] or "",
            resposta_rascunho=linha[5] or "",
        )
