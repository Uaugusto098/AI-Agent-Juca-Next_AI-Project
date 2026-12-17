"""Linha de comando: `uv run agente <comando>`."""

import json
import sys
import time
from collections import Counter
from collections.abc import Iterator
from pathlib import Path
from typing import Annotated, get_args
from urllib.parse import urlparse

import duckdb
import structlog
import typer

from .agente.grafo import formatar_rastro, houve_vazamento
from .auditoria import configurar_logging
from .avaliacao.avaliar import avaliar_dev, avaliar_holdout
from .avaliacao.prever import executar_previsao
from .config import Configuracao, TamanhoSandbox
from .container import montar_grafo_duckdb, montar_provedor_llm
from .dominio.modelos import Pedido
from .sandbox import executar_cenarios, limpar_dinamicas, recriar_sandbox
from .tratamento.carga import carregar as executar_carga

CAMINHO_SPLIT = Path("avaliacao/split.json")
CAMINHO_METRICAS = Path("resultados/metricas_treino.json")
CAMINHO_ERROS = Path("resultados/erros_dev.csv")
CAMINHO_METRICAS_HOLDOUT = Path("resultados/metricas_holdout.json")
TETO_CHAMADAS_HOLDOUT = 10
CAMINHO_PREDICOES = Path("resultados/predicoes.csv")
CAMINHO_METRICAS_PREVISAO = Path("resultados/metricas_previsao.json")
TOTAL_PREVISOES = 7800
CAMINHO_CENARIOS = Path("cenarios")

# sem variáveis locais no traceback: elas conteriam dados da base
app = typer.Typer(no_args_is_help=True, pretty_exceptions_show_locals=False)


def _avisar_falhas(falhas: int) -> None:
    """Falha do provedor degrada o pedido em silêncio: o aviso não pode depender do JSON."""
    if falhas > 0:
        typer.echo(
            f"AVISO: {falhas} falha(s) do provedor LLM; os pedidos afetados foram degradados "
            "(tokens e extrações da LLM podem estar incompletos). Confira modelo e endpoint.",
            err=True,
        )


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


@app.command()
def avaliar(
    base: Annotated[Path | None, typer.Option(help="Arquivo DuckDB da carga.")] = None,
    split: Annotated[Path | None, typer.Option(help="split.json (só a chave `dev`).")] = None,
    saida_metricas: Annotated[Path, typer.Option(help="JSON de métricas agregadas.")] = (
        CAMINHO_METRICAS
    ),
    saida_erros: Annotated[Path, typer.Option(help="CSV de erros (fora do Git).")] = (
        CAMINHO_ERROS
    ),
    com_llm: Annotated[
        bool,
        typer.Option(
            "--com-llm/--sem-llm",
            help="Liga o fallback LLM (pode custar; respeita o teto de chamadas do .env).",
        ),
    ] = False,
) -> None:
    """Avalia o agente nos 150 pedidos de dev. Imprime só números agregados."""
    configuracao = Configuracao()
    base = base or configuracao.caminho_duckdb_base
    with duckdb.connect(str(base), read_only=True) as conexao:
        if not com_llm:
            metricas = avaliar_dev(conexao, split or CAMINHO_SPLIT, saida_metricas, saida_erros)
        else:
            # o cache grava: vai para um arquivo à parte, a base segue só para leitura
            configuracao.caminho_cache_llm.parent.mkdir(parents=True, exist_ok=True)
            with duckdb.connect(str(configuracao.caminho_cache_llm)) as conexao_cache:
                llm = montar_provedor_llm(conexao_cache, configuracao=configuracao)
                typer.echo(
                    f"LLM ligado: modelo {configuracao.llm_modelo} em "
                    f"{urlparse(configuracao.llm_base_url).hostname}, "
                    f"teto de {configuracao.llm_max_chamadas} chamadas.",
                    err=True,
                )
                metricas = avaliar_dev(
                    conexao, split or CAMINHO_SPLIT, saida_metricas, saida_erros, llm=llm
                )
    typer.echo(json.dumps(metricas, ensure_ascii=False, indent=2))
    _avisar_falhas(int(metricas["fallback_llm"]["falhas"]))
    if metricas["envios_indevidos"]:
        raise typer.Exit(code=1)


@app.command("avaliar-holdout")
def avaliar_holdout_cmd(
    base: Annotated[Path | None, typer.Option(help="Arquivo DuckDB da carga.")] = None,
    split: Annotated[Path | None, typer.Option(help="split.json (só a chave `holdout`).")] = None,
    saida_metricas: Annotated[Path, typer.Option(help="JSON de métricas agregadas.")] = (
        CAMINHO_METRICAS_HOLDOUT
    ),
    com_llm: Annotated[
        bool,
        typer.Option(
            "--com-llm/--sem-llm",
            help="Liga o fallback LLM (pode custar; teto de 10 chamadas nesta etapa).",
        ),
    ] = False,
) -> None:
    """Avalia o agente nos 50 pedidos de holdout, UMA ÚNICA VEZ. Imprime só agregados."""
    configuracao = Configuracao()
    base = base or configuracao.caminho_duckdb_base
    with duckdb.connect(str(base), read_only=True) as conexao:
        if not com_llm:
            metricas = avaliar_holdout(conexao, split or CAMINHO_SPLIT, saida_metricas)
        else:
            teto = min(configuracao.llm_max_chamadas, TETO_CHAMADAS_HOLDOUT)
            limitada = configuracao.model_copy(update={"llm_max_chamadas": teto})
            limitada.caminho_cache_llm.parent.mkdir(parents=True, exist_ok=True)
            with duckdb.connect(str(limitada.caminho_cache_llm)) as conexao_cache:
                llm = montar_provedor_llm(conexao_cache, configuracao=limitada)
                typer.echo(
                    f"LLM ligado: modelo {limitada.llm_modelo} em "
                    f"{urlparse(limitada.llm_base_url).hostname}, teto de {teto} chamadas.",
                    err=True,
                )
                metricas = avaliar_holdout(conexao, split or CAMINHO_SPLIT, saida_metricas, llm=llm)
    typer.echo(json.dumps(metricas, ensure_ascii=False, indent=2))
    _avisar_falhas(int(metricas["fallback_llm"]["falhas"]))
    if metricas["envios_indevidos"]:
        raise typer.Exit(code=1)


@app.command()
def prever(
    base: Annotated[Path | None, typer.Option(help="Arquivo DuckDB da carga.")] = None,
    saida: Annotated[Path, typer.Option(help="CSV de predições.")] = CAMINHO_PREDICOES,
    saida_metricas: Annotated[Path, typer.Option(help="JSON de resumo agregado.")] = (
        CAMINHO_METRICAS_PREVISAO
    ),
    treino: Annotated[
        Path | None, typer.Option(help="respostas_treino.csv (só a linha 1 é lida).")
    ] = None,
    com_llm: Annotated[
        bool,
        typer.Option("--com-llm/--sem-llm", help="Liga o fallback LLM (pode custar)."),
    ] = True,
    max_chamadas: Annotated[
        int, typer.Option(min=0, help="Teto rígido de chamadas ao provedor LLM.")
    ] = 600,
) -> None:
    """Processa os pedidos sem gabarito e grava o CSV. Imprime só o resumo agregado."""
    configuracao = Configuracao()
    base = base or configuracao.caminho_duckdb_base
    treino = treino or configuracao.caminho_base / "treino" / "respostas_treino.csv"
    with duckdb.connect(str(base), read_only=True) as conexao:
        if not com_llm:
            metricas = executar_previsao(
                conexao,
                caminho_saida=saida,
                caminho_metricas=saida_metricas,
                caminho_treino=treino,
                com_llm=False,
                total_esperado=TOTAL_PREVISOES,
            )
        else:
            configuracao.caminho_cache_llm.parent.mkdir(parents=True, exist_ok=True)
            with duckdb.connect(str(configuracao.caminho_cache_llm)) as conexao_cache:
                typer.echo(
                    f"LLM ligado: modelo {configuracao.llm_modelo} em "
                    f"{urlparse(configuracao.llm_base_url).hostname}, "
                    f"teto de {max_chamadas} chamadas.",
                    err=True,
                )
                metricas = executar_previsao(
                    conexao,
                    caminho_saida=saida,
                    caminho_metricas=saida_metricas,
                    caminho_treino=treino,
                    com_llm=True,
                    max_chamadas=max_chamadas,
                    conexao_cache=conexao_cache,
                    configuracao=configuracao,
                    total_esperado=TOTAL_PREVISOES,
                )
    typer.echo(json.dumps(metricas, ensure_ascii=False, indent=2))
    _avisar_falhas(int(metricas["falhas"]))
    if not metricas["validacao_csv"]["ok"] or metricas["violacoes_integridade"]["total"]:
        raise typer.Exit(code=1)


@app.command()
def servir(
    host: Annotated[str, typer.Option(help="Interface de rede (0.0.0.0 para os tablets).")] = (
        "0.0.0.0"  # noqa: S104
    ),
    port: Annotated[int, typer.Option(help="Porta HTTP/WebSocket.")] = 8000,
    com_llm: Annotated[
        bool, typer.Option("--com-llm/--sem-llm", help="Liga o fallback LLM (respeita o teto).")
    ] = False,
) -> None:
    """Sobe a API FastAPI + WebSocket sobre a base carregada (um único processo escritor)."""
    import uvicorn

    from .api.app import criar_app

    uvicorn.run(criar_app(com_llm=com_llm), host=host, port=port)


@app.command()
def sandbox(
    pasta: Annotated[Path, typer.Option(help="Pasta com os cenários `*.yaml`.")] = CAMINHO_CENARIOS,
    tamanho: Annotated[
        str | None,
        typer.Option(
            help="Porte do banco: pequena (~50), media (~5.000) ou grande (~150.000 comprovantes). "
            "Padrão: SANDBOX_TAMANHO ou pequena."
        ),
    ] = None,
    seed: Annotated[
        int | None,
        typer.Option(help="Semente dos dados sintéticos. Padrão: SANDBOX_SEED ou 42."),
    ] = None,
) -> None:
    """Recria o banco do sandbox, roda os cenários da demo (sem LLM) e mostra PASS/FAIL."""
    configuracao = Configuracao()
    caminho = configuracao.caminho_duckdb_sandbox
    if caminho.resolve() == configuracao.caminho_duckdb_base.resolve():
        raise typer.BadParameter("o sandbox não pode usar o mesmo arquivo da base oficial")
    porte = tamanho if tamanho is not None else configuracao.sandbox_tamanho
    if porte not in get_args(TamanhoSandbox):
        raise typer.BadParameter(
            f"tamanho inválido: {porte!r} (use {', '.join(get_args(TamanhoSandbox))})",
            param_hint="--tamanho",
        )
    semente = seed if seed is not None else configuracao.sandbox_seed
    inicio = time.perf_counter()
    recriar_sandbox(caminho, tamanho=porte, seed=semente)
    geracao_s = time.perf_counter() - inicio
    with duckdb.connect(str(caminho)) as conexao:
        contagem = conexao.execute("SELECT count(*) FROM comprovantes").fetchone()
        total = int(contagem[0]) if contagem else 0
        resultados = executar_cenarios(pasta, conexao=conexao, repopular=False)
        limpar_dinamicas(conexao)  # a demo começa do estado inicial, não do último cenário
    typer.echo(
        f"sandbox {porte} | seed {semente} | {total} comprovantes | gerado em {geracao_s:.2f}s"
    )
    for r in resultados:
        typer.echo(f"{'PASS' if r.passou else 'FAIL'}  {r.arquivo}  {r.nome}")
        for falha in r.falhas:
            typer.echo(f"      - {falha}")
    aprovados = sum(r.passou for r in resultados)
    typer.echo(f"{aprovados}/{len(resultados)} cenários passaram | banco: {caminho.name}")
    if not resultados or aprovados != len(resultados):
        raise typer.Exit(code=1)


def _ler_linhas_interativas() -> Iterator[str]:
    """Linhas digitadas até EOF/Ctrl-C; `typer.prompt` levanta `Abort` nesses casos."""
    while True:
        try:
            yield typer.prompt("você", default="", show_default=False)
        except typer.Abort:
            return


@app.command("testar-individual")
def testar_individual(
    solicitante: Annotated[
        str, typer.Option(help="E-mail ou área do solicitante simulado (seed do sandbox).")
    ] = "Marketing",
    com_llm: Annotated[
        bool,
        typer.Option(
            "--com-llm/--sem-llm",
            help="Liga o fallback LLM da sessão (pode custar; respeita o teto de chamadas).",
        ),
    ] = False,
    salvar_artefatos: Annotated[
        bool,
        typer.Option(
            "--salvar-artefatos",
            help="Grava o pacote sanitizado em saida/teste_individual/<id_sessao>/ (fora do Git).",
        ),
    ] = False,
) -> None:
    """Conversa de teste com frases livres num banco efêmero (nada oficial é tocado)."""
    from .teste_individual import SessaoIndividual, executar_repl

    try:
        sessao = SessaoIndividual(
            solicitante=solicitante, com_llm=com_llm, salvar_artefatos=salvar_artefatos
        )
    except ValueError as erro:
        raise typer.BadParameter(str(erro)) from erro
    typer.echo(
        "Isolamento: banco DuckDB :memory: (agente.duckdb e sandbox.duckdb não são abertos); "
        + (
            "artefatos em saida/teste_individual/<id_sessao>/."
            if salvar_artefatos
            else "nada é gravado em disco, exceto /exportar (cenarios/propostos/)."
        )
    )
    if com_llm:
        typer.echo("AVISO: --com-llm pode gerar chamadas pagas ao provedor do .env.", err=True)
    with sessao:
        executar_repl(sessao, _ler_linhas_interativas(), typer.echo)
    if salvar_artefatos:  # gravados ao fechar a sessão
        typer.echo(f"artefatos gravados em saida/teste_individual/{sessao.id_sessao}/")
