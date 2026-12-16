"""Previsão e `predicoes.csv` em base sintética (DuckDB em memória, sem rede nem API)."""

import csv
import json
from collections.abc import Iterator
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, cast

import duckdb
import pytest

from agente_comprovantes.adaptadores.llm.cache import CacheExtracaoDuckDB, ProvedorComCache
from agente_comprovantes.adaptadores.llm.provedor_falso import ProvedorFalso
from agente_comprovantes.adaptadores.llm.validacao import SaidaBrutaLLM
from agente_comprovantes.avaliacao.prever import (
    _escrever_csv,
    executar_previsao,
    ids_a_prever,
    ler_cabecalho_treino,
    validar_csv_predicoes,
)
from agente_comprovantes.config import Configuracao
from agente_comprovantes.container import LLMMontado
from agente_comprovantes.tratamento.carga import _VISAO_PAGAMENTOS

CABECALHO = ["id_pedido", "acao", "protocolo", "arquivo", "motivo"]
ENVIO = datetime(2025, 3, 11, 10, 0)
TEXTO_DETERMINISTICO = "Preciso do comprovante da Acme Ltda de 100,00 do dia 10/03/2025"
TEXTO_SEM_CHAVE = "paguei a Acme faz 1 dia, preciso do comprovante"
TEXTO_VAGO = "oi, preciso daquele comprovante de novo"
SOLICITANTE = "ana.souza@olx.example"

_COMPROVANTES = """
CREATE TABLE comprovantes (
    protocolo VARCHAR, data DATE, valor DECIMAL(14,2), favorecido VARCHAR,
    favorecido_normalizado VARCHAR, documento VARCHAR, tipo_documento VARCHAR,
    centro_custo VARCHAR, cc_origem VARCHAR, forma VARCHAR, conta_destino VARCHAR,
    codigo_barras VARCHAR, via INTEGER, emitido TIMESTAMP, arquivo VARCHAR,
    linha_origem INTEGER, aba VARCHAR
)
"""

PEDIDOS = [  # id, texto
    ("P01", TEXTO_DETERMINISTICO),
    ("P02", TEXTO_SEM_CHAVE),
    ("P03", TEXTO_VAGO),
    ("G01", TEXTO_DETERMINISTICO),  # gabarito: nunca pode sair no CSV
    ("G02", TEXTO_VAGO),
    ("P04", "Preciso do comprovante da Acme Ltda de 777,00 do dia 05/01/2020"),
]


@pytest.fixture
def conexao() -> Iterator[duckdb.DuckDBPyConnection]:
    con = duckdb.connect(":memory:")
    con.execute(_COMPROVANTES)
    con.execute(
        "INSERT INTO comprovantes VALUES (?, ?, ?, ?, ?, NULL, NULL, ?, 'arquivo', 'PIX', "
        "?, NULL, 1, NULL, ?, 1, NULL)",
        [
            "PAG-2025-000001", date(2025, 3, 10), Decimal("100.00"), "Acme Ltda", "ACME LTDA",
            "CC-TI-01", "123456789012", "acme.xml",
        ],
    )  # fmt: skip
    con.execute(_VISAO_PAGAMENTOS)
    con.execute(
        "CREATE TABLE solicitantes (nome VARCHAR, email VARCHAR, area VARCHAR, id_slack VARCHAR)"
    )
    con.execute("INSERT INTO solicitantes VALUES ('Ana Souza', ?, 'TI', 'U001')", [SOLICITANTE])
    con.execute(
        "CREATE TABLE centros_custo "
        "(codigo VARCHAR, descricao VARCHAR, area_dona VARCHAR, restrito VARCHAR)"
    )
    con.execute("INSERT INTO centros_custo VALUES ('CC-TI-01', 'Infra', 'TI', '')")
    con.execute(
        "CREATE TABLE fornecedores "
        "(razao_social VARCHAR, documento VARCHAR, centro_custo_padrao VARCHAR)"
    )
    con.execute("INSERT INTO fornecedores VALUES ('Acme Ltda', NULL, 'CC-TI-01')")
    con.execute(
        "CREATE TABLE pedidos (id_pedido VARCHAR, canal VARCHAR, solicitante_id VARCHAR, "
        "texto VARCHAR, data_envio TIMESTAMP)"
    )
    con.executemany(
        "INSERT INTO pedidos VALUES (?, 'csv', ?, ?, ?)",
        [(i, SOLICITANTE, t, ENVIO) for i, t in PEDIDOS],
    )
    con.execute("CREATE TABLE gabarito_treino (id_pedido VARCHAR)")
    con.execute("INSERT INTO gabarito_treino VALUES ('G01'), ('G02')")
    yield con
    con.close()


@pytest.fixture
def treino(tmp_path: Path) -> Path:
    caminho = tmp_path / "respostas_treino.csv"
    caminho.write_text(
        ",".join(CABECALHO) + "\nG01,enviar,PAG-2025-000009,x.xml,Dados do treino não lidos\n",
        encoding="utf-8",
    )
    return caminho


def _llm_falso(
    cache: duckdb.DuckDBPyConnection, falso: ProvedorFalso, max_chamadas: int | None = None
) -> LLMMontado:
    class Standin:
        provedor = ProvedorComCache(
            falso, CacheExtracaoDuckDB(cache), versao_prompt="t", max_chamadas=max_chamadas
        )

        def contadores(self) -> dict[str, int]:
            return {
                "chamadas_provedor": self.provedor.chamadas_provedor,
                "cache_hits": self.provedor.cache_hits,
                "falhas": 2,
                "bloqueios_orcamento": self.provedor.bloqueios_orcamento,
                "tokens_entrada": 0,
                "tokens_saida": 0,
            }

    return cast(LLMMontado, Standin())


def _prever(
    conexao: duckdb.DuckDBPyConnection, tmp_path: Path, treino: Path, **extra: Any
) -> dict[str, Any]:
    return executar_previsao(
        conexao,
        caminho_saida=tmp_path / "saida" / "predicoes.csv",
        caminho_metricas=tmp_path / "saida" / "metricas_previsao.json",
        caminho_treino=treino,
        **extra,
    )


def _ler(caminho: Path) -> tuple[list[str], list[list[str]]]:
    with caminho.open(encoding="utf-8", newline="") as arquivo:
        linhas = list(csv.reader(arquivo))
    return linhas[0], linhas[1:]


# --- seleção e cabeçalho ------------------------------------------------------------------


def test_exclui_ids_do_gabarito_e_ordena(conexao: duckdb.DuckDBPyConnection) -> None:
    assert ids_a_prever(conexao) == ["P01", "P02", "P03", "P04"]


def test_cabecalho_vem_so_da_primeira_linha(treino: Path) -> None:
    assert ler_cabecalho_treino(treino) == CABECALHO


def test_csv_tem_cabecalho_exato_e_so_ids_sem_gabarito(
    conexao: duckdb.DuckDBPyConnection, tmp_path: Path, treino: Path
) -> None:
    resumo = _prever(conexao, tmp_path, treino, com_llm=False)
    cabecalho, linhas = _ler(tmp_path / "saida" / "predicoes.csv")
    assert cabecalho == CABECALHO
    assert [linha[0] for linha in linhas] == ["P01", "P02", "P03", "P04"]
    assert all(len(linha) == 5 for linha in linhas)
    assert resumo["total"] == 4
    assert resumo["validacao_csv"]["ok"] is True
    assert not (tmp_path / "saida" / "predicoes.csv.tmp").exists()


def test_protocolo_e_arquivo_vazios_fora_de_enviar(
    conexao: duckdb.DuckDBPyConnection, tmp_path: Path, treino: Path
) -> None:
    _prever(conexao, tmp_path, treino, com_llm=False)
    _, linhas = _ler(tmp_path / "saida" / "predicoes.csv")
    por_id = {linha[0]: linha for linha in linhas}
    assert por_id["P01"][1:4] == ["enviar", "PAG-2025-000001", "acme.xml"]
    for linha in linhas:
        if linha[1] != "enviar":
            assert linha[2] == "" and linha[3] == ""
    assert {linha[1] for linha in linhas} <= {"enviar", "pedir_informacao", "escalar"}


def test_escritor_csv_preserva_virgula_aspas_e_quebra_de_linha(tmp_path: Path) -> None:
    motivo = 'a, "b"\nc'
    caminho = tmp_path / "p.csv"
    _escrever_csv(caminho, CABECALHO, [["P01", "escalar", "", "", motivo]])
    _, linhas = _ler(caminho)
    assert linhas == [["P01", "escalar", "", "", motivo]]


# --- LLM falso ----------------------------------------------------------------------------


def test_llm_falso_conta_chamadas_e_resolve_pelo_cache(
    conexao: duckdb.DuckDBPyConnection, tmp_path: Path, treino: Path
) -> None:
    cache = duckdb.connect(":memory:")
    falso = ProvedorFalso({"paguei a Acme": SaidaBrutaLLM(fornecedor="Acme Ltda")})
    resumo = _prever(conexao, tmp_path, treino, llm=_llm_falso(cache, falso))
    assert resumo["com_llm"] is True
    assert resumo["chamadas_provedor"] == falso.chamadas >= 1
    assert resumo["pct_sem_llm"] < 1.0
    assert resumo["validacao_csv"]["ok"] is True


def test_teto_de_chamadas_bloqueia_sem_derrubar_o_lote(
    conexao: duckdb.DuckDBPyConnection, tmp_path: Path, treino: Path
) -> None:
    cache = duckdb.connect(":memory:")
    falso = ProvedorFalso()
    resumo = _prever(conexao, tmp_path, treino, llm=_llm_falso(cache, falso, max_chamadas=0))
    assert falso.chamadas == 0
    assert resumo["chamadas_provedor"] == 0
    assert resumo["bloqueios_orcamento"] >= 1
    assert resumo["total"] == 4


def test_sem_llm_zera_contadores(
    conexao: duckdb.DuckDBPyConnection, tmp_path: Path, treino: Path
) -> None:
    resumo = _prever(conexao, tmp_path, treino, com_llm=False)
    assert resumo["com_llm"] is False
    assert resumo["pct_sem_llm"] == 1.0
    for campo in ("chamadas_provedor", "cache_hits", "bloqueios_orcamento", "tokens_entrada"):
        assert resumo[campo] == 0


def test_com_llm_sem_conexao_de_cache_falha_claro(
    conexao: duckdb.DuckDBPyConnection, tmp_path: Path, treino: Path
) -> None:
    with pytest.raises(ValueError, match="conexao_cache"):
        _prever(conexao, tmp_path, treino, com_llm=True)


def test_resumo_so_tem_agregados(
    conexao: duckdb.DuckDBPyConnection, tmp_path: Path, treino: Path
) -> None:
    _prever(conexao, tmp_path, treino, com_llm=False)
    bruto = (tmp_path / "saida" / "metricas_previsao.json").read_text("utf-8")
    dados = json.loads(bruto)
    for campo in (
        "total",
        "distribuicao_acao",
        "distribuicao_canal",
        "pct_sem_llm",
        "tempo_total_s",
    ):
        assert campo in dados
    assert dados["violacoes_integridade"]["total"] == 0
    for texto in (TEXTO_VAGO, TEXTO_SEM_CHAVE, "123456789012", SOLICITANTE):
        assert texto not in bruto


# --- validar_csv_predicoes ----------------------------------------------------------------

LIMPAS = [
    ["P01", "enviar", "PAG-1", "a.xml", "ok"],
    ["P02", "pedir_informacao", "", "", "falta data"],
    ["P03", "escalar", "", "", "sem comprovante"],
]


def _csv(caminho: Path, linhas: list[list[str]], cabecalho: list[str] | None = None) -> Path:
    with caminho.open("w", encoding="utf-8", newline="") as arquivo:
        escritor = csv.writer(arquivo)
        escritor.writerow(cabecalho or CABECALHO)
        escritor.writerows(linhas)
    return caminho


def test_validacao_de_csv_limpo(tmp_path: Path) -> None:
    resultado = validar_csv_predicoes(_csv(tmp_path / "a.csv", LIMPAS), {"G01"}, CABECALHO, 3)
    assert resultado["ok"] is True
    assert resultado["total_linhas"] == 3
    assert resultado["distribuicao_acao"] == {"enviar": 1, "escalar": 1, "pedir_informacao": 1}


@pytest.mark.parametrize(
    ("linhas", "cabecalho", "total", "problema"),
    [
        (LIMPAS + [LIMPAS[0]], None, None, "ids_duplicados"),
        (LIMPAS + [["G01", "escalar", "", "", "m"]], None, None, "ids_do_gabarito"),
        (LIMPAS + [["P09", "arquivar", "", "", "m"]], None, None, "acao_invalida"),
        (LIMPAS + [["P09", "escalar", "PAG-9", "", "m"]], None, None,
         "protocolo_ou_arquivo_fora_de_enviar"),
        (LIMPAS + [["P09", "enviar", "", "a.xml", "m"]], None, None,
         "enviar_sem_protocolo_ou_arquivo"),
        (LIMPAS, ["id_pedido", "Acao", "protocolo", "arquivo", "motivo"], None,
         "cabecalho_diferente"),
        (LIMPAS, None, 7800, "total_diferente_do_esperado"),
        (LIMPAS + [["P09", "escalar", "m"]], None, None, "linhas_com_colunas_erradas"),
    ],
)  # fmt: skip
def test_validacao_aponta_cada_problema(
    tmp_path: Path,
    linhas: list[list[str]],
    cabecalho: list[str] | None,
    total: int | None,
    problema: str,
) -> None:
    caminho = _csv(tmp_path / "ruim.csv", linhas, cabecalho)
    resultado = validar_csv_predicoes(caminho, {"G01"}, CABECALHO, total)
    assert resultado["ok"] is False
    assert resultado["problemas"][problema] >= 1


def test_resumo_expoe_falhas_e_modelo_sem_url_nem_chave(
    conexao: duckdb.DuckDBPyConnection, tmp_path: Path, treino: Path
) -> None:
    config = Configuracao(
        llm_modelo="modelo-teste", llm_base_url="https://host.exemplo/v1", llm_api_key="segredo-xyz"
    )
    cache = duckdb.connect(":memory:")
    resumo = _prever(
        conexao, tmp_path, treino, llm=_llm_falso(cache, ProvedorFalso()), configuracao=config
    )
    assert resumo["modelo"] == "modelo-teste"
    assert resumo["falhas"] == 2  # o stand-in reporta 2 falhas; o resumo repassa
    bruto = (tmp_path / "saida" / "metricas_previsao.json").read_text("utf-8")
    assert "segredo-xyz" not in bruto and "host.exemplo" not in bruto


def test_sem_llm_falhas_zero_e_modelo_nulo(
    conexao: duckdb.DuckDBPyConnection, tmp_path: Path, treino: Path
) -> None:
    resumo = _prever(conexao, tmp_path, treino, com_llm=False)
    assert resumo["falhas"] == 0
    assert resumo["modelo"] is None
