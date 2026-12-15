"""Contratos do domínio: modelos, invariantes de Decisao, portas e pureza."""

import ast
import inspect
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Protocol

import pytest
from pydantic import ValidationError

from agente_comprovantes.dominio import modelos, portas
from agente_comprovantes.dominio.modelos import (
    CampoExtraido,
    CamposExtraidos,
    CentroCusto,
    Decisao,
    Pagamento,
)


def _pagamento(**extra: Any) -> Pagamento:
    base: dict[str, Any] = {
        "protocolo": "PAG-2026-000123",
        "data": date(2026, 10, 5),
        "valor": Decimal("1500.00"),
        "fornecedor": "Alfa Serviços Ltda",
        "favorecido_normalizado": "ALFA SERVICOS LTDA",
        "documento": "99123456000100",
        "tipo_documento": "CNPJ",
        "centro_custo": "CC-MKT-01",
        "cc_origem": "arquivo",
        "arquivo": "Controle de pagamentos v19.xlsx",
    }
    base.update(extra)
    return Pagamento(**base)


# --- Pagamento --------------------------------------------------------------


def test_pagamento_cnpj_valido() -> None:
    p = _pagamento()
    assert p.tipo_documento == "CNPJ"
    assert p.via == 1


def test_pagamento_cpf_valido() -> None:
    p = _pagamento(documento="12345678901", tipo_documento="CPF")
    assert p.tipo_documento == "CPF"


def test_pagamento_sem_documento_exige_tipo_nulo() -> None:
    assert _pagamento(documento=None, tipo_documento=None).documento is None
    with pytest.raises(ValidationError):
        _pagamento(documento=None, tipo_documento="CNPJ")


def test_pagamento_rejeita_tipo_incoerente_com_documento() -> None:
    with pytest.raises(ValidationError):
        _pagamento(documento="99123456000100", tipo_documento="CPF")
    with pytest.raises(ValidationError):
        _pagamento(documento="12345678901", tipo_documento="CNPJ")
    with pytest.raises(ValidationError):
        _pagamento(documento="99123456000100", tipo_documento=None)


@pytest.mark.parametrize(
    "campo",
    [{"protocolo": "PAG-26-1"}, {"valor": Decimal("0")}, {"centro_custo": "RH"}],
)
def test_pagamento_rejeita_campos_invalidos(campo: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        _pagamento(**campo)


def test_pagamento_e_imutavel() -> None:
    with pytest.raises(ValidationError):
        _pagamento().valor = Decimal("1")  # type: ignore[misc]


# --- CamposExtraidos --------------------------------------------------------


def test_campos_extraidos_todos_opcionais() -> None:
    assert CamposExtraidos().fornecedor is None


def test_campos_extraidos_guardam_origem() -> None:
    campos = CamposExtraidos(
        fornecedor=CampoExtraido[str](valor="Alfa", origem="alias"),
        valor=CampoExtraido[Decimal](valor=Decimal("10.50"), origem="regex"),
        data=CampoExtraido[date](valor=date(2026, 10, 5), origem="llm"),
        protocolo=CampoExtraido[str](valor="PAG-2026-000123", origem="cadastro"),
    )
    assert campos.fornecedor is not None and campos.fornecedor.origem == "alias"
    assert campos.valor is not None and campos.valor.origem == "regex"
    assert campos.data is not None and campos.data.origem == "llm"
    assert campos.protocolo is not None and campos.protocolo.origem == "cadastro"


def test_campos_extraidos_rejeita_origem_invalida() -> None:
    with pytest.raises(ValidationError):
        CamposExtraidos.model_validate({"valor": {"valor": "10", "origem": "chute"}})


# --- Decisao ----------------------------------------------------------------


def test_decisao_enviar_exige_protocolo_e_arquivo() -> None:
    ok = Decisao(
        acao="enviar", protocolo="PAG-2026-000123", arquivo="a.xlsx", motivo="m", regra="r"
    )
    assert ok.protocolo
    with pytest.raises(ValidationError):
        Decisao(acao="enviar", motivo="m", regra="r")
    with pytest.raises(ValidationError):
        Decisao(acao="enviar", protocolo="PAG-2026-000123", motivo="m", regra="r")
    with pytest.raises(ValidationError):
        Decisao(acao="enviar", arquivo="a.xlsx", motivo="m", regra="r")


@pytest.mark.parametrize("acao", ["escalar", "pedir_informacao"])
def test_decisao_fora_de_enviar_rejeita_protocolo_ou_arquivo(acao: str) -> None:
    vazio = Decisao(acao=acao, motivo="m", regra="r")  # type: ignore[arg-type]
    assert vazio.protocolo == "" and vazio.arquivo == ""
    for extra in ({"protocolo": "PAG-2026-000123"}, {"arquivo": "a.xlsx"}):
        with pytest.raises(ValidationError):
            Decisao(acao=acao, motivo="m", regra="r", **extra)  # type: ignore[arg-type]


def test_decisao_limita_resposta_a_5_linhas() -> None:
    cinco = "\n".join(f"linha {i}" for i in range(5))
    assert Decisao(acao="escalar", motivo="m", regra="r", resposta_rascunho=cinco)
    with pytest.raises(ValidationError):
        Decisao(acao="escalar", motivo="m", regra="r", resposta_rascunho=cinco + "\nsexta")


def test_decisao_rejeita_acao_desconhecida() -> None:
    with pytest.raises(ValidationError):
        Decisao.model_validate({"acao": "aprovar", "motivo": "m", "regra": "r"})


# --- CentroCusto.restrito ---------------------------------------------------


@pytest.mark.parametrize(
    ("restrito", "esperado"),
    [
        ("sim (RH e Finanças)", True),
        ("Sim (Jurídico)", True),
        ("sim", True),
        ("não", False),
        ("", False),
    ],
)
def test_e_restrito_le_so_a_coluna_restrito(restrito: str, esperado: bool) -> None:
    centro = CentroCusto(codigo="CC-XYZ-99", descricao="d", area_dona="Qualquer", restrito=restrito)
    assert centro.e_restrito is esperado


# --- Portas -----------------------------------------------------------------


def test_portas_sao_exatamente_quatro() -> None:
    protocolos = {
        nome
        for nome, obj in vars(portas).items()
        if inspect.isclass(obj) and issubclass(obj, Protocol) and obj is not Protocol
    }
    assert protocolos == {
        "ProvedorLLM",
        "RepositorioComprovantes",
        "MemoriaCasos",
        "CanalNotificacao",
    }


class _LLMFalso:
    def extrair(self, texto: str, data_envio: datetime) -> Any:
        return None


class _CanalFalso:
    def responder_solicitante(self, pedido: Any, decisao: Any) -> None: ...

    def enfileirar_financeiro(self, pedido: Any, decisao: Any) -> None: ...


def test_portas_runtime_checkable() -> None:
    assert isinstance(_LLMFalso(), portas.ProvedorLLM)
    assert isinstance(_CanalFalso(), portas.CanalNotificacao)
    assert not isinstance(object(), portas.ProvedorLLM)
    assert not isinstance(_LLMFalso(), portas.CanalNotificacao)


# --- Pureza do domínio ------------------------------------------------------

_PROIBIDOS = {
    "duckdb",
    "fastapi",
    "typer",
    "uvicorn",
    "anthropic",
    "openai",
    "google",
    "langchain",
    "llama_index",
}


@pytest.mark.parametrize("modulo", [modelos, portas])
def test_dominio_nao_importa_infraestrutura(modulo: Any) -> None:
    arvore = ast.parse(Path(modulo.__file__).read_text(encoding="utf-8"))
    importados: set[str] = set()
    for no in ast.walk(arvore):
        if isinstance(no, ast.Import):
            importados.update(a.name.split(".")[0] for a in no.names)
        elif isinstance(no, ast.ImportFrom) and no.module:
            importados.add(no.module.split(".")[0])
    assert not importados & _PROIBIDOS
