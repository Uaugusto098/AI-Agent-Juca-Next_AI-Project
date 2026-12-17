"""Sessão multi-turno e escalonamento, com DuckDB `:memory:` e repositório em memória."""

import re
from collections.abc import Sequence
from datetime import date, datetime
from decimal import Decimal

import duckdb
import pytest

from agente_comprovantes.agente.estado import EstadoPedido, EventoNo
from agente_comprovantes.agente.grafo import SEQUENCIA, GrafoAgente
from agente_comprovantes.agente.sessao import GerenciadorSessoes, ResumoConversa
from agente_comprovantes.dominio.modelos import CentroCusto, Pagamento, Pedido, Solicitante
from agente_comprovantes.tratamento.normalizacao import nome_normalizado

AGORA = datetime(2023, 8, 16, 9, 0)
CONTA = "123456789012"
ANA = "ana@olx.example"  # TI
MARCOS = "marcos@olx.example"  # Marketing


def _pag(
    protocolo: str, fornecedor: str, dia: date, valor: str, centro: str = "CC-TI-01"
) -> Pagamento:
    return Pagamento(
        protocolo=protocolo,
        data=dia,
        valor=Decimal(valor),
        fornecedor=fornecedor,
        favorecido_normalizado=nome_normalizado(fornecedor),
        centro_custo=centro,
        cc_origem="arquivo",
        forma="PIX",
        conta_destino=CONTA,
        arquivo=f"{protocolo}.xml",
    )


PAGAMENTOS = [
    _pag("PAG-2025-000001", "Acme Ltda", date(2023, 8, 15), "100.00"),
    _pag("PAG-2025-000004", "Folha Co", date(2023, 8, 1), "9000.00", "CC-RH-02"),
    _pag("PAG-2025-000005", "Rival Ltda", date(2023, 3, 1), "700.00", "CC-MKT-01"),
    _pag("PAG-2025-000007", "Beta SA", date(2023, 4, 1), "250.00"),
    _pag("PAG-2025-000008", "Beta SA", date(2023, 4, 2), "300.00"),
    _pag("PAG-2025-000011", "Delta Ltda", date(2023, 5, 5), "60.00"),
]
CENTROS = [
    CentroCusto(codigo="CC-TI-01", descricao="Infra", area_dona="TI"),
    CentroCusto(codigo="CC-MKT-01", descricao="Midia", area_dona="Marketing"),
    CentroCusto(
        codigo="CC-RH-02", descricao="Folha", area_dona="RH", restrito="sim (RH e Finanças)"
    ),
]
SOLICITANTES = [
    Solicitante(nome="Ana", email=ANA, area="TI"),
    Solicitante(nome="Marcos", email=MARCOS, area="Marketing"),
]


class RepositorioMemoria:
    def __init__(self, pagamentos: Sequence[Pagamento]) -> None:
        self._pagamentos = list(pagamentos)

    def obter_solicitante(self, chave: str) -> Solicitante | None:
        achados = [s for s in SOLICITANTES if s.chave == chave.strip().lower()]
        return achados[0] if len(achados) == 1 else None

    def listar_centros(self) -> Sequence[CentroCusto]:
        return CENTROS

    def buscar_pagamentos(
        self,
        *,
        protocolo: str | None = None,
        fornecedor: str | None = None,
        valor: Decimal | None = None,
        tolerancia_valor: Decimal = Decimal(0),
        data_inicio: date | None = None,
        data_fim: date | None = None,
    ) -> Sequence[Pagamento]:
        if protocolo:
            return [p for p in self._pagamentos if p.protocolo == protocolo]
        if not any((fornecedor, valor, data_inicio, data_fim)):
            return []
        return [
            p
            for p in self._pagamentos
            if (not fornecedor or p.favorecido_normalizado == nome_normalizado(fornecedor))
            and (valor is None or abs(p.valor - valor) <= tolerancia_valor)
            and (data_inicio is None or p.data >= data_inicio)
            and (data_fim is None or p.data <= data_fim)
        ]


def _montar(
    eventos: list[str] | None = None,
) -> tuple[GerenciadorSessoes, GrafoAgente, duckdb.DuckDBPyConnection]:
    repo = RepositorioMemoria(PAGAMENTOS)
    nomes = sorted({p.favorecido_normalizado for p in PAGAMENTOS})

    def coletar(_estado: EstadoPedido, evento: EventoNo) -> None:
        if eventos is not None:
            eventos.append(evento.no)

    grafo = GrafoAgente(repo, fornecedores_conhecidos=nomes, ao_evento=coletar)
    con = duckdb.connect(":memory:")
    centros = {c.codigo: c for c in CENTROS}
    return GerenciadorSessoes(con, grafo, repo, centros, agora=lambda: AGORA), grafo, con


def _linhas(texto: str) -> int:
    return len([x for x in texto.splitlines() if x.strip()])


def _sem_conta_longa(texto: str) -> None:
    assert not re.search(r"\d{5,}", texto)
    assert "****-9012" in texto or "Conta" not in texto


def test_pedido_completo_envia_em_um_turno() -> None:
    sessoes, _, _ = _montar()
    r = sessoes.iniciar_conversa(ANA, "Preciso do comprovante da Acme de ontem")
    assert r.status == "concluida" and r.acao == "enviar"
    assert _linhas(r.resposta) <= 5
    _sem_conta_longa(r.resposta)
    assert r.opcoes == [] and r.id_escalonamento is None


def test_pedido_vago_pergunta_e_depois_envia() -> None:
    sessoes, _, _ = _montar()
    r = sessoes.iniciar_conversa(ANA, "Preciso de um comprovante")
    assert r.status == "aguardando" and r.acao == "pedir_informacao"
    with pytest.raises(ValueError):
        sessoes.responder_mensagem(r.id_conversa, "Acme", solicitante_id=MARCOS)
    r2 = sessoes.responder_mensagem(r.id_conversa, "da Acme de ontem", solicitante_id=ANA)
    assert r2.status == "concluida" and r2.acao == "enviar"
    assert [m.papel for m in r2.mensagens] == ["usuario", "agente", "usuario", "agente"]
    with pytest.raises(ValueError):  # já concluída
        sessoes.responder_mensagem(r.id_conversa, "outra coisa")


def test_ambiguidade_opcoes_e_escolha() -> None:
    sessoes, _, _ = _montar()
    r = sessoes.iniciar_conversa(ANA, "comprovante da Beta SA")
    assert r.status == "aguardando" and len(r.opcoes) == 2
    for opcao in r.opcoes:
        assert set(opcao.model_dump()) == {"indice", "data", "valor"}
    assert [o.valor for o in r.opcoes] == [Decimal("250.00"), Decimal("300.00")]
    for ruim in (-1, 2):
        with pytest.raises(ValueError):
            sessoes.escolher_opcao(r.id_conversa, ruim)
    r2 = sessoes.escolher_opcao(r.id_conversa, 1, solicitante_id=ANA)
    assert r2.status == "concluida" and r2.acao == "enviar"
    assert "R$ 300,00" in r2.resposta and _linhas(r2.resposta) <= 5
    _sem_conta_longa(r2.resposta)


def test_folha_do_marketing_escala_e_nao_pode_ser_enviada() -> None:
    sessoes, _, _ = _montar()
    r = sessoes.iniciar_conversa(MARCOS, "comprovante da Folha Co")
    assert r.status == "escalada" and r.acao == "escalar" and r.id_escalonamento
    abertos = sessoes.listar_escalados()
    assert [i.id_escalonamento for i in abertos] == [r.id_escalonamento]
    assert abertos[0].pode_enviar is False and abertos[0].area == "Marketing"
    with pytest.raises(ValueError):
        sessoes.resolver_escalado(
            r.id_escalonamento, acao_financeiro="enviar", protocolo="PAG-2025-000004",
            resolvido_por="fin@olx.example",
        )  # fmt: skip
    assert sessoes.obter_escalado(r.id_escalonamento).status == "aberto"  # type: ignore[union-attr]
    item = sessoes.resolver_escalado(
        r.id_escalonamento, acao_financeiro="encerrar", justificativa="sem acesso",
        resolvido_por="fin@olx.example",
    )  # fmt: skip
    assert item.status == "resolvido" and item.justificativa == "sem acesso"
    final = sessoes.obter_conversa(r.id_conversa)
    assert final is not None and final.status == "concluida"
    assert final.solicitante_id == MARCOS and final.mensagens[-1].papel == "agente"
    assert "PAG-" not in final.resposta and "9.000" not in final.resposta
    assert _linhas(final.resposta) <= 5
    assert sessoes.listar_escalados() == []
    with pytest.raises(ValueError):  # já resolvido
        sessoes.resolver_escalado(
            r.id_escalonamento, acao_financeiro="encerrar", resolvido_por="fin@olx.example"
        )


def test_nao_encontrado_financeiro_envia_com_politica_reexecutada() -> None:
    sessoes, _, _ = _montar()
    ids = [
        sessoes.iniciar_conversa(ANA, "comprovante do dia 10/01/2023").id_escalonamento
        for _ in range(4)
    ]
    assert all(ids) and all(i.pode_enviar for i in sessoes.listar_escalados())
    fin = "fin@olx.example"
    for protocolo in ("PAG-2025-000005", "PAG-2025-000004", "PAG-2025-999999"):  # MKT, folha, nada
        with pytest.raises(ValueError):
            sessoes.resolver_escalado(
                ids[0] or "", acao_financeiro="enviar", protocolo=protocolo, resolvido_por=fin
            )
    with pytest.raises(ValueError):  # sem protocolo
        sessoes.resolver_escalado(ids[0] or "", acao_financeiro="enviar", resolvido_por=fin)
    assert sessoes.obter_escalado(ids[0] or "").status == "aberto"  # type: ignore[union-attr]
    item = sessoes.resolver_escalado(
        ids[0] or "", acao_financeiro="enviar", protocolo="PAG-2025-000011", resolvido_por=fin
    )
    assert item.status == "resolvido" and item.protocolo == "PAG-2025-000011"
    conversa = sessoes.obter_conversa(item.id_conversa)
    assert conversa is not None and conversa.status == "concluida" and conversa.acao == "enviar"
    assert conversa.solicitante_id == ANA and _linhas(conversa.resposta) <= 5
    assert "Delta" in conversa.resposta
    _sem_conta_longa(conversa.resposta)


def test_ao_evento_recebe_nos_na_ordem() -> None:
    eventos: list[str] = []
    sessoes, _, _ = _montar(eventos)
    sessoes.iniciar_conversa(ANA, "comprovante da Acme de ontem")
    assert eventos == list(SEQUENCIA)

    eventos.clear()
    r = sessoes.iniciar_conversa(ANA, "preciso de um comprovante")
    assert eventos == ["identificar", "extrair", "verificar_info"]
    eventos.clear()
    sessoes.responder_mensagem(r.id_conversa, "da Acme de ontem")
    assert eventos == ["extrair", *SEQUENCIA[2:]]


def test_extrair_campos_mesclam_e_preservam() -> None:
    _, grafo, _ = _montar()
    estado = grafo.executar(
        Pedido(
            id_pedido="P1", canal="csv", solicitante_id=ANA, texto="comprovante da Beta SA",
            data_envio=AGORA,
        )
    )  # fmt: skip
    estado.decisao = None
    grafo.extrair_campos_mensagem(estado, "foi no dia 02/04/2023")
    assert estado.campos.fornecedor is not None and estado.campos.fornecedor.valor == "BETA SA"
    assert estado.campos.data is not None and estado.campos.data.valor == date(2023, 4, 2)
    assert estado.data_inicio == date(2023, 4, 2)
    with pytest.raises(ValueError):
        grafo.executar_a_partir_de(estado.model_copy(update={"decisao": None}), "nada")
    estado.decisao = grafo.executar(estado.pedido).decisao
    with pytest.raises(ValueError):
        grafo.executar_a_partir_de(estado, "verificar_info")


def test_estado_persistido_e_retomado_por_nova_instancia() -> None:
    sessoes, grafo, con = _montar()
    r = sessoes.iniciar_conversa(ANA, "comprovante da Beta SA")
    outra = GerenciadorSessoes(
        con, grafo, RepositorioMemoria(PAGAMENTOS), {c.codigo: c for c in CENTROS},
        agora=lambda: AGORA,
    )  # fmt: skip
    assert isinstance(outra.obter_conversa(r.id_conversa), ResumoConversa)
    assert outra.obter_conversa("CONV-inexistente") is None
    assert outra.escolher_opcao(r.id_conversa, 0).acao == "enviar"


# --- Subfase 13A: justificativa interna, mensagem ao solicitante e teto de opções ----------

FIN13 = "fin@olx.example"


def _montar_com(pagamentos: Sequence[Pagamento]) -> GerenciadorSessoes:
    repo = RepositorioMemoria(pagamentos)
    nomes = sorted({p.favorecido_normalizado for p in pagamentos})
    grafo = GrafoAgente(repo, fornecedores_conhecidos=nomes)
    return GerenciadorSessoes(
        duckdb.connect(":memory:"), grafo, repo, {c.codigo: c for c in CENTROS},
        agora=lambda: AGORA,
    )  # fmt: skip


def test_opcoes_limitadas_a_cinco_e_indice_mapeia_a_lista_exposta() -> None:
    gama = [
        _pag(f"PAG-2025-0002{i:02d}", "Gama SA", date(2023, 3, 1 + i), f"{100 + i}.00")
        for i in reversed(range(7))
    ]
    sessoes = _montar_com(gama)
    r = sessoes.iniciar_conversa(ANA, "comprovante da Gama SA")
    assert r.status == "aguardando" and r.acao == "pedir_informacao"
    assert [o.indice for o in r.opcoes] == [0, 1, 2, 3, 4]
    assert [o.valor for o in r.opcoes] == [Decimal(f"{100 + i}.00") for i in range(5)]
    assert all(set(o.model_dump()) == {"indice", "data", "valor"} for o in r.opcoes)
    assert _linhas(r.resposta) <= 5 and "PAG-" not in r.resposta
    with pytest.raises(ValueError):  # a 6ª opção não é clicável
        sessoes.escolher_opcao(r.id_conversa, 5)
    r2 = sessoes.escolher_opcao(r.id_conversa, 4, solicitante_id=ANA)
    assert r2.acao == "enviar" and "R$ 104,00" in r2.resposta


def _escalado_nao_encontrado(sessoes: GerenciadorSessoes) -> str:
    r = sessoes.iniciar_conversa(ANA, "comprovante do dia 10/01/2023")
    assert r.id_escalonamento
    return r.id_escalonamento


def test_mensagem_ao_solicitante_em_enviar_mantem_so_o_protocolo_autorizado() -> None:
    sessoes, _, _ = _montar()
    id_esc = _escalado_nao_encontrado(sessoes)
    item = sessoes.resolver_escalado(
        id_esc, acao_financeiro="enviar", protocolo="PAG-2025-000011",
        justificativa="legado ignorado", justificativa_interna="auditoria XPTO",
        mensagem_solicitante=(
            f"Olá! Segue o PAG-2025-000011 (e não o PAG-2025-000001).\nConta {CONTA}."
        ),
        resolvido_por=FIN13,
    )  # fmt: skip
    assert item.justificativa == "auditoria XPTO"
    conversa = sessoes.obter_conversa(item.id_conversa)
    assert conversa is not None and conversa.acao == "enviar"
    assert "PAG-2025-000011" in conversa.resposta
    assert "PAG-2025-000001" not in conversa.resposta and CONTA not in conversa.resposta
    assert "****-9012" in conversa.resposta and _linhas(conversa.resposta) <= 5
    textos = " ".join(m.texto for m in conversa.mensagens)
    assert "auditoria XPTO" not in textos and "legado ignorado" not in textos


def test_justificativa_legada_vale_sem_interna_e_interna_prevalece() -> None:
    sessoes, _, _ = _montar()
    a, b = _escalado_nao_encontrado(sessoes), _escalado_nao_encontrado(sessoes)
    legado = sessoes.resolver_escalado(
        a, acao_financeiro="encerrar", justificativa="motivo legado", resolvido_por=FIN13
    )
    novo = sessoes.resolver_escalado(
        b, acao_financeiro="encerrar", justificativa="motivo legado",
        justificativa_interna="motivo novo", resolvido_por=FIN13,
    )  # fmt: skip
    assert legado.justificativa == "motivo legado" and novo.justificativa == "motivo novo"


def test_mensagem_vazia_ou_omissa_mantem_o_texto_padrao() -> None:
    sessoes, _, _ = _montar()
    a, b = _escalado_nao_encontrado(sessoes), _escalado_nao_encontrado(sessoes)
    for id_esc, mensagem in ((a, None), (b, "   ")):
        item = sessoes.resolver_escalado(
            id_esc, acao_financeiro="encerrar", mensagem_solicitante=mensagem,
            resolvido_por=FIN13,
        )  # fmt: skip
        conversa = sessoes.obter_conversa(item.id_conversa)
        assert conversa is not None and "não poderá enviar" in conversa.resposta


def test_mensagem_em_caso_bloqueado_nao_vaza_protocolo_valor_conta_nem_interna() -> None:
    sessoes, _, _ = _montar()
    r = sessoes.iniciar_conversa(MARCOS, "comprovante da Folha Co")
    assert r.id_escalonamento
    barras = "23790123456789012345678901234567890123456789012"
    item = sessoes.resolver_escalado(
        r.id_escalonamento, acao_financeiro="encerrar",
        justificativa_interna="folha confirmada pelo RH",
        mensagem_solicitante=(
            f"Olá! O PAG-2025-000004 de R$ 9.000,00 existe.\nConta {CONTA}\nBoleto {barras}"
        ),
        resolvido_por=FIN13,
    )  # fmt: skip
    conversa = sessoes.obter_conversa(item.id_conversa)
    assert conversa is not None
    assert "PAG-" not in conversa.resposta and "9.000" not in conversa.resposta
    assert not re.search(r"\d{5,}", conversa.resposta) and _linhas(conversa.resposta) <= 5
    textos = " ".join(m.texto for m in conversa.mensagens)
    assert "folha confirmada pelo RH" not in textos
    assert item.justificativa == "folha confirmada pelo RH"


def test_mensagem_com_mais_de_cinco_linhas_e_recusada_sem_resolver() -> None:
    sessoes, _, _ = _montar()
    id_esc = _escalado_nao_encontrado(sessoes)
    with pytest.raises(ValueError):
        sessoes.resolver_escalado(
            id_esc, acao_financeiro="encerrar", mensagem_solicitante="a\nb\nc\nd\ne\nf",
            resolvido_por=FIN13,
        )  # fmt: skip
    assert sessoes.obter_escalado(id_esc).status == "aberto"  # type: ignore[union-attr]


# --- Subfase 13B: cortesia conversacional --------------------------------------------------


@pytest.mark.parametrize(
    "texto",
    [
        "obrigado", "Obrigada!", "valeu", "Muito obrigado", "obrigado pela resposta",
        "Resolvido", "ok, obrigado", "agradeço", "Agradeço a ajuda!", "vlw, tchau",
    ],
)  # fmt: skip
def test_cortesia_conclui_sem_grafo_sem_escalonamento(texto: str) -> None:
    eventos: list[str] = []
    sessoes, _, _ = _montar(eventos)
    r = sessoes.iniciar_conversa(ANA, texto)
    assert r.status == "concluida" and r.acao is None and r.regra == "cortesia"
    assert r.id_escalonamento is None and r.opcoes == []
    assert r.resposta == "Por nada! Se precisar de outro comprovante, é só chamar."
    assert [m.papel for m in r.mensagens] == ["usuario", "agente"]
    assert eventos == []  # o grafo (e portanto a LLM) nem rodou
    assert sessoes.listar_escalados(None) == []
    assert sessoes.obter_conversa(r.id_conversa) == r


@pytest.mark.parametrize(
    "texto",
    [
        "obrigado, preciso do comprovante da Acme",
        "obrigado pelo comprovante",
        "obrigado pelo PAG-2025-000001",
        "obrigado, foi dia 10/03",
        "valeu, R$ 100,00",
        "ok",
        "não resolvido",
        "preciso de um comprovante",
    ],
)
def test_nao_e_cortesia_segue_para_o_grafo(texto: str) -> None:
    eventos: list[str] = []
    sessoes, _, _ = _montar(eventos)
    r = sessoes.iniciar_conversa(ANA, texto)
    assert r.regra != "cortesia" and r.acao is not None
    assert eventos[:1] == ["identificar"]
