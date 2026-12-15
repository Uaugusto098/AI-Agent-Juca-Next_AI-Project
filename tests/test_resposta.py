"""Templates de resposta e mascaramento: ≤ 5 linhas, conta mascarada, sem vazamento."""

import io
import json
import re
from datetime import date
from decimal import Decimal

import pytest
import structlog

from agente_comprovantes.auditoria import configurar_logging
from agente_comprovantes.dominio.modelos import Pagamento
from agente_comprovantes.resposta.mascaramento import (
    processador_mascaramento,
    sanitizar_texto_log,
)
from agente_comprovantes.resposta.templates import (
    formatar_data_br,
    formatar_valor_brl,
    gerar_resposta_enviar,
    gerar_resposta_escalar,
    gerar_resposta_pedir_informacao,
)

CONTA = "123456789012"
BARRAS = "03399" + "1" * 39  # 44 dígitos
SEQUENCIA_LONGA = re.compile(r"\d{5,}")


def _pagamento(**campos: object) -> Pagamento:
    base: dict[str, object] = {
        "protocolo": "PAG-2025-000123",
        "data": date(2025, 3, 15),
        "valor": Decimal("12500.50"),
        "fornecedor": "Acme Servicos Ltda",
        "favorecido_normalizado": "ACME SERVICOS LTDA",
        "centro_custo": "CC-TI-01",
        "cc_origem": "arquivo",
        "forma": "PIX",
        "conta_destino": CONTA,
        "arquivo": "lote_a.xml",
    }
    return Pagamento(**(base | campos))  # type: ignore[arg-type]


def _linhas(texto: str) -> list[str]:
    return [linha for linha in texto.splitlines() if linha.strip()]


def test_formatadores_pt_br() -> None:
    assert formatar_valor_brl(Decimal("12500.5")) == "R$ 12.500,50"
    assert formatar_valor_brl(Decimal("0.07")) == "R$ 0,07"
    assert formatar_valor_brl(Decimal("1234567.891")) == "R$ 1.234.567,89"
    assert formatar_data_br(date(2025, 3, 5)) == "05/03/2025"


def test_enviar_cita_fornecedor_data_valor_e_conta_mascarada() -> None:
    texto = gerar_resposta_enviar(_pagamento())
    assert len(_linhas(texto)) <= 5
    assert "Acme Servicos Ltda" in texto
    assert "15/03/2025" in texto
    assert "R$ 12.500,50" in texto
    assert "****-9012" in texto
    assert CONTA not in texto
    assert not SEQUENCIA_LONGA.search(texto)


def test_enviar_boleto_omite_codigo_de_barras() -> None:
    pagamento = _pagamento(forma="BOLETO", conta_destino=None, codigo_barras=BARRAS)
    texto = gerar_resposta_enviar(pagamento)
    assert len(_linhas(texto)) <= 5
    assert BARRAS not in texto
    assert not SEQUENCIA_LONGA.search(texto)
    assert "boleto" in texto.lower()
    assert "Conta de destino" not in texto


def test_enviar_omite_codigo_de_barras_mesmo_dentro_do_fornecedor() -> None:
    pagamento = _pagamento(forma="BOLETO", fornecedor=f"Acme {BARRAS}", codigo_barras=BARRAS)
    assert BARRAS not in gerar_resposta_enviar(pagamento)


def test_pedir_informacao_sem_opcoes_diz_o_que_falta() -> None:
    texto = gerar_resposta_pedir_informacao("a data ou o valor do pagamento")
    assert len(_linhas(texto)) <= 5
    assert "a data ou o valor do pagamento" in texto


def test_pedir_informacao_com_opcoes_lista_data_e_valor_sem_conta_nem_protocolo() -> None:
    opcoes = [
        _pagamento(protocolo="PAG-2025-000123", data=date(2025, 3, 15)),
        _pagamento(protocolo="PAG-2025-000124", data=date(2025, 2, 1), valor=Decimal("300")),
    ]
    texto = gerar_resposta_pedir_informacao("a data ou o valor", opcoes)
    assert len(_linhas(texto)) <= 5
    assert "01/02/2025" in texto and "R$ 300,00" in texto
    assert "15/03/2025" in texto and "R$ 12.500,50" in texto
    assert "PAG-" not in texto
    assert CONTA not in texto and "9012" not in texto


def test_pedir_informacao_com_muitas_opcoes_continua_em_5_linhas() -> None:
    opcoes = [_pagamento(protocolo=f"PAG-2025-{n:06d}", data=date(2025, 1, n)) for n in range(1, 9)]
    texto = gerar_resposta_pedir_informacao("a data ou o valor", opcoes)
    assert len(_linhas(texto)) == 5
    assert "8 pagamentos" in texto


@pytest.mark.parametrize("motivo", [None, "", "Não localizei esse pagamento."])
def test_escalar_avisa_o_financeiro_sem_vazar(motivo: str | None) -> None:
    texto = gerar_resposta_escalar(motivo)
    assert len(_linhas(texto)) <= 5
    assert "financeiro" in texto.lower()
    for proibido in ("PAG-", "R$", "****", ".xml", ".txt", ".xlsx"):
        assert proibido not in texto
    assert not re.search(r"\d", texto)


def test_escalar_sanitiza_motivo_com_digitos_sensiveis() -> None:
    texto = gerar_resposta_escalar(f"Conta {CONTA} e boleto {BARRAS}")
    assert CONTA not in texto and BARRAS not in texto
    assert not SEQUENCIA_LONGA.search(texto)


def test_sanitizar_texto_log() -> None:
    saida = sanitizar_texto_log(f"conta {CONTA}, boleto {BARRAS}, doc 99123456000190")
    assert not SEQUENCIA_LONGA.search(saida)
    assert "****-9012" in saida
    assert "[código de barras omitido]" in saida


def test_sanitizar_preserva_protocolo_data_e_valor() -> None:
    texto = "PAG-2025-000123 em 15/03/2025 por R$ 12.500,50"
    assert sanitizar_texto_log(texto) == texto


def test_processador_mascara_valores_aninhados_e_preserva_identificadores() -> None:
    evento = {
        "event": f"conta {CONTA}",
        "arquivo": "comprovantes_20250315.xml",
        "id_pedido": "PED-00012345",
        "dados": {"conta": CONTA, "lista": [f"x {CONTA}"]},
        "uso_llm": False,
    }
    saida = processador_mascaramento(None, "info", evento)
    assert "****-9012" in saida["event"]
    assert saida["arquivo"] == "comprovantes_20250315.xml"
    assert saida["id_pedido"] == "PED-00012345"
    assert saida["dados"]["conta"] == "****-9012"
    assert saida["dados"]["lista"] == ["x ****-9012"]
    assert saida["uso_llm"] is False


def test_logging_json_nao_vaza_conta_nem_codigo_de_barras() -> None:
    destino = io.StringIO()
    configurar_logging(destino)
    try:
        structlog.get_logger("teste").info("falha", detalhe=f"{CONTA} {BARRAS}", n=3)
    finally:
        structlog.reset_defaults()
    registro = json.loads(destino.getvalue())
    assert registro["event"] == "falha"
    assert registro["n"] == 3
    assert not SEQUENCIA_LONGA.search(destino.getvalue())
