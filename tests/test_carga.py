import shutil
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import duckdb
import pytest
from typer.testing import CliRunner

from agente_comprovantes.cli import app
from agente_comprovantes.tratamento.carga import carregar

FIXTURES = Path(__file__).parent / "fixtures"


def _registro(protocolo: str, via: int, valor: str, emitido: str | None = None) -> str:
    emissao = f' emitido="{emitido}"' if emitido else ""
    return (
        f'<Registro protocolo="{protocolo}" data="14/01/26" vlr="{valor}" forma="pix" '
        f'via="{via}"{emissao}><Fav>Alfa Servicos Ltda</Fav></Registro>'
    )


def _gravar_xml(pasta: Path, nome: str, registros: list[str]) -> None:
    corpo = "\n".join(registros)
    (pasta / nome).write_text(f"<exportacao>\n{corpo}\n</exportacao>\n", encoding="utf-8")


def _montar_base(raiz: Path, fixtures: list[str]) -> Path:
    pasta = raiz / "comprovantes"
    pasta.mkdir(parents=True)
    for nome in fixtures:
        shutil.copy(FIXTURES / nome, pasta / nome)
    shutil.copy(FIXTURES / "d1.xlsx", raiz / "centros_de_custo.xlsx")
    return raiz


@pytest.fixture
def conexao() -> Iterator[duckdb.DuckDBPyConnection]:
    with duckdb.connect(":memory:") as aberta:
        yield aberta


def _linhas(conexao: duckdb.DuckDBPyConnection, consulta: str) -> list[tuple[Any, ...]]:
    return conexao.execute(consulta).fetchall()


def test_contagem_fecha_com_o_total_das_fixtures(
    tmp_path: Path, conexao: duckdb.DuckDBPyConnection
) -> None:
    base = _montar_base(tmp_path, ["a1.txt", "a2.txt", "a3.txt", "c1.xlsx"])

    resumo = carregar(base, conexao)

    # linhas contadas à mão em cada fixture (no Excel, inclui títulos e cabeçalhos)
    assert resumo.origens["txt"]["lidos"] == 7 + 4 + 5
    assert resumo.origens["excel"]["lidos"] == 7 + 3 + 2
    for origem in resumo.origens.values():
        assert origem["validos"] + origem["quarentena"] + origem["ignoradas"] == origem["lidos"]
    assert _linhas(conexao, "SELECT count(*) FROM comprovantes") == [
        (sum(o["validos"] for o in resumo.origens.values()),)
    ]
    assert _linhas(conexao, "SELECT count(*) FROM comprovantes_quarentena") == [
        (sum(o["quarentena"] for o in resumo.origens.values()),)
    ]


def test_rodar_duas_vezes_da_o_mesmo_resultado(
    tmp_path: Path, conexao: duckdb.DuckDBPyConnection
) -> None:
    base = _montar_base(tmp_path, ["a1.txt", "a3.txt", "b1.xml", "c1.xlsx"])
    consultas = [
        "SELECT * FROM comprovantes ORDER BY ALL",
        "SELECT * FROM comprovantes_quarentena ORDER BY ALL",
        "SELECT * FROM pagamentos ORDER BY ALL",
    ]

    primeiro = carregar(base, conexao)
    antes = [_linhas(conexao, c) for c in consultas]
    segundo = carregar(base, conexao)

    assert segundo == primeiro
    assert [_linhas(conexao, c) for c in consultas] == antes


def test_centro_de_custo_e_documento_vem_do_fornecedor(
    tmp_path: Path, conexao: duckdb.DuckDBPyConnection
) -> None:
    base = _montar_base(tmp_path, [])
    _gravar_xml(
        base / "comprovantes",
        "x.xml",
        [
            _registro("PAG-2026-000401", 1, "1,00"),
            '<Registro protocolo="PAG-2026-000402" data="14/01/26" vlr="1,00" forma="pix">'
            "<Fav>Homonimo Ltda</Fav></Registro>",
            '<Registro protocolo="PAG-2026-000403" data="14/01/26" vlr="1,00" forma="pix">'
            '<Fav cnpj="99.000.002/0001-00">Nome Diferente</Fav></Registro>',
        ],
    )

    resumo = carregar(base, conexao)

    assert _linhas(
        conexao,
        "SELECT protocolo, centro_custo, cc_origem, documento, tipo_documento "
        "FROM comprovantes ORDER BY protocolo",
    ) == [
        ("PAG-2026-000401", "CC-TST-01", "fornecedor_padrao", "99000001000100", "CNPJ"),
        ("PAG-2026-000403", "CC-TST-02", "fornecedor_padrao", "99000002000100", "CNPJ"),
    ]
    assert resumo.cc_fornecedor_padrao == 2
    assert resumo.motivos == {"xml": {"centro_custo_ausente": 1}}  # nome ambíguo não infere


def test_pagamentos_prioriza_segunda_via_mais_recente(
    tmp_path: Path, conexao: duckdb.DuckDBPyConnection
) -> None:
    base = _montar_base(tmp_path, [])
    pasta = base / "comprovantes"
    _gravar_xml(
        pasta,
        "m.xml",
        [
            _registro("PAG-2026-000501", 1, "1,00"),
            _registro("PAG-2026-000501", 2, "2,00", "20/01/2026"),
            _registro("PAG-2026-000501", 2, "3,00"),  # sem emissão perde de quem tem
            _registro("PAG-2026-000502", 2, "4,00"),
            _registro("PAG-2026-000503", 1, "6,00"),
        ],
    )
    _gravar_xml(
        pasta,
        "n.xml",
        [
            _registro("PAG-2026-000501", 2, "5,00", "25/01/2026"),
            _registro("PAG-2026-000502", 2, "7,00"),  # empate sem emissão: vale o arquivo
            _registro("PAG-2026-000503", 2, "8,00"),
        ],
    )

    resumo = carregar(base, conexao)

    assert _linhas(
        conexao, "SELECT protocolo, valor::VARCHAR, arquivo FROM pagamentos ORDER BY protocolo"
    ) == [
        ("PAG-2026-000501", "5.00", "n.xml"),
        ("PAG-2026-000502", "4.00", "m.xml"),
        ("PAG-2026-000503", "8.00", "n.xml"),
    ]
    assert resumo.pagamentos == 3
    assert resumo.protocolos_com_varias_segundas_vias == 2
    assert resumo.protocolos_divergentes["valor"] == 3


def test_comando_carregar_grava_o_banco_e_nao_imprime_dados(tmp_path: Path) -> None:
    base = _montar_base(tmp_path / "base", ["a1.txt"])
    saida = tmp_path / "saida" / "teste.duckdb"

    resultado = CliRunner().invoke(app, ["carregar", "--base", str(base), "--saida", str(saida)])

    assert resultado.exit_code == 0, resultado.output
    assert '"pagamentos"' in resultado.output
    assert "Alfa" not in resultado.output and "56789" not in resultado.output
    with duckdb.connect(str(saida), read_only=True) as gravado:
        assert _linhas(gravado, "SELECT count(*) FROM pagamentos") != [(0,)]
