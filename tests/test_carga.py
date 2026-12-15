import json
import shutil
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import duckdb
import openpyxl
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


SOLICITANTES = [
    ("nome", "email", "area", "id_slack"),
    ("Pessoa Um", "um@empresa-ficticia.example", "Area A", "U001"),
    ("Pessoa Dois", "dois@empresa-ficticia.example", "Area B", "U002"),
]
CABECALHO_GABARITO = "id_pedido,acao,protocolo,arquivo,motivo"


def _montar_pedidos(raiz: Path) -> None:
    pasta = raiz / "pedidos"
    (pasta / "emails").mkdir(parents=True)
    (pasta / "pedidos.csv").write_text(
        "id_pedido,data_hora,solicitante,email,area,texto\n"
        "PED-1,2026-11-24 10:00,Pessoa Um,um@empresa-ficticia.example,Area A,texto csv\n"
        "PED-2,2026-11-24 11:00,Pessoa Dois,fora@empresa-ficticia.example,Area B,texto csv 2\n",
        encoding="utf-8",
    )
    mensagens = [
        {"pedido_id": "PED-3", "ts": "1794859380.1", "user": "U002", "text": "texto slack"},
        {"pedido_id": "PED-4", "ts": "1794859381.1", "user": "U999", "text": "texto slack 2"},
    ]
    (pasta / "slack_export.json").write_text(json.dumps({"messages": mensagens}), encoding="utf-8")
    (pasta / "emails" / "PED-5.eml").write_text(
        "From: Pessoa Um <um@empresa-ficticia.example>\nTo: f@empresa-ficticia.example\n"
        "Date: Mon, 09 Nov 2026 15:56:00 -0300\nContent-Type: text/plain; charset=UTF-8\n\n"
        "texto email\n> citado\n",
        encoding="utf-8",
    )
    (raiz / "treino").mkdir()
    (raiz / "treino" / "respostas_treino.csv").write_text(
        f"{CABECALHO_GABARITO}\nPED-1,enviar,PAG-2026-000001,a.xml,\nPED-9,escalar,,,sem pedido\n",
        encoding="utf-8",
    )


def _montar_base(raiz: Path, fixtures: list[str]) -> Path:
    pasta = raiz / "comprovantes"
    pasta.mkdir(parents=True)
    for nome in fixtures:
        shutil.copy(FIXTURES / nome, pasta / nome)
    livro = openpyxl.load_workbook(FIXTURES / "d1.xlsx")
    aba = livro.create_sheet("solicitantes")
    for linha in SOLICITANTES:
        aba.append(linha)
    livro.save(raiz / "centros_de_custo.xlsx")
    _montar_pedidos(raiz)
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
        "SELECT * FROM pedidos ORDER BY ALL",
        "SELECT * FROM solicitantes ORDER BY ALL",
        "SELECT * FROM centros_custo ORDER BY ALL",
        "SELECT * FROM fornecedores ORDER BY ALL",
        "SELECT * FROM gabarito_treino ORDER BY ALL",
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
    assert "texto csv" not in resultado.output and "empresa-ficticia" not in resultado.output
    assert '"pedidos_por_canal"' in resultado.output
    with duckdb.connect(str(saida), read_only=True) as gravado:
        assert _linhas(gravado, "SELECT count(*) FROM pagamentos") != [(0,)]


def test_cadastros_e_pedidos_por_canal(tmp_path: Path, conexao: duckdb.DuckDBPyConnection) -> None:
    resumo = carregar(_montar_base(tmp_path, ["a1.txt"]), conexao)

    assert resumo.cadastros == {
        "centros_custo": 2,
        "fornecedores": 4,
        "solicitantes": 2,
        "gabarito_treino": 2,
    }
    assert resumo.pedidos == 5
    assert {c: r.pedidos for c, r in resumo.pedidos_por_canal.items()} == {
        "csv": 2,
        "slack": 2,
        "email": 1,
    }
    assert [(c, r.identificados, r.desconhecidos) for c, r in resumo.pedidos_por_canal.items()] == [
        ("csv", 1, 1),
        ("slack", 1, 1),
        ("email", 1, 0),
    ]
    assert resumo.pedidos_por_canal["csv"].pct_identificados == 50.0
    assert _linhas(conexao, "SELECT restrito FROM centros_custo ORDER BY codigo") == [
        ("não",),
        ("não",),
    ]
    assert _linhas(conexao, "SELECT texto FROM pedidos WHERE id_pedido = 'PED-5'") == [
        ("texto email",)
    ]


def test_id_pedido_unico_e_vinculo_com_o_gabarito(
    tmp_path: Path, conexao: duckdb.DuckDBPyConnection
) -> None:
    resumo = carregar(_montar_base(tmp_path, ["a1.txt"]), conexao)

    assert resumo.pedidos_id_duplicados == 0
    assert (resumo.gabarito_com_pedido, resumo.gabarito_sem_pedido) == (1, 1)
    colunas = [c[0] for c in conexao.execute("DESCRIBE gabarito_treino").fetchall()]
    assert colunas == CABECALHO_GABARITO.split(",")


def test_pedido_duplicado_e_contado(tmp_path: Path, conexao: duckdb.DuckDBPyConnection) -> None:
    base = _montar_base(tmp_path, ["a1.txt"])
    csv = base / "pedidos" / "pedidos.csv"
    csv.write_text(
        csv.read_text(encoding="utf-8") + "PED-1,2026-11-25 10:00,x,,A,repetido\n", encoding="utf-8"
    )

    assert carregar(base, conexao).pedidos_id_duplicados == 1


def test_integridade_das_areas_dos_solicitantes(
    tmp_path: Path, conexao: duckdb.DuckDBPyConnection
) -> None:
    base = _montar_base(tmp_path / "ok", ["a1.txt"])
    assert carregar(base, conexao).areas_solicitantes_sem_centro_custo == 0

    livro = openpyxl.load_workbook(base / "centros_de_custo.xlsx")
    livro["solicitantes"].append(("Pessoa Tres", "tres@empresa-ficticia.example", "Area Z", "U3"))
    livro.save(base / "centros_de_custo.xlsx")
    assert carregar(base, conexao).areas_solicitantes_sem_centro_custo == 1
