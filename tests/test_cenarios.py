"""Cenários da demo (Fase 11) em DuckDB `:memory:`, sem LLM e sem tocar `agente.duckdb`."""

import hashlib
from collections.abc import Iterator
from datetime import date
from pathlib import Path

import duckdb
import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from agente_comprovantes.api.app import criar_app
from agente_comprovantes.cli import app as cli_app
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


# --- Subfase 13B: porte e seed ------------------------------------------------------------

BASE_12 = {
    "PAG-2025-900001", "PAG-2025-900002", "PAG-2025-900010", "PAG-2025-900011",
    "PAG-2025-900020", "PAG-2025-900021", "PAG-2025-900030", "PAG-2025-900040",
    "PAG-2025-900050", "PAG-2025-900060",
}  # fmt: skip


def _contar(con: duckdb.DuckDBPyConnection, consulta: str) -> int:
    linha = con.execute(consulta).fetchone()
    assert linha is not None
    return int(linha[0])


def _impressao(con: duckdb.DuckDBPyConnection) -> str:
    linhas = con.execute("SELECT * FROM comprovantes ORDER BY protocolo, via, arquivo").fetchall()
    return hashlib.sha256(repr(linhas).encode()).hexdigest()


def test_configuracao_padrao_e_variaveis_de_ambiente(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SANDBOX_TAMANHO", raising=False)
    monkeypatch.delenv("SANDBOX_SEED", raising=False)
    padrao = Configuracao(_env_file=None)  # type: ignore[call-arg]
    assert (padrao.sandbox_tamanho, padrao.sandbox_seed) == ("pequena", 42)
    monkeypatch.setenv("SANDBOX_TAMANHO", "media")
    monkeypatch.setenv("SANDBOX_SEED", "7")
    config = Configuracao(_env_file=None)  # type: ignore[call-arg]
    assert (config.sandbox_tamanho, config.sandbox_seed) == ("media", 7)
    monkeypatch.setenv("SANDBOX_TAMANHO", "gigante")
    with pytest.raises(ValueError):
        Configuracao(_env_file=None)  # type: ignore[call-arg]


@pytest.mark.parametrize(("tamanho", "total"), [("pequena", 50), ("media", 5000)])
def test_total_de_comprovantes_por_tamanho(
    conexao: duckdb.DuckDBPyConnection, tamanho: str, total: int
) -> None:
    popular_sandbox(conexao, tamanho=tamanho, seed=42)
    assert _contar(conexao, "SELECT count(*) FROM comprovantes") == total
    assert popular_sandbox.__kwdefaults__ == {"tamanho": "pequena", "seed": 42}


def test_extras_nao_colidem_com_os_cenarios(conexao: duckdb.DuckDBPyConnection) -> None:
    popular_sandbox(conexao, tamanho="media", seed=42)
    base = {
        r[0]
        for r in conexao.execute(
            "SELECT DISTINCT protocolo FROM comprovantes WHERE origem = 'sandbox' "
            "AND arquivo NOT LIKE 'sbx_syn_%'"
        ).fetchall()
    }
    assert base == BASE_12 | {"PAG-2025-900001"}
    assert (
        _contar(conexao, "SELECT count(*) FROM comprovantes WHERE arquivo NOT LIKE 'sbx_syn_%'")
        == 12
    )
    extras = conexao.execute(
        "SELECT protocolo, favorecido, data FROM comprovantes WHERE arquivo LIKE 'sbx_syn_%'"
    ).fetchall()
    assert len(extras) == 5000 - 12
    assert not {e[0] for e in extras} & BASE_12 and len({e[0] for e in extras}) == len(extras)
    assert all(e[1].startswith("FORNECEDOR SANDBOX ") for e in extras)
    assert all(date(2021, 1, 1) <= e[2] <= date(2022, 12, 31) for e in extras)
    fornecedores = {
        r[0] for r in conexao.execute("SELECT razao_social FROM fornecedores").fetchall()
    }
    assert len(fornecedores) == 8 + 50 and "Gráfica Aurora" in fornecedores
    assert _contar(conexao, "SELECT count(DISTINCT documento) FROM fornecedores") == 58
    assert _contar(conexao, "SELECT count(*) FROM pagamentos") == 5000 - 12 + 10


def test_mesma_seed_gera_os_mesmos_dados_e_outra_seed_gera_outros() -> None:
    with (
        duckdb.connect(":memory:") as a,
        duckdb.connect(":memory:") as b,
        duckdb.connect(":memory:") as c,
    ):
        popular_sandbox(a, tamanho="media", seed=42)
        popular_sandbox(b, tamanho="media", seed=42)
        popular_sandbox(c, tamanho="media", seed=43)
        assert _impressao(a) == _impressao(b)
        assert _impressao(a) != _impressao(c)


@pytest.mark.parametrize("tamanho", ["pequena", "media"])
def test_sete_cenarios_passam_em_qualquer_tamanho(
    conexao: duckdb.DuckDBPyConnection, tamanho: str
) -> None:
    resultados = executar_cenarios(PASTA, conexao=conexao, tamanho=tamanho, seed=42)
    assert len(resultados) == 7
    assert all(r.passou for r in resultados), [r.falhas for r in resultados if not r.passou]


def test_tamanho_invalido_e_base_oficial_continuam_recusados(
    conexao: duckdb.DuckDBPyConnection, tmp_path: Path
) -> None:
    with pytest.raises(ValueError, match="inválido"):
        popular_sandbox(conexao, tamanho="gigante")
    with pytest.raises(ValueError, match="base oficial"):
        recriar_sandbox(tmp_path / "agente.duckdb", tamanho="media", seed=1)
    conexao.execute("CREATE TABLE gabarito_treino (x INT)")
    with pytest.raises(ValueError, match="base oficial"):
        popular_sandbox(conexao, tamanho="media")
    assert not (tmp_path / "agente.duckdb").exists()


def test_cli_sandbox_aceita_tamanho_e_seed_e_rejeita_invalido(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("CAMINHO_DUCKDB_SANDBOX", str(tmp_path / "sandbox.duckdb"))
    ok = CliRunner().invoke(cli_app, ["sandbox", "--tamanho", "pequena", "--seed", "42"])
    assert ok.exit_code == 0, ok.output
    assert "50 comprovantes" in ok.output and "7/7" in ok.output
    ruim = CliRunner().invoke(cli_app, ["sandbox", "--tamanho", "enorme"])
    assert ruim.exit_code != 0
    assert not (tmp_path / "agente.duckdb").exists()
