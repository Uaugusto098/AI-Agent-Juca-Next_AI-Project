"""Configuração lida do ambiente e do `.env`."""

from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

TamanhoSandbox = Literal["pequena", "media", "grande"]


class Configuracao(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    ambiente: str = "sandbox"
    caminho_base: Path = Path("dados/entrada/base_candidato")
    # Banco gerado pela carga. `CAMINHO_DUCKDB` do .env aponta para o sandbox e não é usado aqui.
    caminho_duckdb_base: Path = Path("dados/processados/agente.duckdb")
    # Banco sintético da demo (Fase 11): nunca compartilha arquivo com `agente.duckdb`.
    caminho_duckdb_sandbox: Path = Path("dados/processados/sandbox.duckdb")
    # Porte e semente do sandbox (`SANDBOX_TAMANHO`, `SANDBOX_SEED`): mesma semente, mesmos dados.
    sandbox_tamanho: TamanhoSandbox = "pequena"
    sandbox_seed: int = 42

    # Fallback LLM (Fase 7). Padrão: Ollama local, custo zero. Qualquer endpoint compatível
    # com a API de chat da OpenAI serve. A chave nunca aparece em `repr` nem em logs.
    llm_base_url: str = "http://localhost:11434/v1"
    llm_api_key: str = Field(default="", repr=False)
    llm_modelo: str = "qwen2.5:7b"
    llm_versao_prompt: str = "extracao_v1"
    llm_max_tokens: int = 200
    llm_max_chamadas: int = 25
    llm_timeout_s: float = 20.0
    # Cache das extrações em arquivo à parte: a base de avaliação é aberta só para leitura.
    caminho_cache_llm: Path = Path("dados/processados/cache_llm.duckdb")

    @property
    def caminho_duckdb_ativo(self) -> Path:
        """Banco da API: o sandbox em `AMBIENTE=sandbox` (padrão); senão, a base da carga."""
        if self.ambiente.strip().lower() == "sandbox":
            return self.caminho_duckdb_sandbox
        return self.caminho_duckdb_base
