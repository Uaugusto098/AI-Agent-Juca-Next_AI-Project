"""Lê todas as origens, aplica o contrato e grava no DuckDB numa única transação."""

import csv
import io
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import Any

import duckdb
import pyarrow as pa
from pydantic import BaseModel

from .cadastros import (
    IndiceFornecedores,
    IndiceSolicitantes,
    areas_sem_centro_custo,
    ler_centros_custo,
    ler_fornecedores,
    ler_solicitantes,
)
from .comprovantes.leitor_excel import ler_excel
from .comprovantes.leitor_txt import ler_txt
from .comprovantes.leitor_xml import ler_xml
from .comprovantes.tipos import ResultadoLeitura
from .normalizacao import variantes_centro_custo
from .pedidos.leitor_csv import ler_pedidos_csv
from .pedidos.leitor_eml import ler_pedidos_eml
from .pedidos.leitor_slack import ler_pedidos_slack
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
_ESQUEMA_CENTROS_CUSTO = pa.schema(
    [("codigo", _TEXTO), ("descricao", _TEXTO), ("area_dona", _TEXTO), ("restrito", _TEXTO)]
)
_ESQUEMA_FORNECEDORES = pa.schema(
    [("razao_social", _TEXTO), ("documento", _TEXTO), ("centro_custo_padrao", _TEXTO)]
)
_ESQUEMA_SOLICITANTES = pa.schema(
    [("nome", _TEXTO), ("email", _TEXTO), ("area", _TEXTO), ("id_slack", _TEXTO)]
)
_ESQUEMA_PEDIDOS = pa.schema(
    [
        ("id_pedido", _TEXTO),
        ("canal", _TEXTO),
        ("solicitante_id", _TEXTO),
        ("texto", _TEXTO),
        ("data_envio", pa.timestamp("us")),
    ]
)
_CANAIS = ("csv", "slack", "email")

# Um registro por protocolo: 2ª via, depois a emissão mais recente, depois um critério estável.
_VISAO_PAGAMENTOS = """
CREATE OR REPLACE VIEW pagamentos AS
SELECT * FROM comprovantes
QUALIFY row_number() OVER (
    PARTITION BY protocolo
    ORDER BY via DESC, emitido DESC NULLS LAST, arquivo, linha_origem, aba NULLS FIRST
) = 1
"""


class ResumoPedidosCanal(BaseModel):
    pedidos: int
    identificados: int
    desconhecidos: int
    pct_identificados: float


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
    cadastros: dict[str, int]
    pedidos: int
    pedidos_por_canal: dict[str, ResumoPedidosCanal]
    pedidos_id_duplicados: int
    gabarito_com_pedido: int
    gabarito_sem_pedido: int
    areas_solicitantes_sem_centro_custo: int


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


def _decodificar(caminho: Path) -> str:
    bruto = caminho.read_bytes()
    try:
        return bruto.decode("utf-8-sig")
    except UnicodeDecodeError:
        return bruto.decode("cp1252")


def _ler_gabarito(caminho: Path) -> pa.Table:
    """Todas as colunas como texto, com os nomes exatamente como estão no cabeçalho."""
    leitor = csv.reader(io.StringIO(_decodificar(caminho), newline=""))
    cabecalho = next(leitor)
    linhas = [dict(zip(cabecalho, linha, strict=True)) for linha in leitor if linha]
    return pa.Table.from_pylist(linhas, schema=pa.schema([(c, _TEXTO) for c in cabecalho]))


def _resumir_pedidos(
    conexao: duckdb.DuckDBPyConnection,
) -> tuple[int, dict[str, ResumoPedidosCanal], int, int, int]:
    por_canal = {}
    for canal in _CANAIS:
        total, identificados = conexao.execute(
            "SELECT count(*), count(solicitante_id) FROM pedidos WHERE canal = ?", [canal]
        ).fetchone() or (0, 0)
        por_canal[canal] = ResumoPedidosCanal(
            pedidos=total,
            identificados=identificados,
            desconhecidos=total - identificados,
            pct_identificados=round(100 * identificados / total, 2) if total else 0.0,
        )
    total = _um(conexao, "SELECT count(*) FROM pedidos")
    duplicados = total - _um(conexao, "SELECT count(DISTINCT id_pedido) FROM pedidos")
    com_pedido = _um(
        conexao,
        "SELECT count(DISTINCT id_pedido) FROM gabarito_treino "
        "WHERE id_pedido IN (SELECT id_pedido FROM pedidos)",
    )
    sem_pedido = _um(conexao, "SELECT count(DISTINCT id_pedido) FROM gabarito_treino") - com_pedido
    return total, por_canal, duplicados, com_pedido, sem_pedido


def _resumir(
    conexao: duckdb.DuckDBPyConnection, avisos: Counter[str], areas_sem_dona: int
) -> ResumoCarga:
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
    pedidos, por_canal, duplicados, com_pedido, sem_pedido = _resumir_pedidos(conexao)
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
        cadastros={
            tabela: _um(conexao, f"SELECT count(*) FROM {tabela}")
            for tabela in ("centros_custo", "fornecedores", "solicitantes", "gabarito_treino")
        },
        pedidos=pedidos,
        pedidos_por_canal=por_canal,
        pedidos_id_duplicados=duplicados,
        gabarito_com_pedido=com_pedido,
        gabarito_sem_pedido=sem_pedido,
        areas_solicitantes_sem_centro_custo=areas_sem_dona,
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
    lista_centros = ler_centros_custo(cadastro)
    lista_fornecedores = ler_fornecedores(cadastro)
    lista_solicitantes = ler_solicitantes(cadastro)
    fornecedores = IndiceFornecedores(lista_fornecedores)
    centros_custo = variantes_centro_custo(c.codigo for c in lista_centros)
    areas_sem_dona = areas_sem_centro_custo(lista_solicitantes, lista_centros)

    pasta_pedidos = base / "pedidos"
    indice_solicitantes = IndiceSolicitantes(lista_solicitantes)
    pedidos = [
        *ler_pedidos_csv(pasta_pedidos / "pedidos.csv", indice_solicitantes),
        *ler_pedidos_slack(pasta_pedidos / "slack_export.json", indice_solicitantes),
        *ler_pedidos_eml(pasta_pedidos / "emails", indice_solicitantes),
    ]
    gabarito = _ler_gabarito(base / "treino" / "respostas_treino.csv")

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
        _tabela(
            conexao,
            "centros_custo",
            [c.model_dump() for c in lista_centros],
            _ESQUEMA_CENTROS_CUSTO,
        )
        _tabela(
            conexao,
            "fornecedores",
            [f.model_dump() for f in lista_fornecedores],
            _ESQUEMA_FORNECEDORES,
        )
        _tabela(
            conexao,
            "solicitantes",
            [s.model_dump() for s in lista_solicitantes],
            _ESQUEMA_SOLICITANTES,
        )
        _tabela(conexao, "pedidos", [p.model_dump() for p in pedidos], _ESQUEMA_PEDIDOS)
        conexao.register("gabarito", gabarito)
        conexao.execute("CREATE OR REPLACE TABLE gabarito_treino AS SELECT * FROM gabarito")
        conexao.unregister("gabarito")
        conexao.execute(_VISAO_PAGAMENTOS)
        conexao.commit()
    except BaseException:
        conexao.rollback()
        raise
    return _resumir(conexao, avisos, len(areas_sem_dona))
