"""Os 7 nós com repositório DuckDB em memória; o encadeamento aqui só imita o grafo da 5C."""

import re
from collections.abc import Callable, Iterator
from datetime import date, datetime
from decimal import Decimal

import duckdb
import pytest

from agente_comprovantes.adaptadores.repositorio import RepositorioDuckDB
from agente_comprovantes.agente.estado import EstadoPedido
from agente_comprovantes.agente.nos import (
    ambiguidade,
    buscar,
    extrair,
    identificar,
    permissao,
    responder,
    verificar_info,
)
from agente_comprovantes.dominio import politica
from agente_comprovantes.dominio.modelos import CampoExtraido, CamposExtraidos, CentroCusto, Pedido
from agente_comprovantes.tratamento.carga import _VISAO_PAGAMENTOS

ENVIO = datetime(2025, 5, 15, 10, 0)
CONTA = "123456789012"
BARRAS = "03399" + "1" * 39

# (protocolo, data, valor, favorecido, centro, arquivo, conta)
PAGAMENTOS = [
    ("PAG-2025-000001", date(2025, 3, 10), "100.00", "Acme Ltda", "CC-TI-01", "a.xml", CONTA),
    ("PAG-2025-000002", date(2025, 3, 12), "250.00", "Beta SA", "CC-TI-01", "b.xml", CONTA),
    ("PAG-2025-000003", date(2025, 4, 1), "300.00", "Beta SA", "CC-TI-01", "c.xml", CONTA),
    ("PAG-2025-000004", date(2025, 3, 20), "9000.00", "Folha Co", "CC-RH-02", "d.xml", CONTA),
    ("PAG-2025-000005", date(2025, 3, 21), "7000.00", "Rival Ltda", "CC-RH-02", "e.xml", CONTA),
    ("PAG-2025-000006", date(2025, 3, 22), "7100.00", "Rival Ltda", "CC-RH-02", "f.xml", CONTA),
    ("PAG-2025-000007", date(2025, 3, 23), "800.00", "Marketing Co", "CC-MKT-01", "g.xml", CONTA),
]


@pytest.fixture
def con() -> Iterator[duckdb.DuckDBPyConnection]:
    c = duckdb.connect(":memory:")
    c.execute(
        "CREATE TABLE comprovantes (protocolo VARCHAR, data DATE, valor DECIMAL(14,2), "
        "favorecido VARCHAR, favorecido_normalizado VARCHAR, documento VARCHAR, "
        "tipo_documento VARCHAR, centro_custo VARCHAR, cc_origem VARCHAR, forma VARCHAR, "
        "conta_destino VARCHAR, codigo_barras VARCHAR, via INTEGER, emitido TIMESTAMP, "
        "arquivo VARCHAR, linha_origem INTEGER, aba VARCHAR)"
    )
    c.executemany(
        "INSERT INTO comprovantes VALUES (?, ?, ?, ?, ?, NULL, NULL, ?, 'arquivo', 'PIX', ?, "
        "NULL, 1, NULL, ?, 1, NULL)",
        [(p, d, v, f, f.upper(), cc, conta, arq) for p, d, v, f, cc, arq, conta in PAGAMENTOS],
    )
    c.execute(_VISAO_PAGAMENTOS)
    c.execute(
        "CREATE TABLE solicitantes (nome VARCHAR, email VARCHAR, area VARCHAR, id_slack VARCHAR)"
    )
    c.executemany(
        "INSERT INTO solicitantes VALUES (?, ?, ?, NULL)",
        [
            ("Ana", "ana@olx.example", "TI"),
            ("Rita", "rita@olx.example", "RH"),
            ("Flavia", "flavia@olx.example", "Finanças"),
        ],
    )
    c.execute(
        "CREATE TABLE centros_custo "
        "(codigo VARCHAR, descricao VARCHAR, area_dona VARCHAR, restrito VARCHAR)"
    )
    c.executemany(
        "INSERT INTO centros_custo VALUES (?, ?, ?, ?)",
        [
            ("CC-TI-01", "Infra", "TI", ""),
            ("CC-RH-02", "Folha", "RH", "sim (RH e Finanças)"),
            ("CC-MKT-01", "Mídia", "Marketing", ""),
        ],
    )
    c.execute(
        "CREATE TABLE fornecedores "
        "(razao_social VARCHAR, documento VARCHAR, centro_custo_padrao VARCHAR)"
    )
    yield c
    c.close()


@pytest.fixture
def repo(con: duckdb.DuckDBPyConnection) -> RepositorioDuckDB:
    return RepositorioDuckDB(con)


def _estado(texto: str = "", solicitante: str | None = "ana@olx.example") -> EstadoPedido:
    pedido = Pedido(
        id_pedido="P1", canal="csv", solicitante_id=solicitante, texto=texto, data_envio=ENVIO
    )
    return EstadoPedido(pedido=pedido)


def _rodar(estado: EstadoPedido, repo: RepositorioDuckDB) -> EstadoPedido:
    """O que o executor da 5C fará: nós em ordem, parando quando houver decisão."""
    centros = {c.codigo: c for c in repo.listar_centros()}
    nomes = repo.listar_fornecedores_conhecidos()
    passos: list[Callable[[EstadoPedido], EstadoPedido]] = [
        lambda e: identificar(e, repositorio=repo),
        lambda e: extrair(e, fornecedores_conhecidos=nomes),
        verificar_info,
        lambda e: buscar(e, repositorio=repo),
        lambda e: permissao(e, centros=centros),
        ambiguidade,
        responder,
    ]
    for passo in passos:
        passo(estado)
        if estado.decisao is not None:
            break
    return estado


def _nos(estado: EstadoPedido) -> list[str]:
    return [e.no for e in estado.eventos]


# --- identificar ---------------------------------------------------------------


def test_identificar_preenche_solicitante_do_cadastro(repo: RepositorioDuckDB) -> None:
    estado = identificar(_estado(), repositorio=repo)
    assert estado.solicitante is not None and estado.solicitante.area == "TI"
    assert estado.decisao is None


@pytest.mark.parametrize("chave", [None, "ninguem@olx.example"])
def test_identificar_desconhecido_escala(chave: str | None, repo: RepositorioDuckDB) -> None:
    estado = identificar(_estado(solicitante=chave), repositorio=repo)
    assert estado.decisao is not None
    assert (estado.decisao.acao, estado.decisao.regra) == ("escalar", "solicitante_desconhecido")
    assert estado.decisao.protocolo == "" and estado.decisao.arquivo == ""
    assert "financeiro" in estado.decisao.resposta_rascunho.lower()
    assert estado.solicitante is None


# --- verificar_info ------------------------------------------------------------


def test_verificar_info_sem_chave_pede_informacao() -> None:
    estado = verificar_info(_estado("preciso do comprovante"))
    assert estado.decisao is not None
    assert (estado.decisao.acao, estado.decisao.regra) == ("pedir_informacao", politica.REGRA_6)
    assert estado.decisao.protocolo == "" and estado.decisao.arquivo == ""
    assert "protocolo, o fornecedor, a data ou o valor" in estado.decisao.resposta_rascunho


def test_verificar_info_com_chave_segue() -> None:
    estado = _estado()
    estado.campos = CamposExtraidos(valor=CampoExtraido(valor=Decimal(10), origem="regex"))
    assert verificar_info(estado).decisao is None


# --- buscar --------------------------------------------------------------------


def test_buscar_por_protocolo_ignora_os_outros_campos(repo: RepositorioDuckDB) -> None:
    estado = _estado()
    estado.campos = CamposExtraidos(
        protocolo=CampoExtraido(valor="PAG-2025-000001", origem="regex"),
        fornecedor=CampoExtraido(valor="BETA SA", origem="cadastro"),
    )
    buscar(estado, repositorio=repo)
    assert [p.protocolo for p in estado.candidatos] == ["PAG-2025-000001"]
    assert estado.decisao is None


def test_buscar_sem_protocolo_usa_fornecedor_valor_tolerancia_e_datas(
    repo: RepositorioDuckDB,
) -> None:
    estado = _estado()
    estado.campos = CamposExtraidos(
        fornecedor=CampoExtraido(valor="BETA SA", origem="cadastro"),
        valor=CampoExtraido(valor=Decimal("280.00"), origem="regex"),
    )
    estado.tolerancia_valor = Decimal("35.00")
    estado.data_inicio, estado.data_fim = date(2025, 3, 1), date(2025, 4, 30)
    buscar(estado, repositorio=repo)
    assert {p.protocolo for p in estado.candidatos} == {"PAG-2025-000002", "PAG-2025-000003"}


def test_buscar_sem_resultado_escala_pela_regra_5_sem_aproximar(repo: RepositorioDuckDB) -> None:
    estado = _estado()
    estado.campos = CamposExtraidos(
        fornecedor=CampoExtraido(valor="BETA SA", origem="cadastro"),
        valor=CampoExtraido(valor=Decimal("251.00"), origem="regex"),  # existe 250,00
    )
    buscar(estado, repositorio=repo)
    assert estado.decisao is not None
    assert (estado.decisao.acao, estado.decisao.regra) == ("escalar", politica.REGRA_5)
    assert estado.decisao.protocolo == "" and estado.decisao.arquivo == ""
    assert estado.candidatos == []


# --- permissao -----------------------------------------------------------------


def _com_candidatos(
    repo: RepositorioDuckDB, *protocolos: str, quem: str = "ana@olx.example"
) -> EstadoPedido:
    estado = identificar(_estado(solicitante=quem), repositorio=repo)
    estado.candidatos = [p for pr in protocolos for p in repo.buscar_pagamentos(protocolo=pr)]
    return estado


def _centros(repo: RepositorioDuckDB) -> dict[str, CentroCusto]:
    return {c.codigo: c for c in repo.listar_centros()}


def test_permissao_filtra_so_os_permitidos(repo: RepositorioDuckDB) -> None:
    estado = _com_candidatos(repo, "PAG-2025-000001", "PAG-2025-000004", "PAG-2025-000007")
    permissao(estado, centros=_centros(repo))
    assert [p.protocolo for p in estado.candidatos_permitidos] == ["PAG-2025-000001"]
    assert estado.decisao is None


def test_permissao_folha_bloqueia_ti_pela_regra_1(repo: RepositorioDuckDB) -> None:
    estado = _com_candidatos(repo, "PAG-2025-000004")
    permissao(estado, centros=_centros(repo))
    assert estado.decisao is not None
    assert (estado.decisao.acao, estado.decisao.regra) == ("escalar", politica.REGRA_1)
    assert estado.regra_bloqueio == politica.REGRA_1
    assert estado.candidatos_permitidos == []


def test_permissao_libera_a_area_listada_em_restrito(repo: RepositorioDuckDB) -> None:
    for quem in ("rita@olx.example", "flavia@olx.example"):  # RH e Finanças
        estado = _com_candidatos(repo, "PAG-2025-000004", quem=quem)
        permissao(estado, centros=_centros(repo))
        assert estado.decisao is None and len(estado.candidatos_permitidos) == 1


def test_permissao_outra_area_bloqueia_pela_regra_2(repo: RepositorioDuckDB) -> None:
    estado = _com_candidatos(repo, "PAG-2025-000007")
    permissao(estado, centros=_centros(repo))
    assert estado.decisao is not None and estado.decisao.regra == politica.REGRA_2
    assert estado.regra_bloqueio == politica.REGRA_2


def test_permissao_regra_1_tem_prioridade_sobre_a_2(repo: RepositorioDuckDB) -> None:
    estado = _com_candidatos(repo, "PAG-2025-000007", "PAG-2025-000004")
    permissao(estado, centros=_centros(repo))
    assert estado.decisao is not None and estado.decisao.regra == politica.REGRA_1


def test_permissao_exige_solicitante(repo: RepositorioDuckDB) -> None:
    with pytest.raises(ValueError):
        permissao(_estado(), centros=_centros(repo))


# --- ambiguidade / responder ---------------------------------------------------


def test_ambiguidade_com_dois_pagamentos_pede_data_ou_valor(repo: RepositorioDuckDB) -> None:
    estado = _com_candidatos(repo, "PAG-2025-000002", "PAG-2025-000003")
    permissao(estado, centros=_centros(repo))
    ambiguidade(estado)
    assert estado.decisao is not None
    assert (estado.decisao.acao, estado.decisao.regra) == ("pedir_informacao", politica.REGRA_3)
    assert {p.protocolo for p in estado.opcoes_ambiguas} == {"PAG-2025-000002", "PAG-2025-000003"}
    texto = estado.decisao.resposta_rascunho
    assert "12/03/2025" in texto and "R$ 250,00" in texto
    assert "01/04/2025" in texto and "R$ 300,00" in texto
    assert "PAG-" not in texto and "9012" not in texto


def test_ambiguidade_com_um_pagamento_mantem_so_ele(repo: RepositorioDuckDB) -> None:
    estado = _com_candidatos(repo, "PAG-2025-000002")
    permissao(estado, centros=_centros(repo))
    ambiguidade(estado)
    assert estado.decisao is None and len(estado.candidatos_permitidos) == 1


def test_responder_envia_o_pagamento_unico(repo: RepositorioDuckDB) -> None:
    estado = _com_candidatos(repo, "PAG-2025-000001")
    permissao(estado, centros=_centros(repo))
    ambiguidade(estado)
    responder(estado)
    assert estado.decisao is not None
    assert estado.decisao.acao == "enviar"
    assert (estado.decisao.protocolo, estado.decisao.arquivo) == ("PAG-2025-000001", "a.xml")
    assert estado.decisao.regra == politica.REGRA_ENVIO
    texto = estado.decisao.resposta_rascunho
    assert "Acme Ltda" in texto and "10/03/2025" in texto and "R$ 100,00" in texto
    assert "****-9012" in texto and CONTA not in texto


@pytest.mark.parametrize("protocolos", [(), ("PAG-2025-000002", "PAG-2025-000003")])
def test_responder_exige_exatamente_um_permitido(
    protocolos: tuple[str, ...], repo: RepositorioDuckDB
) -> None:
    estado = _com_candidatos(repo, *protocolos)
    estado.candidatos_permitidos = list(estado.candidatos)
    with pytest.raises(ValueError):
        responder(estado)


# --- encadeamento --------------------------------------------------------------

CENARIOS = [
    ("sem identificação", "PAG-2025-000001", None, "solicitante_desconhecido"),
    ("solicitante inexistente", "PAG-2025-000001", "zz@olx.example", "solicitante_desconhecido"),
    ("pedido vago", "preciso de um comprovante", "ana@olx.example", politica.REGRA_6),
    ("sem comprovante", "pagamento da Acme Ltda de R$ 999,00", "ana@olx.example", politica.REGRA_5),
    ("protocolo inexistente", "PAG-2025-999999", "ana@olx.example", politica.REGRA_5),
    ("folha para TI", "o PAG-2025-000004", "ana@olx.example", politica.REGRA_1),
    ("outra área", "o PAG-2025-000007", "ana@olx.example", politica.REGRA_2),
    (
        "vários, todos de outra área",
        "pagamentos da Rival Ltda",
        "ana@olx.example",
        politica.REGRA_1,
    ),
    ("vários permitidos", "pagamentos da Beta SA", "ana@olx.example", politica.REGRA_3),
    ("um só pelo fornecedor", "pagamento da Acme Ltda", "ana@olx.example", politica.REGRA_ENVIO),
    ("um só pelo protocolo", "o pag-2025-000001", "ana@olx.example", politica.REGRA_ENVIO),
    ("desambiguado por data", "Beta SA de 12/03/2025", "ana@olx.example", politica.REGRA_ENVIO),
    ("desambiguado por valor", "Beta SA R$ 300,00", "ana@olx.example", politica.REGRA_ENVIO),
    ("RH vê a folha", "o PAG-2025-000004", "rita@olx.example", politica.REGRA_ENVIO),
]


@pytest.mark.parametrize(("nome", "texto", "quem", "regra"), CENARIOS, ids=[c[0] for c in CENARIOS])
def test_encadeamento_decide_como_a_politica(
    nome: str, texto: str, quem: str | None, regra: str, repo: RepositorioDuckDB
) -> None:
    estado = _rodar(_estado(texto, quem), repo)
    assert estado.decisao is not None
    assert estado.decisao.regra == regra
    assert estado.uso_llm is False

    # mesma decisão que `decidir` toma com os mesmos insumos (ordem das regras no domínio)
    esperado = politica.decidir(
        estado.solicitante, estado.campos, estado.candidatos, _centros(repo)
    )
    assert (estado.decisao.acao, estado.decisao.regra) == (esperado.acao, esperado.regra)
    assert (estado.decisao.protocolo, estado.decisao.arquivo) == (
        esperado.protocolo,
        esperado.arquivo,
    )


def test_permissao_vem_antes_da_ambiguidade(repo: RepositorioDuckDB) -> None:
    """Dois pagamentos da Rival, ambos de RH: TI nunca recebe pergunta que revele a existência."""
    estado = _rodar(_estado("pagamentos da Rival Ltda"), repo)
    assert estado.decisao is not None and estado.decisao.acao == "escalar"
    assert _nos(estado) == ["identificar", "extrair", "verificar_info", "buscar", "permissao"]
    assert estado.opcoes_ambiguas == []


@pytest.mark.parametrize(
    ("texto", "quem"),
    [
        ("o PAG-2025-000004", "ana@olx.example"),
        ("pagamentos da Rival Ltda", "ana@olx.example"),
        ("o PAG-2025-000007", "ana@olx.example"),
        ("pagamento da Acme Ltda de R$ 999,00", "ana@olx.example"),
        ("preciso de um comprovante", "ana@olx.example"),
        ("pagamentos da Beta SA", "ana@olx.example"),
        ("o PAG-2025-000001", None),
    ],
)
def test_fora_de_enviar_nao_vaza_nada(
    texto: str, quem: str | None, repo: RepositorioDuckDB
) -> None:
    estado = _rodar(_estado(texto, quem), repo)
    decisao = estado.decisao
    assert decisao is not None and decisao.acao != "enviar"
    assert decisao.protocolo == "" and decisao.arquivo == ""

    proibidos = ["PAG-", ".xml", CONTA, "9012", BARRAS]
    if decisao.acao == "escalar":  # escalar nunca cita dado do pagamento
        proibidos += ["R$", "Folha", "Rival", "Acme", "Marketing", "Beta"]
    publico = decisao.motivo + "\n" + decisao.resposta_rascunho
    for item in proibidos:
        assert item not in publico, item
    assert not re.search(r"\d{5,}", publico)
    assert len([x for x in decisao.resposta_rascunho.splitlines() if x.strip()]) <= 5


def test_cada_no_registra_seu_evento(repo: RepositorioDuckDB) -> None:
    estado = _rodar(_estado("pagamento da Acme Ltda"), repo)
    assert _nos(estado) == [
        "identificar",
        "extrair",
        "verificar_info",
        "buscar",
        "permissao",
        "ambiguidade",
        "responder",
    ]
