from datetime import date, datetime
from decimal import Decimal

import pytest

from agente_comprovantes.tratamento import normalizacao
from agente_comprovantes.tratamento.comprovantes.tipos import ValorBruto


def test_protocolo_aceita_com_e_sem_hifen() -> None:
    assert normalizacao.protocolo("PAG2026000008") == "PAG-2026-000008"
    assert normalizacao.protocolo(" pag-2026-000008 ") == "PAG-2026-000008"
    assert normalizacao.protocolo("PAG-2026-08") is None


@pytest.mark.parametrize(
    "bruto",
    [
        "2026-01-07",
        "20260107",
        "07-jan-2026",
        "07/01/26",
        "07/01/2026",
        "2026-01-07 00:00:00",
        datetime(2026, 1, 7, 12, 0),
        date(2026, 1, 7),
        46029,
        "46029",
    ],
)
def test_datas(bruto: ValorBruto) -> None:
    assert normalizacao.data(bruto) == date(2026, 1, 7)


@pytest.mark.parametrize("bruto", [None, "", "sem data", "31/02/2026", "07-xyz-2026", 5, "ontem"])
def test_datas_invalidas(bruto: ValorBruto) -> None:
    assert normalizacao.data(bruto) is None


@pytest.mark.parametrize(
    ("bruto", "esperado"),
    [
        ("5941.69", "5941.69"),
        ("R$ 993,31", "993.31"),
        ("10.418,55", "10418.55"),
        ("R$\xa07.443,27", "7443.27"),
        (1500.5, "1500.50"),
        (10, "10.00"),
    ],
)
def test_valores(bruto: ValorBruto, esperado: str) -> None:
    assert normalizacao.valor(bruto) == Decimal(esperado)


def test_valor_em_centavos_so_quando_pedido() -> None:
    assert normalizacao.valor("0000000816588", em_centavos=True) == Decimal("8165.88")
    assert normalizacao.valor("816588") == Decimal("816588.00")


@pytest.mark.parametrize("bruto", ["1,234.56", "abc", "", None, "1.234"])
def test_valores_invalidos(bruto: ValorBruto) -> None:
    assert normalizacao.valor(bruto) is None


def test_documento_cpf_e_cnpj_sem_validar_digito() -> None:
    assert normalizacao.documento("000.000.001-00") == ("00000000100", "CPF")
    assert normalizacao.documento("99.000.001/0001-00") == ("99000001000100", "CNPJ")
    assert normalizacao.documento(100) == ("00000000100", "CPF")  # Excel come os zeros
    assert normalizacao.documento(99000002000100) == ("99000002000100", "CNPJ")
    assert normalizacao.documento("123") is None


def test_via_forma_e_nome() -> None:
    assert [normalizacao.via(v) for v in (None, 1, "2", "1ª via", "2ª via")] == [1, 1, 2, 1, 2]
    assert normalizacao.via("terceira") is None
    brutos = ("Transferência PIX", "Transf. TED", "Bol.", "BOL", "cheque")
    assert [normalizacao.forma(f) for f in brutos] == ["PIX", "TED", "BOLETO", "BOLETO", None]
    assert normalizacao.nome_normalizado(" Épsilon  Produções ") == "EPSILON PRODUCOES"


def test_boleto_na_coluna_da_conta_vira_codigo_de_barras() -> None:
    linha_digitavel = "0" * 47
    assert normalizacao.destino(f"BOL:{linha_digitavel}", None) == (None, linha_digitavel)
    assert normalizacao.destino(linha_digitavel, None) == (None, linha_digitavel)
    assert normalizacao.destino("001/1234/56789-0", None) == ("001/1234/56789-0", None)


@pytest.mark.parametrize("bruto", ["CC-TST-01", "CCTST01", "TST-01", "cctst01", "CC TST 01"])
def test_centro_custo_reescreve_grafias_de_codigo_oficial(bruto: str) -> None:
    variantes = normalizacao.variantes_centro_custo(["CC-TST-01"])
    assert normalizacao.centro_custo(bruto, variantes) == "CC-TST-01"


def test_centro_custo_nao_inventa_codigo_fora_do_cadastro() -> None:
    variantes = normalizacao.variantes_centro_custo(["CC-TST-01"])
    assert normalizacao.centro_custo("CCTST09", variantes) is None
    assert normalizacao.centro_custo("TST-09", variantes) is None
