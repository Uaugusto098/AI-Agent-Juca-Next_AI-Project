"""Cache de extração em DuckDB e o decorador `ProvedorComCache` (cache + teto de chamadas).

O cache guarda a saída BRUTA da LLM: o custo está na chamada, e a validação depende do
cadastro de fornecedores, que pode mudar. Falhas e respostas degradadas nunca são gravadas.
"""

import hashlib
from datetime import UTC, datetime

import duckdb

from agente_comprovantes.adaptadores.llm.validacao import ResultadoBrutoLLM, SaidaBrutaLLM
from agente_comprovantes.dominio.modelos import ResultadoExtracao
from agente_comprovantes.dominio.portas import ProvedorLLM

_CRIAR_TABELA = """
CREATE TABLE IF NOT EXISTS cache_extracao (
    hash_chave TEXT PRIMARY KEY,
    versao_prompt TEXT,
    modelo TEXT,
    resultado_json TEXT,
    tokens_entrada INTEGER,
    tokens_saida INTEGER,
    criado_em TIMESTAMP
)
"""
_SEPARADOR = "\x1f"


def chave_cache(texto: str, data_envio: datetime, versao_prompt: str, modelo: str) -> str:
    """SHA-256 determinístico de (versão do prompt, modelo, data do pedido, texto)."""
    bruto = _SEPARADOR.join((versao_prompt, modelo, data_envio.isoformat(), texto))
    return hashlib.sha256(bruto.encode("utf-8")).hexdigest()


class CacheExtracaoDuckDB:
    """Lê e grava `cache_extracao` na conexão injetada (arquivo ou `:memory:`)."""

    def __init__(self, conexao: duckdb.DuckDBPyConnection) -> None:
        self._conexao = conexao
        self._conexao.execute(_CRIAR_TABELA)

    def obter(self, hash_chave: str) -> ResultadoBrutoLLM | None:
        linha = self._conexao.execute(
            "SELECT resultado_json, tokens_entrada, tokens_saida FROM cache_extracao "
            "WHERE hash_chave = ?",
            [hash_chave],
        ).fetchone()
        if linha is None:
            return None
        try:
            bruta = SaidaBrutaLLM.model_validate_json(linha[0])
        except ValueError:
            return None  # linha corrompida: trata como ausente e deixa a chamada refazer
        return ResultadoBrutoLLM.de_bruta(
            bruta, tokens_entrada=linha[1] or 0, tokens_saida=linha[2] or 0
        )

    def gravar(
        self, hash_chave: str, resultado: ResultadoBrutoLLM, *, versao_prompt: str, modelo: str
    ) -> None:
        self._conexao.execute(
            "INSERT OR REPLACE INTO cache_extracao VALUES (?, ?, ?, ?, ?, ?, ?)",
            [
                hash_chave,
                versao_prompt,
                modelo,
                resultado.bruta.model_dump_json(),
                resultado.tokens_entrada,
                resultado.tokens_saida,
                datetime.now(UTC).replace(tzinfo=None),
            ],
        )

    def total(self) -> int:
        linha = self._conexao.execute("SELECT count(*) FROM cache_extracao").fetchone()
        return int(linha[0]) if linha else 0


class ProvedorComCache:
    """Implementa `ProvedorLLM`: cache primeiro, teto de chamadas por execução depois.

    Teto atingido devolve um bruto vazio (o grafo degrada para `pedir_informacao`), sem
    chamar o provedor e sem gravar no cache. Falha do provedor interno propaga: quem chama
    (`tentar_extrair_com_retry`) decide tentar de novo ou degradar.
    """

    def __init__(
        self,
        interno: ProvedorLLM,
        cache: CacheExtracaoDuckDB,
        *,
        versao_prompt: str = "v1",
        modelo: str = "desconhecido",
        max_chamadas: int | None = None,
    ) -> None:
        self._interno = interno
        self._cache = cache
        self._versao_prompt = versao_prompt
        self._modelo = modelo
        self._max_chamadas = max_chamadas
        self.chamadas_provedor = 0
        self.cache_hits = 0
        self.bloqueios_orcamento = 0

    def extrair(self, texto: str, data_envio: datetime) -> ResultadoExtracao:
        chave = chave_cache(texto, data_envio, self._versao_prompt, self._modelo)
        guardado = self._cache.obter(chave)
        if guardado is not None:
            self.cache_hits += 1
            return guardado
        if self._max_chamadas is not None and self.chamadas_provedor >= self._max_chamadas:
            self.bloqueios_orcamento += 1
            return ResultadoBrutoLLM.de_bruta(SaidaBrutaLLM())
        self.chamadas_provedor += 1
        resultado = self._interno.extrair(texto, data_envio)
        if isinstance(resultado, ResultadoBrutoLLM):
            self._cache.gravar(
                chave, resultado, versao_prompt=self._versao_prompt, modelo=self._modelo
            )
        return resultado
