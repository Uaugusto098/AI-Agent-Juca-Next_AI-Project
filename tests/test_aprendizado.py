"""Aprendizado sem retreino (aliases/casos) e copiloto financeiro."""

import re
from datetime import date, datetime
from decimal import Decimal

import duckdb
import pytest

from agente_comprovantes.adaptadores.llm.provedor_falso import ProvedorFalso
from agente_comprovantes.agente.copiloto import analisar_escalonamento
from agente_comprovantes.agente.estado import EstadoPedido
from agente_comprovantes.agente.inedito import REGRA_INEDITO
from agente_comprovantes.agente.nos.extrair import extrair
from agente_comprovantes.aprendizado.aliases import MemoriaCasosDuckDB
from agente_comprovantes.dominio.modelos import (
    CampoExtraido,
    CamposExtraidos,
    CentroCusto,
    Decisao,
    Pagamento,
    Pedido,
    Solicitante,
)
from agente_comprovantes.dominio.politica import REGRA_1, REGRA_2, REGRA_5, REGRA_SOLICITANTE
from agente_comprovantes.dominio.portas import MemoriaCasos

AGORA = datetime(2025, 3, 20, 10, 0)
VAZIOS = ["", "   ", "\t"]


@pytest.fixture
def mem() -> MemoriaCasosDuckDB:
    return MemoriaCasosDuckDB(duckdb.connect(":memory:"), agora=lambda: AGORA)


def _pedido(id_pedido: str = "PED-1") -> Pedido:
    return Pedido(
        id_pedido=id_pedido,
        canal="slack",
        solicitante_id="ana@olx.example",
        texto="preciso do comprovante",
        data_envio=AGORA,
    )


def _estado(regra: str, *, solicitante: bool = True, campos: bool = False) -> EstadoPedido:
    extras = (
        CamposExtraidos(
            protocolo=CampoExtraido(valor="PAG-2025-000123", origem="regex"),
            fornecedor=CampoExtraido(valor="AGENCIA AZUL", origem="alias"),
            valor=CampoExtraido(valor=Decimal("1234.56"), origem="regex"),
            data=CampoExtraido(valor=date(2025, 3, 10), origem="regex"),
        )
        if campos
        else CamposExtraidos()
    )
    return EstadoPedido(
        pedido=_pedido(),
        solicitante=Solicitante(nome="Ana", email="ana@olx.example", area="Marketing")
        if solicitante
        else None,
        campos=extras,
        decisao=Decisao(acao="escalar", motivo="Valor 98765432100 da conta", regra=regra),
    )


# --- porta e anti-memory-poisoning -----------------------------------------


def test_cumpre_a_porta(mem: MemoriaCasosDuckDB) -> None:
    assert isinstance(mem, MemoriaCasos)


@pytest.mark.parametrize("vazio", VAZIOS)
def test_registrar_alias_exige_confirmacao(mem: MemoriaCasosDuckDB, vazio: str) -> None:
    with pytest.raises(ValueError):
        mem.registrar_alias("agencia azul", "AGENCIA AZUL LTDA", confirmado_por=vazio)
    assert mem.listar_aliases() == []


@pytest.mark.parametrize("vazio", VAZIOS)
def test_registrar_caso_exige_confirmacao(mem: MemoriaCasosDuckDB, vazio: str) -> None:
    decisao = Decisao(acao="escalar", motivo="m", regra=REGRA_5)
    with pytest.raises(ValueError):
        mem.registrar_caso(_pedido(), decisao, confirmado_por=vazio)
    assert mem.buscar_caso("PED-1") is None


@pytest.mark.parametrize("alias,fornecedor", [("", "X"), ("  ", "X"), ("a", ""), ("a", " ")])
def test_registrar_alias_exige_alias_e_fornecedor(
    mem: MemoriaCasosDuckDB, alias: str, fornecedor: str
) -> None:
    with pytest.raises(ValueError):
        mem.registrar_alias(alias, fornecedor, confirmado_por="fin@olx.example")


# --- aliases -----------------------------------------------------------------


def test_alias_caixa_e_acento(mem: MemoriaCasosDuckDB) -> None:
    mem.registrar_alias("Agência Azul", "Agencia Azul Ltda", confirmado_por="fin@olx.example")
    assert mem.buscar_alias("agencia azul") == "AGENCIA AZUL LTDA"
    assert mem.buscar_alias("Pagamento da AGÊNCIA   azul de ontem") == "AGENCIA AZUL LTDA"
    (item,) = mem.listar_aliases()
    assert item.alias_normalizado == "AGENCIA AZUL"
    assert item.alias_original == "Agência Azul"
    assert item.confirmado_por == "fin@olx.example"
    assert item.criado_em == AGORA


def test_alias_mais_longo_vence(mem: MemoriaCasosDuckDB) -> None:
    mem.registrar_alias("azul", "CURTO", confirmado_por="fin")
    mem.registrar_alias("agencia azul", "LONGO", confirmado_por="fin")
    assert mem.buscar_alias("comprovante da agencia azul") == "LONGO"
    assert mem.buscar_alias("só a azul") == "CURTO"


def test_alias_sem_falso_positivo_em_substring(mem: MemoriaCasosDuckDB) -> None:
    mem.registrar_alias("azul", "CURTO", confirmado_por="fin")
    assert mem.buscar_alias("compramos azulejo") is None
    assert mem.buscar_alias("nada a ver") is None
    assert mem.buscar_alias("") is None


def test_alias_reaprendido_substitui(mem: MemoriaCasosDuckDB) -> None:
    mem.registrar_alias("azul", "A", confirmado_por="fin")
    mem.registrar_alias("AZUL", "B", confirmado_por="fin2")
    assert mem.buscar_alias("azul") == "B"
    assert len(mem.listar_aliases()) == 1


# --- casos -------------------------------------------------------------------


def test_caso_preserva_campos_enviar(mem: MemoriaCasosDuckDB) -> None:
    decisao = Decisao(
        acao="enviar",
        protocolo="PAG-2025-000123",
        arquivo="comprovantes_20250315.xml",
        motivo="ok",
        regra="envio_permitido",
        resposta_rascunho="Olá!\nSegue.",
    )
    mem.registrar_caso(_pedido(), decisao, confirmado_por="fin@olx.example")
    assert mem.buscar_caso("PED-1") == decisao


def test_caso_preserva_campos_escalar(mem: MemoriaCasosDuckDB) -> None:
    decisao = Decisao(acao="escalar", motivo="sem comprovante", regra=REGRA_5)
    mem.registrar_caso(_pedido("PED-2"), decisao, confirmado_por="fin")
    assert mem.buscar_caso("PED-2") == decisao
    assert mem.buscar_caso("PED-X") is None


# --- copiloto ----------------------------------------------------------------


def _linhas(texto: str) -> list[str]:
    return [x for x in texto.splitlines() if x.strip()]


CENTROS = {
    "CC-RH-02": CentroCusto(
        codigo="CC-RH-02", descricao="Folha", area_dona="RH", restrito="sim (RH e Finanças)"
    ),
    "CC-TI-01": CentroCusto(codigo="CC-TI-01", descricao="Infra", area_dona="TI"),
}
CODIGOS_CRUS = re.compile(r"regra_\d|solicitante_desconhecido|caso_inedito|aliases_aprendidos")


def _pagamento(centro: str) -> Pagamento:
    return Pagamento(
        protocolo="PAG-2025-000999",
        data=date(2025, 3, 10),
        valor=Decimal("9876.54"),
        fornecedor="Folha Co",
        favorecido_normalizado="FOLHA CO",
        centro_custo=centro,
        cc_origem="arquivo",
        forma="PIX",
        conta_destino="123456789012",
        arquivo="secreto.xml",
    )


def _estado_com_pagamento(regra: str, centro: str) -> EstadoPedido:
    estado = _estado(regra, campos=True)
    estado.candidatos = [_pagamento(centro)]
    return estado


def _sem_vazamento(texto: str) -> None:
    for proibido in (
        "PAG-",
        "9.876",
        "9876",
        "R$",
        "Folha Co",
        "FOLHA CO",
        "secreto",
        "AGENCIA AZUL",
    ):
        assert proibido not in texto
    assert not re.search(r"\d{5,}", texto)


def test_copiloto_bloqueado_por_folha() -> None:
    analise = analisar_escalonamento(
        _estado_com_pagamento(REGRA_1, "CC-RH-02"), pode_enviar=False, centros=CENTROS
    )
    assert analise.acao_sugerida == "encerrar_sem_envio"
    assert len(_linhas(analise.rascunho_resposta)) <= 5
    assert "área Marketing" in analise.resumo
    assert "folha de pagamento" in analise.resumo and "RH e Finanças" in analise.resumo
    for texto in (analise.resumo, analise.rascunho_resposta, analise.motivo_estruturado):
        _sem_vazamento(texto)
    for texto in (analise.resumo, analise.rascunho_resposta):
        assert not CODIGOS_CRUS.search(texto)
    assert not re.search(r"(?i)folha|protocolo|conta|restrit", analise.rascunho_resposta)


def test_copiloto_outra_area_cita_dona_so_no_resumo() -> None:
    analise = analisar_escalonamento(
        _estado_com_pagamento(REGRA_2, "CC-TI-01"), pode_enviar=False, centros=CENTROS
    )
    assert "pertence a outra área (TI)" in analise.resumo
    assert "não pode ser enviado para Marketing" in analise.resumo
    assert "TI" not in analise.rascunho_resposta.replace("TIME", "")
    for texto in (analise.resumo, analise.rascunho_resposta):
        _sem_vazamento(texto)
        assert not CODIGOS_CRUS.search(texto)


def test_copiloto_rascunho_bloqueado_identico_para_folha_e_outra_area() -> None:
    """Se o texto variasse, o solicitante descobriria se o pagamento é de folha ou de outra área."""
    folha = analisar_escalonamento(
        _estado_com_pagamento(REGRA_1, "CC-RH-02"), pode_enviar=False, centros=CENTROS
    )
    outra = analisar_escalonamento(
        _estado_com_pagamento(REGRA_2, "CC-TI-01"), pode_enviar=False, centros=CENTROS
    )
    assert folha.rascunho_resposta == outra.rascunho_resposta


@pytest.mark.parametrize("regra", [REGRA_1, REGRA_2])
def test_copiloto_bloqueado_sem_centros_continua_natural(regra: str) -> None:
    analise = analisar_escalonamento(_estado(regra, campos=True), pode_enviar=False)
    assert analise.acao_sugerida == "encerrar_sem_envio"
    assert "Marketing" in analise.resumo and "{" not in analise.resumo
    assert not CODIGOS_CRUS.search(analise.resumo + analise.rascunho_resposta)
    _sem_vazamento(analise.resumo + analise.rascunho_resposta)


def test_copiloto_solicitante_desconhecido() -> None:
    analise = analisar_escalonamento(
        _estado(REGRA_SOLICITANTE, solicitante=False), pode_enviar=False, centros=CENTROS
    )
    assert analise.acao_sugerida == "encerrar_sem_envio"
    assert "não foi identificado no cadastro oficial" in analise.resumo
    assert len(_linhas(analise.rascunho_resposta)) <= 5
    assert not CODIGOS_CRUS.search(analise.resumo + analise.rascunho_resposta)


def test_copiloto_nao_encontrado() -> None:
    analise = analisar_escalonamento(
        _estado(REGRA_5, campos=True), pode_enviar=True, centros=CENTROS
    )
    assert analise.acao_sugerida == "localizar_e_enviar"
    assert "área Marketing" in analise.resumo
    assert "Nenhum comprovante foi localizado" in analise.resumo
    for esperado in ("AGENCIA AZUL", "PAG-2025-000123", "10/03/2025", "R$ 1.234,56"):
        assert esperado in analise.resumo
    assert "revalidada" in analise.resumo and "apelido" in analise.resumo
    assert not CODIGOS_CRUS.search(analise.resumo + analise.rascunho_resposta)
    assert 0 < len(_linhas(analise.rascunho_resposta)) <= 5
    assert "Ainda não localizamos" in analise.rascunho_resposta
    sem_protocolo = re.sub(r"PAG-\d{4}-\d{6}", "", analise.resumo + analise.motivo_estruturado)
    assert not re.search(r"\d{5,}", sem_protocolo)


def test_copiloto_inedito_sem_campos() -> None:
    analise = analisar_escalonamento(_estado(REGRA_INEDITO), pode_enviar=True)
    assert analise.acao_sugerida == "localizar_e_enviar"
    assert "não informado" in analise.resumo
    assert "fugiu do roteiro automático" in analise.resumo
    assert not CODIGOS_CRUS.search(analise.resumo + analise.rascunho_resposta)
    assert 0 < len(_linhas(analise.rascunho_resposta)) <= 5


def test_copiloto_regra_desconhecida_nao_imprime_codigo() -> None:
    analise = analisar_escalonamento(_estado("regra_9_inventada"), pode_enviar=True)
    assert "regra_9" not in analise.resumo and "não mapeado" in analise.resumo


# --- integração com o nó `extrair` -------------------------------------------


def _estado_texto(texto: str) -> EstadoPedido:
    return EstadoPedido(pedido=_pedido().model_copy(update={"texto": texto}))


def test_extrair_resolve_alias_por_codigo_sem_llm(mem: MemoriaCasosDuckDB) -> None:
    mem.registrar_alias("Agência Azul", "Acme Ltda", confirmado_por="fin@olx.example")
    falso = ProvedorFalso()
    estado = extrair(
        _estado_texto("comprovante da agencia azul"),
        fornecedores_conhecidos=["ACME LTDA"],
        provedor_llm=falso,
        memoria=mem,
    )
    assert estado.campos.fornecedor == CampoExtraido(valor="ACME LTDA", origem="alias")
    assert estado.uso_llm is False
    assert falso.chamadas == 0


def test_extrair_cadastro_vence_alias(mem: MemoriaCasosDuckDB) -> None:
    mem.registrar_alias("azul", "OUTRO", confirmado_por="fin")
    estado = extrair(
        _estado_texto("comprovante da Acme Ltda, aquela azul"),
        fornecedores_conhecidos=["ACME LTDA"],
        memoria=mem,
    )
    assert estado.campos.fornecedor == CampoExtraido(valor="ACME LTDA", origem="cadastro")


def test_extrair_sem_memoria_ignora_aliases() -> None:
    estado = extrair(
        _estado_texto("comprovante da agencia azul"), fornecedores_conhecidos=["ACME LTDA"]
    )
    assert estado.campos.fornecedor is None
