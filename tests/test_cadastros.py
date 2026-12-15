"""Cadastros: fixture sintética pequena gerada em `tmp_path` (nada da base real)."""

from pathlib import Path

import openpyxl
import pytest

from agente_comprovantes.dominio.modelos import CentroCusto, Solicitante
from agente_comprovantes.tratamento.cadastros import (
    IndiceSolicitantes,
    areas_sem_centro_custo,
    ler_centros_custo,
    ler_codigos_centro_custo,
    ler_fornecedores,
    ler_solicitantes,
)

CENTROS = [
    ("codigo", "descricao", "area_dona", "restrito"),
    ("CC-AAA-01", "Despesas A", "Area Alfa", "não"),
    ("CC-BBB-02", "Folha B", "Área Beta", "sim (Beta e Finanças)"),
]
FORNECEDORES = [
    ("razao_social", "cnpj", "centro_custo_padrao"),
    ("Agência Teste Ltda", "99.100.200/0001-00", "CC-AAA-01"),
    ("Pessoa Física Teste", "12345678901", "CC-BBB-02"),
]
SOLICITANTES = [
    ("nome", "email", "area", "id_slack"),
    ("Ana Souza", "Ana.Souza@empresa-ficticia.example", "Area Alfa", "U001"),
    ("João Lima", "joao.lima@empresa-ficticia.example", "Área Beta", "U002"),
    ("Maria Dias", "maria.dias@empresa-ficticia.example", "Area Alfa", "U003"),
    ("Maria Dias", "maria.dias2@empresa-ficticia.example", "Área Beta", "U004"),
]


@pytest.fixture
def cadastro(tmp_path: Path) -> Path:
    livro = openpyxl.Workbook()
    livro.remove(livro.active)  # type: ignore[arg-type]
    for aba, linhas in (
        ("centros_de_custo", CENTROS),
        ("fornecedores", FORNECEDORES),
        ("solicitantes", SOLICITANTES),
    ):
        planilha = livro.create_sheet(aba)
        for linha in linhas:
            planilha.append(linha)
        planilha.append((None,) * len(linhas[0]))  # linha vazia deve ser ignorada
    caminho = tmp_path / "centros_de_custo.xlsx"
    livro.save(caminho)
    return caminho


def test_le_centros_custo_preservando_restrito(cadastro: Path) -> None:
    centros = ler_centros_custo(cadastro)
    assert [c.codigo for c in centros] == ["CC-AAA-01", "CC-BBB-02"]
    assert centros[1].restrito == "sim (Beta e Finanças)"
    assert centros[1].e_restrito and not centros[0].e_restrito
    assert ler_codigos_centro_custo(cadastro) == ["CC-AAA-01", "CC-BBB-02"]


def test_le_fornecedores(cadastro: Path) -> None:
    fornecedores = ler_fornecedores(cadastro)
    assert [f.documento for f in fornecedores] == ["99100200000100", "12345678901"]
    assert fornecedores[0].centro_custo_padrao == "CC-AAA-01"


def test_le_solicitantes_com_email_example(cadastro: Path) -> None:
    solicitantes = ler_solicitantes(cadastro)
    assert len(solicitantes) == 4
    assert solicitantes[0].email.endswith(".example")
    assert solicitantes[0].id_slack == "U001"


def test_identifica_por_id_slack(cadastro: Path) -> None:
    indice = IndiceSolicitantes(ler_solicitantes(cadastro))
    achado = indice.por_id_slack("U002")
    assert achado is not None and achado.nome == "João Lima"
    assert indice.por_id_slack("U999") is None
    assert indice.por_id_slack(None) is None


def test_identifica_por_email_normalizado(cadastro: Path) -> None:
    indice = IndiceSolicitantes(ler_solicitantes(cadastro))
    achado = indice.por_email("  ANA.SOUZA@empresa-ficticia.example ")
    assert achado is not None and achado.id_slack == "U001"
    assert indice.por_email("outro@empresa-ficticia.example") is None


def test_nome_ignora_acento_e_caixa(cadastro: Path) -> None:
    indice = IndiceSolicitantes(ler_solicitantes(cadastro))
    achado = indice.por_nome("JOAO  lima")
    assert achado is not None and achado.email == "joao.lima@empresa-ficticia.example"


def test_homonimo_e_sem_match_sao_desconhecidos(cadastro: Path) -> None:
    indice = IndiceSolicitantes(ler_solicitantes(cadastro))
    assert indice.por_nome("Maria Dias") is None
    assert indice.por_nome("Fulano Inexistente") is None


def test_csv_usa_email_quando_a_coluna_existe(cadastro: Path) -> None:
    indice = IndiceSolicitantes(ler_solicitantes(cadastro))
    # com a coluna de e-mail, o nome não serve de fallback
    assert indice.identificar_csv(email="", nome="João Lima") is None
    achado = indice.identificar_csv(email="maria.dias2@empresa-ficticia.example", nome="x")
    assert achado is not None and achado.id_slack == "U004"
    assert indice.identificar_csv(email=None, nome="João Lima") is not None


def test_email_duplicado_no_cadastro_e_ambiguo() -> None:
    a = Solicitante(nome="A", email="x@y.example", area="Z", id_slack="U1")
    b = Solicitante(nome="B", email="X@y.example", area="Z", id_slack="U2")
    assert IndiceSolicitantes([a, b]).por_email("x@y.example") is None


def test_integridade_das_areas(cadastro: Path) -> None:
    centros = ler_centros_custo(cadastro)
    solicitantes = ler_solicitantes(cadastro)
    assert areas_sem_centro_custo(solicitantes, centros) == []


def test_integridade_aponta_area_sem_dona() -> None:
    centros = [CentroCusto(codigo="CC-AAA-01", descricao="d", area_dona="Alfa")]
    solicitantes = [
        Solicitante(nome="A", email="a@x.example", area="alfa"),
        Solicitante(nome="B", email="b@x.example", area="Gama"),
    ]
    assert areas_sem_centro_custo(solicitantes, centros) == ["Gama"]
