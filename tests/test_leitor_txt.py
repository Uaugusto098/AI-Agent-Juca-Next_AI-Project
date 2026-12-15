from pathlib import Path

from agente_comprovantes.tratamento.comprovantes.leitor_txt import ler_txt

FIXTURES = Path(__file__).parent / "fixtures"


def test_ponto_virgula_recupera_separador_ausente_e_ignora_controle() -> None:
    resultado = ler_txt(FIXTURES / "a1.txt")

    assert [r.protocolo for r in resultado.registros] == [
        "PAG-2026-000001",
        "PAG-2026-000002",
        "PAG-2026-000003",
    ]
    primeiro, colado_favorecido, colado_data = resultado.registros
    assert primeiro.conta_destino == "001/1234/56789-0"
    assert primeiro.arquivo == "a1.txt"
    assert primeiro.linha_origem == 2
    assert colado_favorecido.valor == "R$ 10,00"
    assert colado_favorecido.favorecido == "Beta Materiais S.A."
    assert (colado_data.data, colado_data.valor) == ("22-jul-2026", "3112,97")
    assert [(r.linha_origem, r.motivo) for r in resultado.rejeitadas] == [(5, "colunas_incorretas")]
    assert resultado.ignoradas == 3  # cabeçalho, linha vazia e TOTAL


def test_barra_em_cp1252_remove_campo_vazio_extra() -> None:
    resultado = ler_txt(FIXTURES / "a2.txt")

    extra, boleto, sem_cnpj = resultado.registros
    assert extra.favorecido == "Épsilon Produções EPP"
    assert extra.protocolo == "PAG-2026-000005"
    assert boleto.via == "2"
    assert boleto.conta_destino is not None and boleto.conta_destino.startswith("BOL:")
    assert sem_cnpj.favorecido == "Eta Construções"
    assert sem_cnpj.documento is None
    assert not resultado.rejeitadas
    assert resultado.ignoradas == 1


def test_posicional_tolera_hifen_e_cnpj_em_branco_e_isola_corte() -> None:
    resultado = ler_txt(FIXTURES / "a3.txt")

    normal, com_hifen, sem_documento = resultado.registros
    assert (normal.data, normal.valor, normal.documento) == (
        "20261014",
        "0000000816588",
        "99000006000100",
    )
    assert int(str(com_hifen.valor)) == 727004
    assert com_hifen.documento == "99000007000100"
    assert com_hifen.favorecido == "IOTA REPRESENTACOES LTDA"
    assert sem_documento.documento is None
    assert sem_documento.favorecido == "KAPPA & LAMBDA LTDA"
    assert (sem_documento.centro_custo, sem_documento.via) == ("CC-TST-02", "2")
    assert [(r.linha_origem, r.motivo) for r in resultado.rejeitadas] == [
        (4, "linha_posicional_truncada")
    ]
    assert resultado.ignoradas == 1


def test_recupera_colunas_coladas_e_rejeita_protocolo_vazio() -> None:
    resultado = ler_txt(FIXTURES / "a4.txt")

    data_colada, cnpj_colado, sem_valor = resultado.registros
    assert (data_colada.protocolo, data_colada.data) == ("PAG-2026-000011", "07-jan-2026")
    assert cnpj_colado.favorecido == "Beta Materiais S.A."
    assert cnpj_colado.documento == "99.000.002/0001-00"
    assert (sem_valor.protocolo, sem_valor.valor) == ("PAG-2026-000013", None)
    assert [(r.linha_origem, r.motivo) for r in resultado.rejeitadas] == [(4, "sem_protocolo")]


def test_posicional_com_data_ou_valor_em_branco_vira_campo_vazio() -> None:
    resultado = ler_txt(FIXTURES / "a5.txt")

    sem_data, sem_valor = resultado.registros
    assert (sem_data.data, sem_data.protocolo) == (None, "PAG2026000014")
    assert (sem_valor.valor, sem_valor.data) == (None, "20261014")
    assert not resultado.rejeitadas


def test_posicional_inteiro_com_protocolo_em_branco_nao_e_truncada(tmp_path: Path) -> None:
    linha = f"20261014{100:013d}{'99000005000100'}{'EPSILON ME':<40}{'CC-TST-01':<10}{'':<14}PIX1"
    arquivo = tmp_path / "x.txt"
    arquivo.write_text(f"{linha}\n{linha[:60]}\n", encoding="utf-8")

    resultado = ler_txt(arquivo)

    assert [r.motivo for r in resultado.rejeitadas] == [
        "sem_protocolo",
        "linha_posicional_truncada",
    ]
