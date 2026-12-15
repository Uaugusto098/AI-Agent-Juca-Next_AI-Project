"""Configuração lida do ambiente e do `.env`."""

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Configuracao(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    ambiente: str = "sandbox"
    caminho_base: Path = Path("dados/entrada/base_candidato")
    # Banco gerado pela carga. `CAMINHO_DUCKDB` do .env aponta para o sandbox e não é usado aqui.
    caminho_duckdb_base: Path = Path("dados/processados/agente.duckdb")
