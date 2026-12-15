"""Linha de comando: `uv run agente <comando>`."""

import json
import sys
from collections import Counter
from pathlib import Path
from typing import Annotated

import duckdb
import structlog
import typer

from .agente.grafo import formatar_rastro, houve_vazamento
from .auditoria import configurar_logging
from .config import Configuracao
from .container import montar_grafo_duckdb
from .dominio.modelos import Pedido
from .tratamento.carga import carregar as executar_carga

CAMINHO_SPLIT = Path("avaliacao/split.json")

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


def _ler_pedidos(conexao: duckdb.DuckDBPyConnection, ids: list[str]) -> list[Pedido]:
    """Pedidos na ordem de `ids`. O texto vai direto para o grafo, nunca para o terminal."""
    marcas = ", ".join("?" for _ in ids)
    linhas = conexao.execute(
        "SELECT id_pedido, canal, solicitante_id, texto, data_envio "
        f"FROM pedidos WHERE id_pedido IN ({marcas})",
        ids,
    ).fetchall()
    por_id = {
        i: Pedido(id_pedido=i, canal=c, solicitante_id=s, texto=t, data_envio=d)
        for i, c, s, t, d in linhas
    }
    faltando = [i for i in ids if i not in por_id]
    if faltando:
        raise typer.BadParameter(f"{len(faltando)} pedido(s) do split ausentes na tabela pedidos")
    return [por_id[i] for i in ids]


@app.command()
def amostra(
    limite: Annotated[int, typer.Option(min=1, max=150, help="Quantos pedidos de dev.")] = 10,
    base: Annotated[Path | None, typer.Option(help="Arquivo DuckDB da carga.")] = None,
    split: Annotated[Path | None, typer.Option(help="split.json (só a chave `dev`).")] = None,
) -> None:
    """Roda os primeiros pedidos de dev no grafo e mostra o rastro sanitizado e um resumo."""
    base = base or Configuracao().caminho_duckdb_base
    ids = [str(i) for i in json.loads((split or CAMINHO_SPLIT).read_text("utf-8"))["dev"]][:limite]
    configurar_logging(sys.stderr)
    try:
        with duckdb.connect(str(base)) as conexao:
            pedidos = _ler_pedidos(conexao, ids)
            grafo = montar_grafo_duckdb(conexao, com_auditoria=True)
            estados = [grafo.executar(pedido) for pedido in pedidos]
            marcas = ", ".join("?" for _ in ids)
            gravadas = conexao.execute(
                f"SELECT count(*) FROM auditoria WHERE id_pedido IN ({marcas})", ids
            ).fetchone()
    finally:
        structlog.reset_defaults()

    for estado in estados:
        typer.echo(formatar_rastro(estado))
    acoes = Counter(e.decisao.acao for e in estados if e.decisao)
    linhas = max(
        (len(e.decisao.resposta_rascunho.splitlines()) for e in estados if e.decisao), default=0
    )
    vazamentos = sum(houve_vazamento(e) for e in estados)
    typer.echo(f"pedidos: {len(estados)} | por ação: {dict(sorted(acoes.items()))}")
    typer.echo(f"auditoria: {gravadas[0] if gravadas else 0} linha(s) gravada(s)")
    typer.echo(f"máx. linhas na resposta: {linhas} | vazamentos de conta/boleto: {vazamentos}")
    if vazamentos:
        raise typer.Exit(code=1)
