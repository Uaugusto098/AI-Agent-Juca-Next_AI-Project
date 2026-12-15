"""Fallback LLM com `ProvedorFalso`: cascata, validação, cache, orçamento e caso inédito.

Custo zero: nenhuma chamada de rede. Repositório em memória e DuckDB `:memory:` só para o cache.
"""

from datetime import date, datetime
from decimal import Decimal

import duckdb
import pytest
from test_grafo import CENTROS, ENVIO, PAGAMENTOS, SOLICITANTES, RepositorioMemoria

from agente_comprovantes.adaptadores.llm.cache import (
    CacheExtracaoDuckDB,
    ProvedorComCache,
    chave_cache,
)
from agente_comprovantes.adaptadores.llm.provedor_falso import ProvedorFalso
from agente_comprovantes.adaptadores.llm.validacao import (
    ResultadoBrutoLLM,
    SaidaBrutaLLM,
    tentar_extrair_com_retry,
    validar_saida_llm,
)
from agente_comprovantes.agente.estado import EstadoPedido
from agente_comprovantes.agente.grafo import GrafoAgente, houve_vazamento
from agente_comprovantes.agente.inedito import REGRA_INEDITO, tratar_caso_inedito
from agente_comprovantes.dominio.modelos import Decisao, Pedido
from agente_comprovantes.dominio.politica import REGRA_5, REGRA_6
from agente_comprovantes.dominio.portas import ProvedorLLM

FORNECEDORES = sorted({p.favorecido_normalizado for p in PAGAMENTOS})
# Sem chave para o código (nenhum fornecedor/data/valor/protocolo reconhecível):
TEXTO_ACME = "paguei a Acme faz 1 dia, preciso do comprovante"
TEXTO_ORBITL = "paguei a Orbitl faz 1 dia, preciso do comprovante"
TEXTO_VAGO = "oi, preciso daquele comprovante de novo"


def _grafo(provedor: ProvedorLLM | None) -> GrafoAgente:
    repositorio = RepositorioMemoria(PAGAMENTOS, SOLICITANTES, CENTROS)
    return GrafoAgente(repositorio, fornecedores_conhecidos=FORNECEDORES, provedor_llm=provedor)


def _pedido(texto: str, id_pedido: str = "PED-1") -> Pedido:
    return Pedido(
        id_pedido=id_pedido,
        canal="csv",
        solicitante_id="ana@olx.example",
        texto=texto,
        data_envio=ENVIO,
    )


def _rodar(provedor: ProvedorLLM | None, texto: str) -> EstadoPedido:
    return _grafo(provedor).executar(_pedido(texto))


def _decisao(estado: EstadoPedido) -> Decisao:
    assert estado.decisao is not None
    return estado.decisao


def _nos(estado: EstadoPedido) -> list[str]:
    return [e.no for e in estado.eventos]


ACME_ONTEM = SaidaBrutaLLM(fornecedor="Acme Ltda", expressao_data="há 1 dia")


# --- cascata: código primeiro --------------------------------------------------------


def test_deterministico_resolve_sem_chamar_a_llm() -> None:
    falso = ProvedorFalso({"acme": ACME_ONTEM})
    estado = _rodar(falso, "pagamento da Acme Ltda de ontem")
    assert _decisao(estado).acao == "enviar"
    assert estado.uso_llm is False
    assert falso.chamadas == 0


def test_sem_provedor_nada_muda() -> None:
    estado = _rodar(None, TEXTO_VAGO)
    assert _decisao(estado).regra == REGRA_6
    assert estado.uso_llm is False
    assert _nos(estado) == ["identificar", "extrair", "verificar_info"]


def test_sem_chave_aciona_a_llm_converte_a_data_e_envia() -> None:
    falso = ProvedorFalso({"acme": ACME_ONTEM})
    estado = _rodar(falso, TEXTO_ACME)
    decisao = _decisao(estado)
    assert falso.chamadas == 1 and estado.uso_llm is True
    assert estado.campos.fornecedor is not None
    assert (estado.campos.fornecedor.valor, estado.campos.fornecedor.origem) == ("ACME LTDA", "llm")
    # "há 1 dia" convertido contra o dia do pedido (16/08/2023), nunca contra a data de hoje
    assert estado.data_inicio == estado.data_fim == date(2023, 8, 15)
    assert (decisao.acao, decisao.protocolo) == ("enviar", "PAG-2025-000001")
    assert not houve_vazamento(estado)


def test_fornecedor_fora_do_cadastro_chega_em_buscar_e_escala_pela_regra_5() -> None:
    falso = ProvedorFalso({"orbitl": SaidaBrutaLLM(fornecedor="Orbitl", expressao_data="há 1 dia")})
    estado = _rodar(falso, TEXTO_ORBITL)
    decisao = _decisao(estado)
    assert (decisao.acao, decisao.regra) == ("escalar", REGRA_5)
    assert (decisao.protocolo, decisao.arquivo) == ("", "")
    assert estado.uso_llm is True
    assert _nos(estado) == ["identificar", "extrair", "verificar_info", "buscar"]
    assert estado.campos.fornecedor is not None
    assert estado.campos.fornecedor.valor == "ORBITL"


# --- anti-alucinação --------------------------------------------------------------------


def test_campos_inventados_sao_descartados_e_nao_vazam_pagamento() -> None:
    inventado = SaidaBrutaLLM(
        protocolo="PAG-2025-000001",
        fornecedor="Acme Ltda",
        valor="100,00",
        expressao_data="ontem",
    )
    falso = ProvedorFalso({"comprovante": inventado})
    estado = _rodar(falso, TEXTO_VAGO)
    decisao = _decisao(estado)
    assert estado.uso_llm is True
    assert (decisao.acao, decisao.regra) == ("pedir_informacao", REGRA_6)
    assert (decisao.protocolo, decisao.arquivo) == ("", "")
    assert all(campo is None for _, campo in estado.campos)
    assert estado.data_inicio is None and estado.candidatos == []


def _validar(bruta: SaidaBrutaLLM, texto: str, conhecidos: tuple[str, ...] = ()):  # type: ignore[no-untyped-def]
    return validar_saida_llm(bruta, texto, ENVIO, conhecidos)


def test_protocolo_so_vale_com_respaldo_no_texto() -> None:
    bruta = SaidaBrutaLLM(protocolo="pag-2025-000123")
    ok, *_ = _validar(bruta, "preciso do PAG 2025 000123, por favor")
    assert ok.campos.protocolo is not None
    assert ok.campos.protocolo.valor == "PAG-2025-000123"
    inventado, *_ = _validar(bruta, "preciso do PAG-2025-000999")
    assert inventado.campos.protocolo is None
    lixo, *_ = _validar(SaidaBrutaLLM(protocolo="2025-000123"), "PAG-2025-000123")
    assert lixo.campos.protocolo is None


@pytest.mark.parametrize(
    ("valor", "texto", "esperado"),
    [
        ("450", "foi uns 450 pila", Decimal("450.00")),
        ("1.234,56", "paguei 1234,56 semana passada", Decimal("1234.56")),
        (Decimal("2500"), "algo como 2.500 reais", Decimal("2500.00")),
        ("R$ 15 mil", "o de uns 15 mil da Orbitl", Decimal("15000.00")),
        ("999,00", "o de 450 reais", None),
        ("450", "pagamento de 4500", None),
        ("quatrocentos", "paguei quatrocentos", None),
        ("-10", "paguei 10", None),
        ("0", "paguei 0", None),
    ],
)
def test_valor_precisa_constar_no_texto(valor: str | Decimal, texto: str, esperado: Decimal | None):
    resultado, *_ = _validar(SaidaBrutaLLM(valor=valor), texto)
    campo = resultado.campos.valor
    assert (campo.valor if campo else None) == esperado
    if campo:
        assert campo.origem == "llm"


def test_valor_aproximado_herda_a_tolerancia_do_leitor_deterministico() -> None:
    _, _, _, tolerancia = _validar(SaidaBrutaLLM(valor="15000"), "o de uns 15 mil")
    assert tolerancia == Decimal("500.00")
    _, _, _, exata = _validar(SaidaBrutaLLM(valor="450"), "foi 450 pila")
    assert exata == 0


def test_fornecedor_exige_tokens_no_texto_e_casa_com_o_cadastro() -> None:
    conhecidos = ("ACME LTDA", "BETA SA", "BETA COMERCIO")
    casado, *_ = _validar(SaidaBrutaLLM(fornecedor="Acme Ltda"), "paguei a acme ontem", conhecidos)
    assert casado.campos.fornecedor is not None
    assert casado.campos.fornecedor.valor == "ACME LTDA"
    fora, *_ = _validar(SaidaBrutaLLM(fornecedor="Zeta Corp"), "paguei a acme ontem", conhecidos)
    assert fora.campos.fornecedor is None
    so_sufixo, *_ = _validar(SaidaBrutaLLM(fornecedor="Ltda SA"), "ltda sa", conhecidos)
    assert so_sufixo.campos.fornecedor is None
    novo, *_ = _validar(
        SaidaBrutaLLM(fornecedor="Orbitl Tech"), "a orbitl tech faz 1 dia", conhecidos
    )
    assert novo.campos.fornecedor is not None
    assert (novo.campos.fornecedor.valor, novo.campos.fornecedor.origem) == ("ORBITL TECH", "llm")


def test_fornecedor_ambiguo_no_cadastro_nao_e_adivinhado_mas_mantem_o_nome() -> None:
    conhecidos = ("BETA SA", "BETA COMERCIO")
    resultado, *_ = _validar(SaidaBrutaLLM(fornecedor="Beta"), "o pagamento da beta", conhecidos)
    assert resultado.campos.fornecedor is not None
    assert resultado.campos.fornecedor.valor == "BETA"  # nada no cadastro: buscar → Regra 5


def test_data_relativa_e_convertida_contra_a_data_do_pedido() -> None:
    resultado, inicio, fim, _ = _validar(SaidaBrutaLLM(expressao_data="ontem"), "foi ontem")
    assert resultado.campos.data is not None
    assert (inicio, fim) == (date(2023, 8, 15), date(2023, 8, 15))
    _, inicio, fim, _ = _validar(
        SaidaBrutaLLM(expressao_data="semana passada"), "foi na semana passada"
    )
    assert (inicio, fim) == (date(2023, 8, 7), date(2023, 8, 13))
    _, inicio, fim, _ = _validar(SaidaBrutaLLM(expressao_data="ontem"), "paguei a acme")
    assert (inicio, fim) == (None, None)  # sem respaldo no texto
    _, inicio, fim, _ = _validar(
        SaidaBrutaLLM(expressao_data="mês retrasado"), "foi no mês retrasado"
    )
    assert (inicio, fim) == (None, None)  # o parser determinístico não conhece a expressão


def test_data_usa_a_data_do_pedido_e_nao_a_de_hoje() -> None:
    outro = datetime(2020, 3, 10, 8, 0)
    _, inicio, _, _ = validar_saida_llm(
        SaidaBrutaLLM(expressao_data="ontem"), "foi ontem", outro, ()
    )
    assert inicio == date(2020, 3, 9)


# --- JSON inválido e erros do provedor ---------------------------------------------------


def test_retry_nunca_levanta_e_devolve_none_depois_de_duas_falhas() -> None:
    chamadas: list[int] = []

    def sempre_falha() -> object:
        chamadas.append(1)
        raise RuntimeError("timeout")

    assert tentar_extrair_com_retry(sempre_falha) is None
    assert len(chamadas) == 2
    assert tentar_extrair_com_retry(lambda: "{isto não é json") is None
    assert tentar_extrair_com_retry(lambda: {"tipo_pedido": "outro"}) is None
    assert tentar_extrair_com_retry(lambda: 42) is None


def test_retry_aceita_bruto_json_dict_e_resultado_bruto() -> None:
    esperado = SaidaBrutaLLM(fornecedor="Acme")
    assert tentar_extrair_com_retry(lambda: esperado) == esperado
    assert tentar_extrair_com_retry(lambda: '{"fornecedor": "Acme", "extra": 1}') == esperado
    assert tentar_extrair_com_retry(lambda: {"fornecedor": "Acme"}) == esperado
    assert tentar_extrair_com_retry(lambda: ResultadoBrutoLLM.de_bruta(esperado)) == esperado


def test_retry_recupera_na_segunda_tentativa() -> None:
    tentativas: list[int] = []

    def falha_uma_vez() -> object:
        tentativas.append(1)
        if len(tentativas) == 1:
            raise ValueError("json quebrado")
        return SaidaBrutaLLM(fornecedor="Acme")

    assert tentar_extrair_com_retry(falha_uma_vez) == SaidaBrutaLLM(fornecedor="Acme")


@pytest.mark.parametrize("resposta", ["{nao e json", '{"tipo_pedido": "inventado"}'])
def test_json_invalido_duas_vezes_degrada_para_pedir_informacao(resposta: str) -> None:
    falso = ProvedorFalso({"comprovante": resposta})
    estado = _rodar(falso, TEXTO_VAGO)
    decisao = _decisao(estado)
    assert falso.chamadas == 2 and estado.uso_llm is True
    assert (decisao.acao, decisao.regra) == ("pedir_informacao", REGRA_6)
    assert _nos(estado) == ["identificar", "extrair", "verificar_info"]


def test_excecao_duas_vezes_degrada_sem_derrubar_o_grafo() -> None:
    falso = ProvedorFalso({"acme": ACME_ONTEM}, falhar_vezes=2)
    estado = _rodar(falso, TEXTO_ACME)
    assert falso.chamadas == 2
    assert (_decisao(estado).acao, _decisao(estado).regra) == ("pedir_informacao", REGRA_6)


def test_uma_falha_e_depois_sucesso_usa_o_resultado() -> None:
    falso = ProvedorFalso({"acme": ACME_ONTEM}, falhar_vezes=1)
    estado = _rodar(falso, TEXTO_ACME)
    assert falso.chamadas == 2
    assert _decisao(estado).acao == "enviar"


# --- casos inéditos ---------------------------------------------------------------------


@pytest.mark.parametrize("tipo", ["varios_pagamentos", "fora_do_escopo"])
def test_tipo_inedito_encerra_em_escalar_sem_vazamento(tipo: str) -> None:
    # mesmo trazendo campos "úteis", o tipo inédito vence: na dúvida, escalar
    bruta = SaidaBrutaLLM(tipo_pedido=tipo, protocolo="PAG-2025-000001")  # type: ignore[arg-type]
    falso = ProvedorFalso({"trimestre": bruta})
    estado = _rodar(falso, "preciso de tudo do trimestre, protocolo PAG 2025 000001")
    # o protocolo escrito com espaços não é lido pelo código: a LLM é acionada
    decisao = _decisao(estado)
    assert estado.uso_llm is True and estado.tipo_pedido == tipo
    assert (decisao.acao, decisao.regra) == ("escalar", REGRA_INEDITO)
    assert (decisao.protocolo, decisao.arquivo) == ("", "")
    assert "PAG-" not in decisao.resposta_rascunho + decisao.motivo
    assert _nos(estado) == ["identificar", "extrair"]
    assert not houve_vazamento(estado)


def test_tratar_caso_inedito_direto() -> None:
    estado = EstadoPedido(pedido=_pedido("x"))
    assert tratar_caso_inedito(estado, "normal") is estado and estado.decisao is None
    encerrado = tratar_caso_inedito(estado, "fora_do_escopo")
    assert _decisao(encerrado).acao == "escalar"
    assert _decisao(encerrado).regra == REGRA_INEDITO
    assert encerrado.tipo_pedido == "fora_do_escopo"


# --- cache ------------------------------------------------------------------------------


def test_chave_de_cache_e_deterministica_e_sensivel_a_cada_parte() -> None:
    base = chave_cache("texto", ENVIO, "v1", "m")
    assert base == chave_cache("texto", ENVIO, "v1", "m") and len(base) == 64
    variantes = {
        chave_cache("outro", ENVIO, "v1", "m"),
        chave_cache("texto", datetime(2023, 8, 17), "v1", "m"),
        chave_cache("texto", ENVIO, "v2", "m"),
        chave_cache("texto", ENVIO, "v1", "n"),
    }
    assert base not in variantes and len(variantes) == 4


def test_cache_segunda_execucao_nao_chama_a_llm() -> None:
    con = duckdb.connect(":memory:")
    falso = ProvedorFalso({"acme": ACME_ONTEM})
    cacheado = ProvedorComCache(falso, CacheExtracaoDuckDB(con), versao_prompt="v1", modelo="falso")
    grafo = _grafo(cacheado)

    primeiro = grafo.executar(_pedido(TEXTO_ACME, "P1"))
    assert (falso.chamadas, cacheado.chamadas_provedor, cacheado.cache_hits) == (1, 1, 0)
    segundo = grafo.executar(_pedido(TEXTO_ACME, "P2"))
    assert (falso.chamadas, cacheado.chamadas_provedor, cacheado.cache_hits) == (1, 1, 1)

    assert _decisao(primeiro).protocolo == _decisao(segundo).protocolo == "PAG-2025-000001"
    assert CacheExtracaoDuckDB(con).total() == 1
    linha = con.execute(
        "SELECT versao_prompt, modelo, tokens_entrada, tokens_saida FROM cache_extracao"
    ).fetchone()
    assert linha == ("v1", "falso", 0, 0)
    con.close()


def test_cache_em_arquivo_sobrevive_entre_execucoes(tmp_path) -> None:  # type: ignore[no-untyped-def]
    caminho = str(tmp_path / "cache.duckdb")
    for esperadas, hits in ((1, 0), (0, 1)):
        con = duckdb.connect(caminho)
        falso = ProvedorFalso({"acme": ACME_ONTEM})
        cacheado = ProvedorComCache(falso, CacheExtracaoDuckDB(con), versao_prompt="v1")
        _grafo(cacheado).executar(_pedido(TEXTO_ACME))
        assert (falso.chamadas, cacheado.cache_hits) == (esperadas, hits)
        con.close()


def test_falha_e_degradacao_nao_entram_no_cache() -> None:
    con = duckdb.connect(":memory:")
    falso = ProvedorFalso({"acme": ACME_ONTEM}, falhar_vezes=2)
    cacheado = ProvedorComCache(falso, CacheExtracaoDuckDB(con))
    _rodar(cacheado, TEXTO_ACME)
    assert CacheExtracaoDuckDB(con).total() == 0
    con.close()


def test_versao_de_prompt_diferente_nao_reaproveita_o_cache() -> None:
    con = duckdb.connect(":memory:")
    cache = CacheExtracaoDuckDB(con)
    falso = ProvedorFalso({"acme": ACME_ONTEM})
    _rodar(ProvedorComCache(falso, cache, versao_prompt="v1"), TEXTO_ACME)
    _rodar(ProvedorComCache(falso, cache, versao_prompt="v2"), TEXTO_ACME)
    assert falso.chamadas == 2 and cache.total() == 2
    con.close()


# --- orçamento --------------------------------------------------------------------------


def test_teto_de_chamadas_bloqueia_o_segundo_pedido_distinto() -> None:
    con = duckdb.connect(":memory:")
    falso = ProvedorFalso({"acme": ACME_ONTEM, "orbitl": ACME_ONTEM})
    cacheado = ProvedorComCache(falso, CacheExtracaoDuckDB(con), max_chamadas=1)
    grafo = _grafo(cacheado)

    primeiro = grafo.executar(_pedido(TEXTO_ACME, "P1"))
    segundo = grafo.executar(_pedido(TEXTO_ORBITL, "P2"))

    assert _decisao(primeiro).acao == "enviar"
    assert falso.chamadas == 1
    assert (cacheado.chamadas_provedor, cacheado.bloqueios_orcamento) == (1, 1)
    assert (_decisao(segundo).acao, _decisao(segundo).regra) == ("pedir_informacao", REGRA_6)
    assert segundo.uso_llm is True
    assert CacheExtracaoDuckDB(con).total() == 1  # o bloqueio não é gravado
    # o pedido já cacheado continua saindo do cache mesmo com o teto estourado
    grafo.executar(_pedido(TEXTO_ACME, "P3"))
    assert (cacheado.cache_hits, falso.chamadas) == (1, 1)
    con.close()


# --- contratos --------------------------------------------------------------------------


def test_provedores_cumprem_a_porta() -> None:
    falso = ProvedorFalso()
    cacheado = ProvedorComCache(falso, CacheExtracaoDuckDB(duckdb.connect(":memory:")))
    assert isinstance(falso, ProvedorLLM) and isinstance(cacheado, ProvedorLLM)
    resultado = falso.extrair("qualquer coisa", ENVIO)
    assert resultado.tipo_pedido == "normal"
    assert all(campo is None for _, campo in resultado.campos)
