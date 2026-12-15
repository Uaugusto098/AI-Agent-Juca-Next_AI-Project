from pathlib import Path

from agente_comprovantes.tratamento.comprovantes.leitor_xml import ler_xml

FIXTURES = Path(__file__).parent / "fixtures"


def test_le_os_dois_schemas_no_mesmo_arquivo() -> None:
    resultado = ler_xml(FIXTURES / "b1.xml")

    v1, v1_segunda, v2_segunda, v2_sem_cc = resultado.registros
    assert v1.layout == "pagamento"
    assert v1.conta_destino == "260/0001/12345-6"
    assert (v1.via, v1.emitido, v1.arquivo) == (1, None, "b1.xml")
    assert v1.linha_origem == 3
    assert (v1_segunda.via, v1_segunda.emitido) == (2, "10/01/2026")
    assert v1_segunda.documento is None
    assert v1_segunda.centro_custo is None
    assert v1_segunda.codigo_barras is not None
    assert v2_segunda.layout == "registro"
    assert (v2_segunda.via, v2_segunda.emitido) == ("2", "17/01/2026")
    assert v2_segunda.favorecido == "Gama EPP"
    assert v2_segunda.conta_destino == "237/0002/65432-1"
    assert v2_sem_cc.centro_custo is None
    assert v2_sem_cc.codigo_barras == "1111"
    assert [r.motivo for r in resultado.rejeitadas] == ["sem_protocolo"]


def test_xml_malformado_nao_derruba_o_lote() -> None:
    resultado = ler_xml(FIXTURES / "b2.xml")

    assert not resultado.registros
    assert [r.motivo for r in resultado.rejeitadas] == ["xml_malformado"]


def test_xml_malformado_perde_so_os_elementos_quebrados() -> None:
    resultado = ler_xml(FIXTURES / "b3.xml")

    assert [r.protocolo for r in resultado.registros] == [
        "PAG-2026-000301",
        "PAG-2026-000302",
        "PAG-2026-000303",
        "PAG-2026-000304",
    ]
    assert resultado.registros[1].favorecido == "Beta & Filhos"
    assert [r.linha_origem for r in resultado.registros] == [3, 7, 11, 12]
    assert [(r.linha_origem, r.motivo) for r in resultado.rejeitadas] == [
        (14, "xml_malformado"),
        (18, "xml_malformado"),
    ]
