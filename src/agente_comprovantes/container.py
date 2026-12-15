"""Composição das dependências do agente conforme o ambiente (por ora, só DuckDB)."""

import duckdb

from agente_comprovantes.adaptadores.repositorio import RepositorioDuckDB
from agente_comprovantes.agente.grafo import GrafoAgente
from agente_comprovantes.auditoria import RegistradorAuditoria


def montar_grafo_duckdb(
    conexao: duckdb.DuckDBPyConnection, *, com_auditoria: bool = True
) -> GrafoAgente:
    """Monta o grafo sobre uma conexão já aberta. Quem abriu a conexão é quem a fecha."""
    repositorio = RepositorioDuckDB(conexao)
    return GrafoAgente(
        repositorio,
        centros={c.codigo: c for c in repositorio.listar_centros()},
        fornecedores_conhecidos=repositorio.listar_fornecedores_conhecidos(),
        auditoria=RegistradorAuditoria(conexao) if com_auditoria else None,
    )
