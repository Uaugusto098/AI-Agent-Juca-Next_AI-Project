"""Gera as fixtures sintéticas (dados inventados). Os nomes de arquivo são neutros de propósito.

Uso: uv run python tests/fixtures/gerar_fixtures.py
"""

from datetime import datetime
from pathlib import Path

import openpyxl

PASTA = Path(__file__).parent


def posicional(
    data: str, centavos: int, cnpj: str, nome: str, cc: str, protocolo: str, forma: str, via: int
) -> str:
    return f"{data}{centavos:013d}{cnpj:<14}{nome:<40}{cc:<10}{protocolo:<14}{forma}{via}"


def gravar(nome: str, linhas: list[str], codificacao: str) -> None:
    (PASTA / nome).write_bytes(("\r\n".join(linhas) + "\r\n").encode(codificacao))


def gerar_txt() -> None:
    gravar(
        "a1.txt",
        [
            "protocolo;data;valor;favorecido;cnpj;centro_custo;forma;conta_destino;via",
            "PAG-2026-000001;07-jan-2026;R$ 1.234,56;Alfa Servicos Ltda;99.000.001/0001-00;"
            "CC-TST-01;TED;001/1234/56789-0;1",
            "PAG-2026-000002;08-jan-2026;R$ 10,00Beta Materiais S.A.;99.000.002/0001-00;"
            "CC-TST-02;pix;260/0001/11111-1;1",
            "PAG-2026-000003;22-jul-20263112,97;Gama EPP;99.000.003/0001-00;"
            "CC-TST-02;TED;077/0001/22222-2;2",
            "PAG-2026-000004;sem data;Delta;CC-TST-02;TED;077/0001/33333-3;1",
            "",
            "TOTAL;3;4357,53",
        ],
        "utf-8-sig",
    )
    gravar(
        "a2.txt",
        [
            "2026-07-02||Épsilon Produções EPP|99.000.004/0001-00|500,00|PIX|CC-TST-01|"
            "PAG-2026-000005|1|341/0001/44444-4",
            "2026-07-03|Zeta Assessoria|99.000.005/0001-00|R$ 75,10|boleto|CC-TST-01|"
            "PAG-2026-000006|2|BOL:00000000000000000000000000000000000000000000000",
            "2026-07-04||Eta Construções||80,00|TED|CC-TST-01|PAG-2026-000007|1|033/1/2-3",
            "TOTAL|3|655,10",
        ],
        "cp1252",
    )
    normal = posicional(
        "20261014", 816588, "99000006000100", "THETA LOGISTICA ME", "CC-TST-01",
        "PAG2026000008", "PIX", 1,
    )  # fmt: skip
    com_hifen = posicional(
        "20261014", 727004, "99000007000100", "IOTA REPRESENTACOES LTDA", "CC-TST-02",
        "PAG2026000009", "TED", 1,
    )  # fmt: skip
    sem_documento = posicional(
        "20261015", 5000, "", "KAPPA & LAMBDA LTDA", "CC-TST-02", "PAG2026000010", "BOL", 2
    )
    gravar(
        "a3.txt",
        [
            normal,
            com_hifen[:8] + "-" + com_hifen[9:],
            sem_documento,
            normal[:60],
            "99999999TOTAL 000000003",
        ],
        "utf-8",
    )


XML = """<?xml version="1.0" encoding="utf-8"?>
<exportacao>
  <pagamento>
    <protocolo>PAG-2026-000101</protocolo>
    <dataPagamento>2026-01-07</dataPagamento>
    <valor moeda="BRL">R$ 993,31</valor>
    <tipo>Transf. TED</tipo>
    <favorecido><nome>Alfa Serviços Ltda</nome><cnpj>99.000.001/0001-00</cnpj></favorecido>
    <contaDestino banco="260" agencia="0001" conta="12345-6"/>
    <centroCusto>CC-TST-01</centroCusto>
    <descricao>Treinamento</descricao>
    <autenticacao>0000000000000000</autenticacao>
  </pagamento>
  <pagamento>
    <segundaVia emitidoEm="10/01/2026"/>
    <protocolo>PAG-2026-000102</protocolo>
    <dataPagamento>07-jan-2026</dataPagamento>
    <valor moeda="BRL">5941.69</valor>
    <tipo>BOLETO</tipo>
    <favorecido><nome>Beta Materiais S.A.</nome></favorecido>
    <codigoBarras>00000000000000000000000000000000000000000000000</codigoBarras>
  </pagamento>
  <Registro protocolo="PAG-2026-000103" data="14/01/26" vlr="R$ 2.626,74" forma="pix" via="2"
    emitido="17/01/2026"><Fav cnpj="99.000.003/0001-00">Gama EPP</Fav><CC>CC-TST-02</CC><Conta
    b="237" a="0002" c="65432-1"/><Obs>Locação</Obs></Registro>
  <Registro protocolo="PAG-2026-000104" data="14/01/26" vlr="501,68" forma="boleto"><Fav
    cnpj="99.000.004/0001-00">Delta EPP</Fav><CodBarras>1111</CodBarras></Registro>
  <Registro data="14/01/26" vlr="1,00" forma="pix"/>
</exportacao>
"""


def gerar_xml() -> None:
    (PASTA / "b1.xml").write_text(XML, encoding="utf-8")
    (PASTA / "b3.xml").write_text(XML_QUEBRADO, encoding="utf-8")
    (PASTA / "b2.xml").write_text("<exportacao><pagamento></exportacao>", encoding="utf-8")


def gerar_defeitos_extras() -> None:
    gravar(
        "a4.txt",
        [
            "PAG-2026-00001107-jan-2026;R$ 5,00;Alfa Servicos Ltda;99.000.001/0001-00;"
            "CC-TST-01;TED;001/1/2-3;1",
            "PAG-2026-000012;07-jan-2026;R$ 5,00;Beta Materiais S.A.99.000.002/0001-00;"
            "CC-TST-01;TED;001/1/2-3;1",
            "2026-07-02||Gama EPP|99.000.003/0001-00||PIX|CC-TST-01|PAG-2026-000013|1|341/1/2-3",
            ";07-jan-2026;R$ 5,00;Delta;99.000.004/0001-00;CC-TST-01;TED;001/1/2-3;1",
        ],
        "utf-8",
    )
    sem_data = posicional(
        " " * 8, 100, "99000005000100", "EPSILON ME", "CC-TST-01", "PAG2026000014", "PIX", 1
    )
    sem_valor = posicional(
        "20261014", 100, "99000005000100", "EPSILON ME", "CC-TST-01", "PAG2026000015", "PIX", 1
    )
    gravar("a5.txt", [sem_data, sem_valor[:8] + " " * 13 + sem_valor[21:]], "utf-8")


XML_QUEBRADO = """<?xml version="1.0" encoding="utf-8"?>
<exportacao>
  <pagamento>
    <protocolo>PAG-2026-000301</protocolo>
    <favorecido><nome>Alfa</nome></favorecido>
  </pagamento>
  <pagamento>
    <protocolo>PAG-2026-000302</protocolo>
    <favorecido><nome>Beta & Filhos</nome></favorecido>
  </pagamento>
  <Registro protocolo="PAG-2026-000303" data="14/01/26" vlr="1,00" forma="pix"/>
  <Registro protocolo="PAG-2026-000304" data="14/01/26" vlr="2,00" forma="pix"><Fav>Gama</Fav>
  </Registro>
  <pagamento>
    <protocolo>PAG-2026-000306</protocolo>
    <descricao>tag trocada</obs>
  </pagamento>
  <pagamento>
    <protocolo>PAG-2026-000305</protoc
"""


def gerar_excel() -> None:
    livro = openpyxl.Workbook()

    deslocada = livro.active
    assert deslocada is not None
    deslocada.title = "Jan-26"
    deslocada.append(["Relatório de pagamentos - janeiro/2026"])
    deslocada.append([])
    deslocada.append(
        ["ID", "Dt. Pagamento", "Valor (R$)", "Fornecedor", "CNPJ/CPF", "C. Custo",
         "Meio de pagamento", "Dados bancários", "Emissão"]
    )  # fmt: skip
    deslocada.append(
        ["PAG-2026-000201", datetime(2026, 1, 7), 1500.5, "Maria Exemplo", "000.000.001-00",
         "CC-TST-01", "PIX", "001/0001/99999-9", "1ª via"]
    )  # fmt: skip
    deslocada.append(
        ["PAG-2026-000202", 46035, "R$ 20,00", "Alfa Serviços Ltda", "99.000.001/0001-00",
         "CC-TST-02", "TED", "260/0001/88888-8", "2ª via"]
    )  # fmt: skip
    deslocada.append([])
    deslocada.append(["TOTAL", None, 1520.5])

    outra_ordem = livro.create_sheet("Fev-26")
    outra_ordem.append(
        ["tipo", "cc", "cnpj", "destino", "via", "vlr", "data_pgto", "razao_social", "protocolo"]
    )
    outra_ordem.append(
        ["pix", "CC-TST-01", 99000002000100, "341/0001/77777-7", 1, 10, "2026-02-01",
         "Beta Materiais S.A.", "PAG-2026-000203"]
    )  # fmt: skip
    outra_ordem.append(["pix", "CC-TST-01", None, None, 1, 11, "2026-02-01", "Sem protocolo"])

    auxiliar = livro.create_sheet("aux")
    auxiliar.append(["forma", "codigo"])
    auxiliar.append(["PIX", 1])

    livro.save(PASTA / "c1.xlsx")


def gerar_cadastros() -> None:
    livro = openpyxl.Workbook()
    aba = livro.active
    assert aba is not None
    aba.title = "fornecedores"
    aba.append(["razao_social", "cnpj", "centro_custo_padrao"])
    aba.append(["Alfa Serviços Ltda", "99.000.001/0001-00", "CC-TST-01"])
    aba.append(["Beta Materiais S.A.", "99.000.002/0001-00", "CC-TST-02"])
    aba.append(["Homônimo Ltda", "99.000.008/0001-00", "CC-TST-01"])
    aba.append(["Homonimo LTDA", "99.000.009/0001-00", "CC-TST-02"])
    centros = livro.create_sheet("centros_de_custo")
    centros.append(["codigo", "descricao", "area_dona", "restrito"])
    centros.append(["CC-TST-01", "Teste 1", "Area A", "não"])
    centros.append(["CC-TST-02", "Teste 2", "Area B", "não"])
    livro.save(PASTA / "d1.xlsx")


if __name__ == "__main__":
    gerar_cadastros()
    gerar_txt()
    gerar_defeitos_extras()
    gerar_xml()
    gerar_excel()
