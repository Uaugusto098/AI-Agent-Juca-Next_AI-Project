"""Composição das dependências do agente conforme o ambiente (por ora, só DuckDB)."""

import hashlib
from dataclasses import dataclass

import duckdb

from agente_comprovantes.adaptadores.llm.cache import CacheExtracaoDuckDB, ProvedorComCache
from agente_comprovantes.adaptadores.llm.provedor_api import ProvedorAPI, Transporte
from agente_comprovantes.adaptadores.repositorio import RepositorioDuckDB
from agente_comprovantes.agente.grafo import GrafoAgente
from agente_comprovantes.aprendizado.aliases import MemoriaCasosDuckDB
from agente_comprovantes.auditoria import RegistradorAuditoria
from agente_comprovantes.config import Configuracao

_TAMANHO_HASH_PROMPT = 8


@dataclass(frozen=True)
class LLMMontado:
    """O provedor de fallback (API + cache + teto) e o acesso aos seus contadores."""

    provedor: ProvedorComCache
    api: ProvedorAPI

    def contadores(self) -> dict[str, int]:
        """Chamadas ao provedor, cache, falhas (degradações), bloqueios de orçamento e tokens."""
        return {
            "chamadas_provedor": self.provedor.chamadas_provedor,
            "cache_hits": self.provedor.cache_hits,
            "falhas": self.api.falhas,
            "bloqueios_orcamento": self.provedor.bloqueios_orcamento,
            "tokens_entrada": self.api.tokens_entrada,
            "tokens_saida": self.api.tokens_saida,
        }


def montar_provedor_llm(
    conexao_cache: duckdb.DuckDBPyConnection,
    *,
    configuracao: Configuracao | None = None,
    transporte: Transporte | None = None,
) -> LLMMontado:
    """`ProvedorAPI` com cache em `conexao_cache` e teto de `llm_max_chamadas` por execução.

    A versão do prompt na chave do cache leva um hash do texto: editar o prompt sem trocar o
    nome da versão nunca reaproveita extrações antigas.
    """
    config = configuracao or Configuracao()
    api = ProvedorAPI(config, transporte=transporte)
    hash_prompt = hashlib.sha256(api.prompt.encode("utf-8")).hexdigest()[:_TAMANHO_HASH_PROMPT]
    provedor = ProvedorComCache(
        api,
        CacheExtracaoDuckDB(conexao_cache),
        versao_prompt=f"{config.llm_versao_prompt}:{hash_prompt}",
        modelo=config.llm_modelo,
        max_chamadas=config.llm_max_chamadas,
    )
    return LLMMontado(provedor=provedor, api=api)


def montar_memoria_duckdb(conexao: duckdb.DuckDBPyConnection) -> MemoriaCasosDuckDB:
    """Memória de aliases e casos na mesma conexão única (cria as tabelas se faltarem)."""
    return MemoriaCasosDuckDB(conexao)


def montar_grafo_duckdb(
    conexao: duckdb.DuckDBPyConnection,
    *,
    com_auditoria: bool = True,
    com_llm: bool = False,
    com_memoria: bool = False,
    conexao_cache: duckdb.DuckDBPyConnection | None = None,
    configuracao: Configuracao | None = None,
    transporte: Transporte | None = None,
    llm: LLMMontado | None = None,
) -> GrafoAgente:
    """Monta o grafo sobre uma conexão já aberta. Quem abriu a conexão é quem a fecha.

    Sem `com_llm` (e sem `llm` pronto) o grafo é 100% determinístico. Com `com_llm`, o cache
    vai em `conexao_cache` (se omitida, na própria `conexao`, que então precisa aceitar escrita).
    `com_memoria` fica desligado por padrão: `avaliar` e `prever` nunca usam aliases da demo.
    """
    repositorio = RepositorioDuckDB(conexao)
    if llm is None and com_llm:
        llm = montar_provedor_llm(
            conexao_cache or conexao, configuracao=configuracao, transporte=transporte
        )
    return GrafoAgente(
        repositorio,
        centros={c.codigo: c for c in repositorio.listar_centros()},
        fornecedores_conhecidos=repositorio.listar_fornecedores_conhecidos(),
        auditoria=RegistradorAuditoria(conexao) if com_auditoria else None,
        provedor_llm=llm.provedor if llm is not None else None,
        memoria=montar_memoria_duckdb(conexao) if com_memoria else None,
    )
