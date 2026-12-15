"""Nó `extrair`: protocolo, valor, data e fornecedor, sempre sem LLM."""

from datetime import date, datetime
from decimal import Decimal

import pytest

from agente_comprovantes.agente.estado import EstadoPedido
from agente_comprovantes.agente.nos.extrair import extrair
from agente_comprovantes.dominio.modelos import Pedido

FORNECEDORES = [
    "ACME SERVICOS LTDA",
    "BETA COMERCIO SA",
    "GAMA TRANSPORTES ME",
    "ALFA",
    "DELTA CAFE LTDA",
]
# Quarta-feira. Ano diferente do atual: se algo usar `date.today()`, os testes quebram.
ENVIO = datetime(2024, 5, 15, 10, 30)


def _ler(texto: str, envio: datetime = ENVIO) -> EstadoPedido:
    pedido = Pedido(
        id_pedido="P1", canal="csv", solicitante_id="x@olx.example", texto=texto, data_envio=envio
    )
    return extrair(EstadoPedido(pedido=pedido), fornecedores_conhecidos=FORNECEDORES)


def _data(texto: str, envio: datetime = ENVIO) -> tuple[date | None, date | None]:
    estado = _ler(texto, envio)
    return estado.data_inicio, estado.data_fim


# --- protocolo ----------------------------------------------------------------


@pytest.mark.parametrize(
    "texto", ["Preciso do PAG-2025-000123, obrigado", "preciso do pag-2025-000123 por favor"]
)
def test_protocolo_maiusculo_e_minusculo(texto: str) -> None:
    campo = _ler(texto).campos.protocolo
    assert campo is not None
    assert (campo.valor, campo.origem) == ("PAG-2025-000123", "regex")


def test_protocolo_nao_vira_valor_nem_data() -> None:
    estado = _ler("comprovante PAG-2025-000123")
    assert estado.campos.valor is None and estado.campos.data is None


def test_sem_protocolo() -> None:
    assert _ler("preciso de um comprovante").campos.protocolo is None


# --- valor --------------------------------------------------------------------


@pytest.mark.parametrize(
    ("texto", "esperado"),
    [
        ("pagamento de R$ 1.250,50", "1250.50"),
        ("pagamento de r$1.250,50", "1250.50"),
        ("foram R$ 500", "500.00"),
        ("foi 15400,00", "15400.00"),
        ("foi 15.400,00", "15400.00"),
        ("foram 800 reais", "800.00"),
    ],
)
def test_valores_exatos_sem_tolerancia(texto: str, esperado: str) -> None:
    estado = _ler(texto)
    assert estado.campos.valor is not None
    assert estado.campos.valor.valor == Decimal(esperado)
    assert estado.campos.valor.origem == "regex"
    assert estado.tolerancia_valor == 0


@pytest.mark.parametrize(
    ("texto", "valor", "tolerancia"),
    [
        ("uns R$ 15,4 mil", "15400.00", "50.00"),  # meia unidade da casa de 100
        ("cerca de R$ 2 mil", "2000.00", "500.00"),  # meia unidade da casa de 1000
        ("uns 15.4k", "15400.00", "50.00"),
        ("R$ 2 mil", "2000.00", "500.00"),  # arredondado, mesmo sem "uns"
        ("aproximadamente R$ 1.000,00", "1000.00", "10.00"),  # margem de 1%
        ("por volta de R$ 800,00", "800.00", "8.00"),
        ("~R$ 500,00", "500.00", "5.00"),
    ],
)
def test_valores_aproximados_tem_tolerancia(texto: str, valor: str, tolerancia: str) -> None:
    estado = _ler(texto)
    assert estado.campos.valor is not None
    assert estado.campos.valor.valor == Decimal(valor)
    assert estado.tolerancia_valor == Decimal(tolerancia)


@pytest.mark.parametrize(
    "texto", ["pagamento de 15/03/2025", "foi no dia 15", "ano 2025", "numero 500", "sem numero"]
)
def test_numeros_sem_marcador_de_moeda_nao_viram_valor(texto: str) -> None:
    estado = _ler(texto)
    assert estado.campos.valor is None
    assert estado.tolerancia_valor == 0


# --- datas absolutas ----------------------------------------------------------


@pytest.mark.parametrize(
    ("texto", "dia"),
    [
        ("pago em 15/03/2025", date(2025, 3, 15)),
        ("pago em 15-03-2025", date(2025, 3, 15)),
        ("pago em 05/03/25", date(2025, 3, 5)),
        ("pago em 2025-03-15", date(2025, 3, 15)),
        ("pago em 15 de março de 2025", date(2025, 3, 15)),
        ("pago em 10/03", date(2024, 3, 10)),  # ano do pedido
        ("pago em 20/06", date(2023, 6, 20)),  # depois do envio: ano anterior
        ("pago em 15 de março", date(2024, 3, 15)),
        ("pago em 15 de dezembro", date(2023, 12, 15)),
        ("pago em 29/02", date(2024, 2, 29)),
    ],
)
def test_datas_absolutas_dia_unico(texto: str, dia: date) -> None:
    estado = _ler(texto)
    assert (estado.data_inicio, estado.data_fim) == (dia, dia)
    assert estado.campos.data is not None
    assert (estado.campos.data.valor, estado.campos.data.origem) == (dia, "regex")


@pytest.mark.parametrize("texto", ["março de 2025", "março/2025", "Março de 2025"])
def test_mes_e_ano_cobre_o_mes_inteiro(texto: str) -> None:
    estado = _ler(f"pagamento de {texto}")
    assert (estado.data_inicio, estado.data_fim) == (date(2025, 3, 1), date(2025, 3, 31))
    assert estado.campos.data is not None and estado.campos.data.valor == date(2025, 3, 1)


def test_fevereiro_bissexto() -> None:
    assert _data("fevereiro de 2024") == (date(2024, 2, 1), date(2024, 2, 29))


@pytest.mark.parametrize("texto", ["31/02/2025", "45/13", "32 de março"])
def test_data_invalida_e_ignorada(texto: str) -> None:
    estado = _ler(f"pago em {texto}")
    assert estado.campos.data is None and estado.data_inicio is None


def test_data_absoluta_vence_a_relativa() -> None:
    assert _data("foi ontem, ou melhor, dia 01/02/2024") == (date(2024, 2, 1), date(2024, 2, 1))


# --- datas relativas (sempre contra Pedido.data_envio) -------------------------


@pytest.mark.parametrize(
    ("texto", "inicio", "fim"),
    [
        ("hoje", date(2024, 5, 15), date(2024, 5, 15)),
        ("ontem", date(2024, 5, 14), date(2024, 5, 14)),
        ("anteontem", date(2024, 5, 13), date(2024, 5, 13)),
        ("há 3 dias", date(2024, 5, 12), date(2024, 5, 12)),
        ("há 1 dia", date(2024, 5, 14), date(2024, 5, 14)),
        ("na semana passada", date(2024, 5, 6), date(2024, 5, 12)),
        ("no mês passado", date(2024, 4, 1), date(2024, 4, 30)),
        ("este mês", date(2024, 5, 1), date(2024, 5, 31)),
    ],
)
def test_datas_relativas_usam_a_data_do_pedido(texto: str, inicio: date, fim: date) -> None:
    estado = _ler(f"o pagamento de {texto}")
    assert (estado.data_inicio, estado.data_fim) == (inicio, fim)
    assert estado.campos.data is not None and estado.campos.data.valor == inicio


def test_relativas_acompanham_a_data_do_pedido_e_nao_a_de_hoje() -> None:
    assert _data("ontem", datetime(2019, 1, 1, 9)) == (date(2018, 12, 31), date(2018, 12, 31))
    assert _data("mês passado", datetime(2019, 1, 10)) == (date(2018, 12, 1), date(2018, 12, 31))
    assert _data("semana passada", datetime(2019, 1, 2)) == (date(2018, 12, 24), date(2018, 12, 30))
    assert _data("há 3 dias", datetime(2000, 3, 2)) == (date(2000, 2, 28), date(2000, 2, 28))
    assert _data("20/06", datetime(2019, 1, 1)) == (date(2018, 6, 20), date(2018, 6, 20))


def test_anteontem_nao_e_lido_como_ontem() -> None:
    assert _data("anteontem") == (date(2024, 5, 13), date(2024, 5, 13))


def test_sem_data() -> None:
    estado = _ler("preciso do comprovante")
    assert estado.campos.data is None
    assert (estado.data_inicio, estado.data_fim) == (None, None)


# --- fornecedor ---------------------------------------------------------------


def test_fornecedor_exato_ignora_acento_caixa_e_pontuacao() -> None:
    campo = _ler("Comprovante da Acme Serviços, Ltda.").campos.fornecedor
    assert campo is not None
    assert (campo.valor, campo.origem) == ("ACME SERVICOS LTDA", "cadastro")


def test_fornecedor_exato_prefere_o_nome_mais_longo() -> None:
    campo = _ler("pagamento para gama transportes me e alfa").campos.fornecedor
    assert campo is not None and campo.valor == "GAMA TRANSPORTES ME"


def test_fornecedor_nome_curto_exige_palavra_inteira() -> None:
    assert _ler("a alfa recebeu").campos.fornecedor is not None
    assert _ler("nota da alfaia").campos.fornecedor is None
    assert _ler("alfas e betas").campos.fornecedor is None  # nome < 5 não entra no fuzzy


@pytest.mark.parametrize(
    ("texto", "esperado"),
    [
        ("comprovante da Acme Servicos Ldta", "ACME SERVICOS LTDA"),  # troca de letras
        ("comprovante da Acme Servicoss Ltda", "ACME SERVICOS LTDA"),  # letra a mais
        ("comprovante da Acme Servios Ltda", "ACME SERVICOS LTDA"),  # letra a menos
        ("pagamento para Beta Comercio S", "BETA COMERCIO SA"),  # corte no fim
    ],
)
def test_fornecedor_com_pequeno_erro_de_digitacao(texto: str, esperado: str) -> None:
    campo = _ler(texto).campos.fornecedor
    assert campo is not None and (campo.valor, campo.origem) == (esperado, "cadastro")


@pytest.mark.parametrize(
    "texto",
    [
        "preciso do comprovante do pagamento de ontem",
        "comprovante da Ferramentas Silva",
        "pagamento da empresa de servicos gerais",
        "",
    ],
)
def test_fornecedor_desconhecido_e_rejeitado(texto: str) -> None:
    assert _ler(texto).campos.fornecedor is None


def test_fornecedor_ambiguo_no_fuzzy_nao_e_escolhido() -> None:
    pedido = Pedido(
        id_pedido="P1",
        canal="csv",
        solicitante_id="x@olx.example",
        texto="pagamento da Omega Servicos Ltdc",
        data_envio=ENVIO,
    )
    estado = extrair(
        EstadoPedido(pedido=pedido),
        fornecedores_conhecidos=["OMEGA SERVICOS LTDA", "OMEGA SERVICOS LTDB"],
    )
    assert estado.campos.fornecedor is None


# --- nó como um todo ----------------------------------------------------------


def test_extrai_todos_os_campos_juntos_e_nunca_usa_llm() -> None:
    estado = _ler("Oi, preciso do PAG-2025-000123 da Beta Comercio SA, uns R$ 2 mil, de ontem")
    assert estado.campos.protocolo is not None
    assert estado.campos.fornecedor is not None
    assert estado.campos.fornecedor.valor == "BETA COMERCIO SA"
    assert estado.campos.valor is not None and estado.campos.valor.valor == Decimal("2000.00")
    assert estado.tolerancia_valor == Decimal("500.00")
    assert estado.campos.data is not None and estado.campos.data.valor == date(2024, 5, 14)
    assert estado.uso_llm is False
    assert estado.decisao is None
    assert [e.no for e in estado.eventos] == ["extrair"]
