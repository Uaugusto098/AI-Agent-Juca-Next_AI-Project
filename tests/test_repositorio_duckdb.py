"""Repositório DuckDB (em memória) e auditoria: leitura só pela visão `pagamentos`."""

import io
import json
import re
from collections.abc import Iterator
from datetime import date, datetime
from decimal import Decimal

import duckdb
import pytest
import structlog

from agente_comprovantes.adaptadores.repositorio import RepositorioDuckDB
from agente_comprovantes.auditoria import RegistradorAuditoria, configurar_logging
from agente_comprovantes.dominio.modelos import Decisao
from agente_comprovantes.dominio.portas import RepositorioComprovantes
from agente_comprovantes.tratamento.carga import _VISAO_PAGAMENTOS

_COMPROVANTES = """
CREATE TABLE comprovantes (
    protocolo VARCHAR, data DATE, valor DECIMAL(14,2), favorecido VARCHAR,
    favorecido_normalizado VARCHAR, documento VARCHAR, tipo_documento VARCHAR,
    centro_custo VARCHAR, cc_origem VARCHAR, forma VARCHAR, conta_destino VARCHAR,
    codigo_barras VARCHAR, via INTEGER, emitido TIMESTAMP, arquivo VARCHAR,
    linha_origem INTEGER, aba VARCHAR
)
"""


def _linha(
    protocolo: str,
    data: date,
    valor: str,
    favorecido: str,
    *,
    via: int = 1,
    emitido: datetime | None = None,
    arquivo: str = "a.xml",
    centro: str = "CC-TI-01",
    conta: str | None = "123456789012",
) -> list[object]:
    normalizado = favorecido.upper()
    return [
        protocolo, data, Decimal(valor), favorecido, normalizado, None, None, centro,
        "arquivo", "PIX", conta, None, via, emitido, arquivo, 1, None,
    ]  # fmt: skip


@pytest.fixture
def conexao() -> Iterator[duckdb.DuckDBPyConnection]:
    con = duckdb.connect(":memory:")
    con.execute(_COMPROVANTES)
    linhas = [
        _linha("PAG-2025-000001", date(2025, 3, 10), "100.00", "Acme Ltda"),
        # mesmo protocolo em 1ª e 2ª via: a visão fica com a 2ª
        _linha("PAG-2025-000002", date(2025, 3, 12), "250.00", "Beta SA", arquivo="v1.xml"),
        _linha(
            "PAG-2025-000002",
            date(2025, 3, 12),
            "250.00",
            "Beta SA",
            via=2,
            emitido=datetime(2025, 3, 13, 9),
            arquivo="v2.xml",
            conta="999988887777",
        ),  # fmt: skip
        _linha("PAG-2025-000003", date(2025, 4, 1), "250.40", "Beta SA"),
        _linha("PAG-2025-000004", date(2025, 4, 20), "5000.00", "Gama Servicos"),
    ]
    con.executemany("INSERT INTO comprovantes VALUES (" + ", ".join(["?"] * 17) + ")", linhas)
    con.execute(_VISAO_PAGAMENTOS)
    con.execute(
        "CREATE TABLE solicitantes (nome VARCHAR, email VARCHAR, area VARCHAR, id_slack VARCHAR)"
    )
    con.executemany(
        "INSERT INTO solicitantes VALUES (?, ?, ?, ?)",
        [
            ("Ana Souza", "Ana.Souza@olx.example", "TI", "U001"),
            ("Bruno Lima", "bruno@olx.example", "RH", None),
            ("Homonimo A", "dup@olx.example", "TI", "U900"),
            ("Homonimo B", "dup@olx.example", "RH", "U901"),
        ],
    )
    con.execute(
        "CREATE TABLE centros_custo "
        "(codigo VARCHAR, descricao VARCHAR, area_dona VARCHAR, restrito VARCHAR)"
    )
    con.executemany(
        "INSERT INTO centros_custo VALUES (?, ?, ?, ?)",
        [
            ("CC-TI-01", "Infra", "TI", ""),
            ("CC-RH-02", "Folha", "RH", "sim (RH e Finanças)"),
        ],
    )
    con.execute(
        "CREATE TABLE fornecedores "
        "(razao_social VARCHAR, documento VARCHAR, centro_custo_padrao VARCHAR)"
    )
    con.executemany(
        "INSERT INTO fornecedores VALUES (?, ?, ?)",
        [("Acme Ltda", None, "CC-TI-01"), ("Delta Café ME", None, "CC-TI-01")],
    )
    yield con
    con.close()


@pytest.fixture
def repo(conexao: duckdb.DuckDBPyConnection) -> RepositorioDuckDB:
    return RepositorioDuckDB(conexao)


def test_implementa_a_porta(repo: RepositorioDuckDB) -> None:
    assert isinstance(repo, RepositorioComprovantes)


def test_obter_solicitante_por_email_sem_caixa_e_por_slack(repo: RepositorioDuckDB) -> None:
    por_email = repo.obter_solicitante("  ana.souza@OLX.example ")
    por_slack = repo.obter_solicitante("U001")
    assert por_email is not None and por_email.area == "TI"
    assert por_slack == por_email


def test_obter_solicitante_ausente_vazio_ou_ambiguo_devolve_none(repo: RepositorioDuckDB) -> None:
    assert repo.obter_solicitante("ninguem@olx.example") is None
    assert repo.obter_solicitante("   ") is None
    assert repo.obter_solicitante("dup@olx.example") is None


def test_listar_centros_preserva_coluna_restrito(repo: RepositorioDuckDB) -> None:
    centros = {c.codigo: c for c in repo.listar_centros()}
    assert set(centros) == {"CC-TI-01", "CC-RH-02"}
    assert centros["CC-RH-02"].e_restrito
    assert centros["CC-RH-02"].restrito == "sim (RH e Finanças)"
    assert not centros["CC-TI-01"].e_restrito


def test_buscar_por_protocolo_exato(repo: RepositorioDuckDB) -> None:
    achados = repo.buscar_pagamentos(protocolo="PAG-2025-000001")
    assert [p.protocolo for p in achados] == ["PAG-2025-000001"]
    assert achados[0].fornecedor == "Acme Ltda"
    assert achados[0].valor == Decimal("100.00")
    assert repo.buscar_pagamentos(protocolo="PAG-2025-00000") == []


def test_protocolo_ignora_os_demais_filtros(repo: RepositorioDuckDB) -> None:
    achados = repo.buscar_pagamentos(protocolo="PAG-2025-000001", fornecedor="Beta SA")
    assert [p.protocolo for p in achados] == ["PAG-2025-000001"]


def test_leitura_pela_visao_devolve_so_a_segunda_via(
    conexao: duckdb.DuckDBPyConnection, repo: RepositorioDuckDB
) -> None:
    bruto = conexao.execute(
        "SELECT count(*) FROM comprovantes WHERE protocolo = 'PAG-2025-000002'"
    ).fetchone()
    assert bruto == (2,)
    achados = repo.buscar_pagamentos(protocolo="PAG-2025-000002")
    assert len(achados) == 1
    assert achados[0].via == 2
    assert achados[0].arquivo == "v2.xml"
    assert achados[0].conta_destino == "999988887777"  # completa: quem mascara é a resposta


def test_buscar_por_fornecedor_normaliza_acento_e_caixa(repo: RepositorioDuckDB) -> None:
    achados = repo.buscar_pagamentos(fornecedor="beta sa")
    assert [p.protocolo for p in achados] == ["PAG-2025-000002", "PAG-2025-000003"]
    assert repo.buscar_pagamentos(fornecedor="Beta") == []  # igualdade, sem aproximação


def test_buscar_por_valor_com_e_sem_tolerancia(repo: RepositorioDuckDB) -> None:
    exato = repo.buscar_pagamentos(valor=Decimal("250.00"))
    assert [p.protocolo for p in exato] == ["PAG-2025-000002"]
    folga = repo.buscar_pagamentos(valor=Decimal("250.00"), tolerancia_valor=Decimal("0.50"))
    assert [p.protocolo for p in folga] == ["PAG-2025-000002", "PAG-2025-000003"]
    assert repo.buscar_pagamentos(valor=Decimal("250.00"), tolerancia_valor=Decimal("0.10")) == (
        exato
    )


def test_buscar_por_intervalo_de_data(repo: RepositorioDuckDB) -> None:
    marco = repo.buscar_pagamentos(data_inicio=date(2025, 3, 1), data_fim=date(2025, 3, 31))
    assert [p.protocolo for p in marco] == [
        "PAG-2025-000001",
        "PAG-2025-000002",
    ]
    desde = repo.buscar_pagamentos(data_inicio=date(2025, 4, 1))
    assert [p.protocolo for p in desde] == ["PAG-2025-000003", "PAG-2025-000004"]
    ate = repo.buscar_pagamentos(data_fim=date(2025, 3, 10))
    assert [p.protocolo for p in ate] == ["PAG-2025-000001"]


def test_filtros_combinam_com_e(repo: RepositorioDuckDB) -> None:
    achados = repo.buscar_pagamentos(
        fornecedor="Beta SA", valor=Decimal("250.00"), data_inicio=date(2025, 3, 1)
    )
    assert [p.protocolo for p in achados] == ["PAG-2025-000002"]


def test_sem_criterio_nao_devolve_a_visao_inteira(repo: RepositorioDuckDB) -> None:
    assert repo.buscar_pagamentos() == []


def test_nao_le_a_tabela_crua_comprovantes() -> None:
    from pathlib import Path

    import agente_comprovantes.adaptadores.repositorio.duckdb as modulo

    fonte = Path(modulo.__file__).read_text(encoding="utf-8")
    assert not re.search(r"\b(FROM|JOIN)\s+comprovantes\b", fonte, re.IGNORECASE)
    assert re.search(r"\bFROM pagamentos\b", fonte)


def test_listar_fornecedores_conhecidos(repo: RepositorioDuckDB) -> None:
    assert repo.listar_fornecedores_conhecidos() == [
        "ACME LTDA",
        "BETA SA",
        "DELTA CAFE ME",
        "GAMA SERVICOS",
    ]


# --- auditoria ----------------------------------------------------------------


def _decisao(**campos: str) -> Decisao:
    base = {
        "acao": "enviar",
        "protocolo": "PAG-2025-000001",
        "arquivo": "a.xml",
        "motivo": "Pagamento único identificado.",
        "regra": "envio_permitido",
    }
    return Decisao(**(base | campos))  # type: ignore[arg-type]


def test_auditoria_cria_tabela_e_grava_uma_linha_por_pedido(
    conexao: duckdb.DuckDBPyConnection,
) -> None:
    registrador = RegistradorAuditoria(conexao, logger=structlog.get_logger("t"))
    momento = datetime(2025, 5, 1, 12, 0)
    registrador.registrar(
        "P1", _decisao(), nos_percorridos=["identificar", "extrair"], momento=momento
    )
    registrador.registrar(
        "P2",
        Decisao(acao="escalar", motivo="Sem comprovante.", regra="regra_5_sem_comprovante"),
        uso_llm=True,
    )
    linhas = conexao.execute(
        "SELECT id_pedido, timestamp, acao, regra, protocolo, arquivo, uso_llm, "
        "nos_percorridos_json, motivo FROM auditoria ORDER BY id_pedido"
    ).fetchall()
    assert len(linhas) == 2
    p1, p2 = linhas
    assert p1[:7] == ("P1", momento, "enviar", "envio_permitido", "PAG-2025-000001", "a.xml", False)
    assert json.loads(p1[7]) == ["identificar", "extrair"]
    assert p2[2] == "escalar" and p2[4] is None and p2[5] is None and p2[6] is True


def test_auditoria_reprocessar_o_pedido_substitui_a_linha(
    conexao: duckdb.DuckDBPyConnection,
) -> None:
    registrador = RegistradorAuditoria(conexao, logger=structlog.get_logger("t"))
    registrador.registrar("P1", _decisao())
    registrador.registrar("P1", _decisao(motivo="Reprocessado."))
    assert conexao.execute("SELECT count(*), max(motivo) FROM auditoria").fetchone() == (
        1,
        "Reprocessado.",
    )


def test_auditoria_sanitiza_tabela_e_log() -> None:
    conta, barras = "123456789012", "03399" + "1" * 39
    con = duckdb.connect(":memory:")
    destino = io.StringIO()
    configurar_logging(destino)
    try:
        RegistradorAuditoria(con).registrar(
            "P1",
            _decisao(motivo=f"Conta {conta} boleto {barras}"),
            nos_percorridos=[f"no {conta}"],
        )
    finally:
        structlog.reset_defaults()
    gravado = con.execute("SELECT motivo, nos_percorridos_json FROM auditoria").fetchone()
    assert gravado is not None
    texto = " ".join(gravado) + destino.getvalue()
    assert not re.search(r"\d{5,}", texto.replace("PAG-2025-000001", ""))
    assert "PAG-2025-000001" in destino.getvalue()
    registro = json.loads(destino.getvalue())
    assert registro["event"] == "pedido_processado" and registro["acao"] == "enviar"
    con.close()
