"""Linha de comando: `uv run agente <comando>`."""

from pathlib import Path
from typing import Annotated

import duckdb
import typer

from .config import Configuracao
from .tratamento.carga import carregar as executar_carga

# sem variáveis locais no traceback: elas conteriam dados da base
app = typer.Typer(no_args_is_help=True, pretty_exceptions_show_locals=False)


@app.callback()
def principal() -> None:
    """Agente de comprovantes."""


@app.command()
def carregar(
    base: Annotated[Path | None, typer.Option(help="Pasta da base de entrada.")] = None,
    saida: Annotated[Path | None, typer.Option(help="Arquivo DuckDB a gerar.")] = None,
) -> None:
    """Trata os comprovantes e grava o DuckDB. Imprime só números agregados."""
    configuracao = Configuracao()
    base = base or configuracao.caminho_base
    saida = saida or configuracao.caminho_duckdb_base
    saida.parent.mkdir(parents=True, exist_ok=True)
    with duckdb.connect(str(saida)) as conexao:
        resumo = executar_carga(base, conexao)
    typer.echo(resumo.model_dump_json(indent=2))
