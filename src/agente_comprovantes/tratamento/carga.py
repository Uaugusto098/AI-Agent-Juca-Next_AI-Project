"""Lê todas as origens, aplica o contrato e grava no DuckDB numa única transação."""

from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import Any

import duckdb
import pyarrow as pa
from pydantic import BaseModel

from .cadastros import IndiceFornecedores, ler_codigos_centro_custo, ler_fornecedores
from .comprovantes.leitor_excel import ler_excel
from .comprovantes.leitor_txt import ler_txt
from .comprovantes.leitor_xml import ler_xml
from .comprovantes.tipos import ResultadoLeitura
from .normalizacao import variantes_centro_custo
from .qualidade import tratar

_LEITORES: dict[str, tuple[str, Callable[[Path], ResultadoLeitura]]] = {
    ".xml": ("xml", ler_xml),
    ".txt": ("txt", ler_txt),
    ".xlsx": ("excel", ler_excel),
}

_TEXTO, _INTEIRO = pa.string(), pa.int64()
_ESQUEMA_COMPROVANTES = pa.schema(
    [
        ("protocolo", _TEXTO),
        ("data", pa.date32()),
        ("valor", pa.decimal128(14, 2)),
        ("favorecido", _TEXTO),
        ("favorecido_normalizado", _TEXTO),
        ("documento", _TEXTO),
        ("tipo_documento", _TEXTO),
        ("centro_custo", _TEXTO),
        ("cc_origem", _TEXTO),
        ("forma", _TEXTO),
        ("conta_destino", _TEXTO),
        ("codigo_barras", _TEXTO),
        ("via", _INTEIRO),
        ("emitido", pa.timestamp("us")),
        ("descricao", _TEXTO),
        ("autenticacao", _TEXTO),
        ("arquivo", _TEXTO),
        ("linha_origem", _INTEIRO),
        ("aba", _TEXTO),
        ("layout", _TEXTO),
        ("origem", _TEXTO),
    ]
)
_ESQUEMA_QUARENTENA = pa.schema(
    [
        ("origem", _TEXTO),
        ("arquivo", _TEXTO),
        ("linha_origem", _INTEIRO),
        ("aba", _TEXTO),
        ("motivo", _TEXTO),
        ("conteudo", _TEXTO),
    ]
)
_ESQUEMA_ARQUIVOS = pa.schema(
    [
        ("origem", _TEXTO),
        ("arquivo", _TEXTO),
        ("lidos", _INTEIRO),
        ("validos", _INTEIRO),
        ("quarentena", _INTEIRO),
        ("ignoradas", _INTEIRO),
    ]
)

# Um registro por protocolo: 2ª via, depois a emissão mais recente, depois um critério estável.
_VISAO_PAGAMENTOS = """
CREATE OR REPLACE VIEW pagamentos AS
SELECT * FROM comprovantes
QUALIFY row_number() OVER (
    PARTITION BY protocolo
    ORDER BY via DESC, emitido DESC NULLS LAST, arquivo, linha_origem, aba NULLS FIRST
) = 1
"""


class ResumoCarga(BaseModel):
    """Só números agregados: é o que pode ir para o terminal e para a documentação."""

    origens: dict[str, dict[str, int]]
    motivos: dict[str, dict[str, int]]
    avisos: dict[str, int]
    cc_fornecedor_padrao: int
    tipos_documento: dict[str, int]
    protocolos_com_segunda_via: int
    protocolos_com_varias_segundas_vias: int
    protocolos_divergentes: dict[str, int]
    pagamentos: int


def _tabela(
    conexao: duckdb.DuckDBPyConnection, nome: str, linhas: list[dict[str, Any]], esquema: pa.Schema
) -> None:
    conexao.register("lote", pa.Table.from_pylist(linhas, schema=esquema))
    conexao.execute(f"CREATE OR REPLACE TABLE {nome} AS SELECT * FROM lote")
    conexao.unregister("lote")


def _um(conexao: duckdb.DuckDBPyConnection, consulta: str) -> int:
    linha = conexao.execute(consulta).fetchone()
    assert linha is not None
    return int(linha[0])


def _pares(conexao: duckdb.DuckDBPyConnection, consulta: str) -> dict[str, int]:
    return {str(chave): int(total) for chave, total in conexao.execute(consulta).fetchall()}


def _resumir(conexao: duckdb.DuckDBPyConnection, avisos: Counter[str]) -> ResumoCarga:
    origens = {
        origem: {
            "arquivos": arquivos,
            "lidos": lidos,
            "validos": validos,
            "quarentena": quarentena,
            "ignoradas": ignoradas,
        }
        for origem, arquivos, lidos, validos, quarentena, ignoradas in conexao.execute(
            "SELECT origem, count(*), sum(lidos), sum(validos), sum(quarentena), sum(ignoradas) "
            "FROM carga_arquivos GROUP BY origem ORDER BY origem"
        ).fetchall()
    }
    motivos: dict[str, dict[str, int]] = {}
    for origem, motivo, total in conexao.execute(
        "SELECT origem, motivo, count(*) FROM comprovantes_quarentena GROUP BY ALL ORDER BY ALL"
    ).fetchall():
        motivos.setdefault(origem, {})[motivo] = total

    divergentes = {
        campo: _um(
            conexao,
            "SELECT count(*) FROM (SELECT protocolo FROM comprovantes GROUP BY protocolo "
            f"HAVING count(DISTINCT {campo}) > 1)",
        )
        for campo in ("data", "valor", "favorecido_normalizado", "centro_custo")
    }
    return ResumoCarga(
        origens=origens,
        motivos=motivos,
        avisos=dict(sorted(avisos.items())),
        cc_fornecedor_padrao=_um(
            conexao, "SELECT count(*) FROM comprovantes WHERE cc_origem = 'fornecedor_padrao'"
        ),
        tipos_documento=_pares(
            conexao,
            "SELECT coalesce(tipo_documento, 'sem_documento'), count(*) FROM comprovantes "
            "GROUP BY ALL ORDER BY ALL",
        ),
        protocolos_com_segunda_via=_um(
            conexao, "SELECT count(DISTINCT protocolo) FROM comprovantes WHERE via = 2"
        ),
        protocolos_com_varias_segundas_vias=_um(
            conexao,
            "SELECT count(*) FROM (SELECT protocolo FROM comprovantes WHERE via = 2 "
            "GROUP BY protocolo HAVING count(*) > 1)",
        ),
        protocolos_divergentes=divergentes,
        pagamentos=_um(conexao, "SELECT count(*) FROM pagamentos"),
    )


def carregar(base: Path, conexao: duckdb.DuckDBPyConnection) -> ResumoCarga:
    """Recria as tabelas a partir de `base`; repetir com a mesma base dá o mesmo resultado."""
    caminhos = sorted(
        (c for c in (base / "comprovantes").rglob("*") if c.suffix.lower() in _LEITORES),
        key=lambda c: c.relative_to(base).as_posix(),
    )
    if not caminhos:
        raise FileNotFoundError(f"nenhum comprovante em {base / 'comprovantes'}")
    cadastro = base / "centros_de_custo.xlsx"
    fornecedores = IndiceFornecedores(ler_fornecedores(cadastro))
    centros_custo = variantes_centro_custo(ler_codigos_centro_custo(cadastro))

    comprovantes: list[dict[str, Any]] = []
    quarentena: list[dict[str, Any]] = []
    arquivos: list[dict[str, Any]] = []
    avisos: Counter[str] = Counter()
    for caminho in caminhos:
        origem, leitor = _LEITORES[caminho.suffix.lower()]
        leitura = leitor(caminho)
        tratado = tratar(leitura, fornecedores, centros_custo)
        comprovantes.extend({**c.model_dump(), "origem": origem} for c in tratado.comprovantes)
        quarentena.extend({**q.model_dump(), "origem": origem} for q in tratado.quarentena)
        avisos.update(tratado.avisos)
        arquivos.append(
            {
                "origem": origem,
                "arquivo": caminho.name,
                "lidos": len(leitura.registros) + len(leitura.rejeitadas) + leitura.ignoradas,
                "validos": len(tratado.comprovantes),
                "quarentena": len(tratado.quarentena),
                "ignoradas": leitura.ignoradas,
            }
        )

    conexao.begin()
    try:
        _tabela(conexao, "comprovantes", comprovantes, _ESQUEMA_COMPROVANTES)
        _tabela(conexao, "comprovantes_quarentena", quarentena, _ESQUEMA_QUARENTENA)
        _tabela(conexao, "carga_arquivos", arquivos, _ESQUEMA_ARQUIVOS)
        conexao.execute(_VISAO_PAGAMENTOS)
        conexao.commit()
    except BaseException:
        conexao.rollback()
        raise
    return _resumir(conexao, avisos)
