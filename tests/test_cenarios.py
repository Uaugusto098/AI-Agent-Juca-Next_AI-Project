"""Cenários da demo (Fase 11) em DuckDB `:memory:`, sem LLM e sem tocar `agente.duckdb`."""

from collections.abc import Iterator
from pathlib import Path

import duckdb
import pytest
from fastapi.testclient import TestClient

from agente_comprovantes.api.app import criar_app
from agente_comprovantes.config import Configuracao
from agente_comprovantes.sandbox import (
    CODIGO_BARRAS_44,
    CODIGO_BARRAS_47,
    carregar_cenarios,
    executar_cenarios,
    popular_sandbox,
    recriar_sandbox,
)

PASTA = Path(__file__).resolve().parents[1] / "cenarios"
ARQUIVOS = sorted(p.name for p in PASTA.glob("*.yaml"))


@pytest.fixture
def conexao() -> Iterator[duckdb.DuckDBPyConnection]:
    with duckdb.connect(":memory:") as con:
        yield con


def test_sao_exatamente_sete_cenarios() -> None:
    assert len(ARQUIVOS) == 7
    assert [c["arquivo"] for c in carregar_cenarios(PASTA)] == ARQUIVOS


@pytest.mark.parametrize("arquivo", ARQUIVOS)
def test_cenario_passa(arquivo: str, conexao: duckdb.DuckDBPyConnection) -> None:
    resultados = {r.arquivo: r for r in executar_cenarios(PASTA, conexao=conexao)}
    assert resultados[arquivo].passou, resultados[arquivo].falhas


def test_cenarios_sao_independentes_e_repetiveis(conexao: duckdb.DuckDBPyConnection) -> None:
    """O alias do cenário 5 não vaza: rodar a suíte duas vezes dá o mesmo resultado."""
    primeira = executar_cenarios(PASTA, conexao=conexao)
    segunda = executar_cenarios(PASTA, conexao=conexao)
    assert all(r.passou for r in primeira), [r.falhas for r in primeira if not r.passou]
    assert [r.passou for r in segunda] == [r.passou for r in primeira]


def test_cenario_com_resultado_errado_falha(
    conexao: duckdb.DuckDBPyConnection, tmp_path: Path
) -> None:
    (tmp_path / "errado.yaml").write_text(
        "nome: errado\n"
        "passos:\n"
        "  - acao: iniciar\n"
        "    solicitante: marta.souza@olx.example\n"
        "    texto: Preciso de um comprovante.\n"
        "    esperado:\n"
        "      acao: enviar\n",
        encoding="utf-8",
    )
    (resultado,) = executar_cenarios(tmp_path, conexao=conexao)
    assert not resultado.passou
    assert "acao" in resultado.falhas[0]


# --- isolamento ---------------------------------------------------------------


@pytest.mark.parametrize("ambiente", ["sandbox", " SandBox ", "SANDBOX"])
def test_ambiente_sandbox_aponta_para_o_sandbox(ambiente: str) -> None:
    config = Configuracao(ambiente=ambiente)
    assert config.caminho_duckdb_ativo == config.caminho_duckdb_sandbox
    assert config.caminho_duckdb_ativo.name == "sandbox.duckdb"
    assert config.caminho_duckdb_ativo.name != "agente.duckdb"


def test_outro_ambiente_usa_a_base_da_carga() -> None:
    config = Configuracao(ambiente="avaliacao")
    assert config.caminho_duckdb_ativo == config.caminho_duckdb_base


def test_recriar_sandbox_recusa_a_base_oficial(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="base oficial"):
        recriar_sandbox(tmp_path / "agente.duckdb")
    assert not (tmp_path / "agente.duckdb").exists()


def test_popular_sandbox_recusa_conexao_com_tabelas_da_base(
    conexao: duckdb.DuckDBPyConnection,
) -> None:
    conexao.execute("CREATE TABLE pedidos (id_pedido VARCHAR)")
    with pytest.raises(ValueError, match="base oficial"):
        popular_sandbox(conexao)


def test_recriar_sandbox_apaga_o_estado_anterior(tmp_path: Path) -> None:
    caminho = tmp_path / "sandbox.duckdb"
    recriar_sandbox(caminho)
    with duckdb.connect(str(caminho)) as con:
        con.execute("CREATE TABLE sujeira (x INT)")
    recriar_sandbox(caminho)
    with duckdb.connect(str(caminho), read_only=True) as con:
        tabelas = {t[0] for t in con.execute("SHOW TABLES").fetchall()}
    assert "sujeira" not in tabelas
    assert {"comprovantes", "pagamentos", "solicitantes", "centros_custo"} <= tabelas


def test_api_em_sandbox_sem_banco_falha_sem_criar_arquivo(tmp_path: Path) -> None:
    config = Configuracao(ambiente="sandbox", caminho_duckdb_sandbox=tmp_path / "sandbox.duckdb")
    with (
        pytest.raises(FileNotFoundError, match="agente sandbox"),
        TestClient(criar_app(configuracao=config)),
    ):
        pass
    assert not (tmp_path / "sandbox.duckdb").exists()


def test_api_em_sandbox_abre_so_o_banco_do_sandbox(tmp_path: Path) -> None:
    caminho = tmp_path / "sandbox.duckdb"
    recriar_sandbox(caminho)
    config = Configuracao(
        ambiente="sandbox",
        caminho_duckdb_sandbox=caminho,
        caminho_duckdb_base=tmp_path / "agente.duckdb",  # inexistente: abrir seria erro
    )
    with TestClient(criar_app(configuracao=config)) as cliente:
        assert cliente.get("/saude").json()["ambiente"] == "sandbox"
    assert not (tmp_path / "agente.duckdb").exists()


# --- dados sintéticos -----------------------------------------------------------


def test_seed_cobre_formas_boletos_e_segunda_via(conexao: duckdb.DuckDBPyConnection) -> None:
    popular_sandbox(conexao)
    formas = {r[0] for r in conexao.execute("SELECT DISTINCT forma FROM comprovantes").fetchall()}
    assert formas == {"PIX", "TED", "BOLETO"}
    barras = {r[0] for r in conexao.execute("SELECT codigo_barras FROM comprovantes").fetchall()}
    assert {CODIGO_BARRAS_44, CODIGO_BARRAS_47} <= barras
    assert len(CODIGO_BARRAS_44) == 44
    assert len(CODIGO_BARRAS_47) == 47
    vias = conexao.execute(
        "SELECT count(*) FROM comprovantes WHERE protocolo = 'PAG-2025-900001'"
    ).fetchone()
    visao = conexao.execute(
        "SELECT count(*) FROM pagamentos WHERE protocolo = 'PAG-2025-900001'"
    ).fetchone()
    assert vias is not None and visao is not None
    assert vias[0] == 3
    assert visao[0] == 1


def test_seed_e_sintetico(conexao: duckdb.DuckDBPyConnection) -> None:
    popular_sandbox(conexao)
    emails = [r[0] for r in conexao.execute("SELECT email FROM solicitantes").fetchall()]
    assert emails
    assert all(e.endswith(".example") for e in emails)
    documentos = [r[0] for r in conexao.execute("SELECT documento FROM fornecedores").fetchall()]
    assert all(d.startswith("99") and len(d) == 14 for d in documentos)
    restritos = dict(conexao.execute("SELECT codigo, restrito FROM centros_custo").fetchall())
    assert restritos["CC-RH-02"] == "sim (RH e Finanças)"
    assert restritos["CC-JUR-01"] == "sim (Jurídico)"
