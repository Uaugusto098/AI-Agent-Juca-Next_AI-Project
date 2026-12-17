"""Fábrica da aplicação FastAPI. Monta as peças e registra rotas, CORS e tratamento de erros.

Sem regra de negócio: `LookupError` vira 404 e `ValueError` vira 400, só isso.
"""

import asyncio
from collections.abc import AsyncIterator, Sequence
from contextlib import AsyncExitStack, asynccontextmanager
from pathlib import Path

import duckdb
from fastapi import FastAPI, Request, WebSocket
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from agente_comprovantes.adaptadores.canal.websocket import (
    BarramentoWebSocket,
    CanalWebSocket,
    instalar_filtro_winerror_10054,
)
from agente_comprovantes.adaptadores.repositorio.duckdb import RepositorioDuckDB
from agente_comprovantes.agente.copiloto_llm import GeradorTextoAPI, OrcamentoRascunho
from agente_comprovantes.agente.grafo import GrafoAgente
from agente_comprovantes.agente.sessao import GerenciadorSessoes
from agente_comprovantes.api import rotas_departamento, rotas_financeiro
from agente_comprovantes.api.esquemas import SaudeResponse, SolicitanteItem
from agente_comprovantes.api.eventos import criar_ao_evento
from agente_comprovantes.auditoria import RegistradorAuditoria
from agente_comprovantes.config import Configuracao
from agente_comprovantes.container import montar_memoria_duckdb, montar_provedor_llm
from agente_comprovantes.dominio.modelos import Solicitante


def _area_de(solicitantes: Sequence[SolicitanteItem]):  # type: ignore[no-untyped-def]
    por_email = {s.email.strip().lower(): s.area for s in solicitantes}

    def area(chave: str | None) -> str:
        return por_email.get((chave or "").strip().lower(), "")

    return area


def _itens(solicitantes: Sequence[Solicitante]) -> list[SolicitanteItem]:
    return [SolicitanteItem(nome=s.nome, email=s.email, area=s.area) for s in solicitantes]


def criar_app(
    *,
    gerenciador: GerenciadorSessoes | None = None,
    barramento: BarramentoWebSocket | None = None,
    configuracao: Configuracao | None = None,
    com_llm: bool = False,
    solicitantes: Sequence[Solicitante] | None = None,
    pasta_web: Path | None = None,
) -> FastAPI:
    config = configuracao or Configuracao()
    web = pasta_web or Path(__file__).resolve().parents[3] / "web"
    barramento = barramento or BarramentoWebSocket()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        # no Windows, silencia só o WinError 10054 benigno ao recarregar/fechar a aba
        instalar_filtro_winerror_10054(asyncio.get_running_loop())
        if gerenciador is not None:
            yield
            return
        async with AsyncExitStack() as pilha:
            # UMA conexão DuckDB, reutilizada em todas as requisições
            caminho = config.caminho_duckdb_ativo
            if not caminho.exists():  # connect() criaria um banco vazio em silêncio
                raise FileNotFoundError(
                    f"banco {caminho.name} não encontrado: rode `uv run agente sandbox` "
                    "(sandbox) ou `uv run agente carregar` (base oficial)."
                )
            conexao = duckdb.connect(str(caminho))
            pilha.callback(conexao.close)
            lidos = conexao.execute("SELECT nome, email, area FROM solicitantes ORDER BY nome")
            itens = [SolicitanteItem(nome=n, email=e, area=a) for n, e, a in lidos.fetchall()]
            canal = CanalWebSocket(barramento, _area_de(itens))
            repositorio = RepositorioDuckDB(conexao)
            centros = {c.codigo: c for c in repositorio.listar_centros()}
            provedor = None
            if com_llm:
                config.caminho_cache_llm.parent.mkdir(parents=True, exist_ok=True)
                conexao_cache = duckdb.connect(str(config.caminho_cache_llm))
                pilha.callback(conexao_cache.close)
                provedor = montar_provedor_llm(conexao_cache, configuracao=config).provedor
            memoria = montar_memoria_duckdb(conexao)  # mesma conexão única da API
            grafo = GrafoAgente(
                repositorio,
                centros=centros,
                fornecedores_conhecidos=repositorio.listar_fornecedores_conhecidos(),
                auditoria=RegistradorAuditoria(conexao),
                provedor_llm=provedor,
                ao_evento=criar_ao_evento(barramento.publicar_sync, canal),
                memoria=memoria,
            )
            app.state.gerenciador = GerenciadorSessoes(
                conexao, grafo, repositorio, centros, memoria=memoria
            )
            app.state.canal = canal
            app.state.solicitantes = itens
            # apoio lazy do financeiro: candidatos de alias e (só com --com-llm) o gerador
            app.state.fornecedores = repositorio.listar_fornecedores_conhecidos()
            if com_llm:
                app.state.gerador_texto = GeradorTextoAPI(config)
            yield

    app = FastAPI(title="Agente de Comprovantes", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"]
    )
    app.state.barramento = barramento
    # padrões do apoio lazy do financeiro: sem LLM e sem candidatos até a base ser aberta
    app.state.gerador_texto = None
    app.state.fornecedores = []
    app.state.orcamento_rascunho = OrcamentoRascunho()
    if gerenciador is not None:
        itens = _itens(solicitantes or [])
        app.state.gerenciador = gerenciador
        app.state.canal = CanalWebSocket(barramento, _area_de(itens))
        app.state.solicitantes = itens

    app.include_router(rotas_departamento.router)
    app.include_router(rotas_financeiro.router)

    @app.exception_handler(LookupError)
    async def _nao_encontrado(_request: Request, exc: LookupError) -> JSONResponse:
        return JSONResponse(status_code=404, content={"detail": str(exc)})

    @app.exception_handler(ValueError)
    async def _invalido(_request: Request, exc: ValueError) -> JSONResponse:
        return JSONResponse(status_code=400, content={"detail": str(exc)})

    @app.get("/saude", response_model=SaudeResponse)
    def saude() -> SaudeResponse:
        return SaudeResponse(status="ok", ambiente=config.ambiente, com_llm=com_llm)

    @app.websocket("/ws/eventos")
    async def eventos(websocket: WebSocket) -> None:
        await barramento.servir(websocket)

    # Interface Web: StaticFiles SÓ em /static (nunca na raiz, para não interceptar
    # /docs, /saude, /ws/eventos nem as rotas da API); as páginas saem por FileResponse.
    if (web / "static").is_dir():
        app.mount("/static", StaticFiles(directory=web / "static"), name="static")

    @app.get("/", include_in_schema=False)
    def pagina_hub() -> FileResponse:
        return FileResponse(web / "index.html")

    @app.get("/ui/departamento", include_in_schema=False)
    def pagina_departamento() -> FileResponse:
        return FileResponse(web / "departamento.html")

    @app.get("/ui/financeiro", include_in_schema=False)
    def pagina_financeiro() -> FileResponse:
        return FileResponse(web / "financeiro.html")

    return app
