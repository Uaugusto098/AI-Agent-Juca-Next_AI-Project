from datetime import datetime
from pathlib import Path

from agente_comprovantes.tratamento.comprovantes.leitor_excel import ler_excel

FIXTURES = Path(__file__).parent / "fixtures"


def test_acha_cabecalho_deslocado_e_ignora_aba_auxiliar() -> None:
    resultado = ler_excel(FIXTURES / "c1.xlsx")

    assert [r.protocolo for r in resultado.registros] == [
        "PAG-2026-000201",
        "PAG-2026-000202",
        "PAG-2026-000203",
    ]
    fisica, juridica, outra_ordem = resultado.registros
    assert (fisica.aba, fisica.linha_origem, fisica.arquivo) == ("Jan-26", 4, "c1.xlsx")
    assert fisica.data == datetime(2026, 1, 7)
    assert fisica.documento == "000.000.001-00"  # CPF, 11 dígitos
    assert fisica.conta_destino == "001/0001/99999-9"
    assert fisica.via == "1ª via"  # coluna "Emissão"
    assert juridica.data == 46035  # serial preservado
    assert juridica.documento == "99.000.001/0001-00"  # CNPJ, 14 dígitos
    assert juridica.via == "2ª via"
    assert outra_ordem.documento == 99000002000100
    assert outra_ordem.favorecido == "Beta Materiais S.A."
    assert [(r.aba, r.motivo) for r in resultado.rejeitadas] == [("Fev-26", "sem_protocolo")]


def test_contagem_fecha_com_o_total_de_linhas() -> None:
    resultado = ler_excel(FIXTURES / "c1.xlsx")

    total_de_linhas = 7 + 3 + 2
    lidas = len(resultado.registros) + len(resultado.rejeitadas) + resultado.ignoradas
    assert lidas == total_de_linhas


def test_arquivo_ilegivel_vira_rejeicao(tmp_path: Path) -> None:
    quebrado = tmp_path / "x.xlsx"
    quebrado.write_bytes(b"isto nao e um zip")

    assert [r.motivo for r in ler_excel(quebrado).rejeitadas] == ["excel_ilegivel"]
