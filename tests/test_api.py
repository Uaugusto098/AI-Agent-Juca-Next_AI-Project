"""API ponta a ponta com `TestClient`, DuckDB `:memory:` e repositório em memória."""

import re
from collections.abc import Iterator, Sequence
from datetime import date, datetime
from decimal import Decimal
from typing import Any

import duckdb
import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from agente_comprovantes.adaptadores.canal.websocket import BarramentoWebSocket, CanalWebSocket
from agente_comprovantes.adaptadores.llm.provedor_falso import ProvedorFalso
from agente_comprovantes.agente.grafo import SEQUENCIA, GrafoAgente
from agente_comprovantes.agente.sessao import GerenciadorSessoes
from agente_comprovantes.api.app import criar_app
from agente_comprovantes.api.eventos import EventoPainel, criar_ao_evento
from agente_comprovantes.aprendizado.aliases import MemoriaCasosDuckDB
from agente_comprovantes.cli import app as cli_app
from agente_comprovantes.container import montar_grafo_duckdb
from agente_comprovantes.dominio.modelos import CentroCusto, Pagamento, Solicitante
from agente_comprovantes.tratamento.normalizacao import nome_normalizado

AGORA = datetime(2023, 8, 16, 9, 0)
CONTA = "123456789012"
ANA = "ana@olx.example"
MARCOS = "marcos@olx.example"
FIN = "fin@olx.example"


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
    _pag("PAG-2025-000007", "Beta SA", date(2023, 4, 1), "250.00"),
    _pag("PAG-2025-000008", "Beta SA", date(2023, 4, 2), "300.00"),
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
            return [p for p in PAGAMENTOS if p.protocolo == protocolo]
        if not any((fornecedor, valor, data_inicio, data_fim)):
            return []
        return [
            p
            for p in PAGAMENTOS
            if (not fornecedor or p.favorecido_normalizado == nome_normalizado(fornecedor))
            and (valor is None or abs(p.valor - valor) <= tolerancia_valor)
            and (data_inicio is None or p.data >= data_inicio)
            and (data_fim is None or p.data <= data_fim)
        ]


@pytest.fixture
def cliente() -> Iterator[TestClient]:
    repo = RepositorioMemoria()
    barramento = BarramentoWebSocket()
    area = {s.email: s.area for s in SOLICITANTES}
    canal = CanalWebSocket(barramento, lambda chave: area.get(chave or "", ""))
    grafo = GrafoAgente(
        repo,
        fornecedores_conhecidos=sorted({p.favorecido_normalizado for p in PAGAMENTOS}),
        ao_evento=criar_ao_evento(barramento.publicar_sync, canal),
    )
    gerenciador = GerenciadorSessoes(
        duckdb.connect(":memory:"), grafo, repo, {c.codigo: c for c in CENTROS},
        agora=lambda: AGORA,
    )  # fmt: skip
    api = criar_app(gerenciador=gerenciador, barramento=barramento, solicitantes=SOLICITANTES)
    with TestClient(api) as c:
        yield c


def _linhas(texto: str) -> int:
    return len([x for x in texto.splitlines() if x.strip()])


def _pedido(c: TestClient, quem: str, texto: str) -> dict[str, Any]:
    r = c.post("/pedidos", json={"solicitante_id": quem, "texto": texto})
    assert r.status_code == 200, r.text
    corpo: dict[str, Any] = r.json()
    return corpo


def test_fluxo_1_pedido_completo_envia_em_uma_chamada(cliente: TestClient) -> None:
    r = _pedido(cliente, ANA, "comprovante da Acme de ontem")
    assert r["acao"] == "enviar" and r["status"] == "concluida"
    assert _linhas(r["resposta"]) <= 5
    assert "****-9012" in r["resposta"] and not re.search(r"\d{5,}", r["resposta"])


def test_fluxo_2_vago_pergunta_e_depois_envia(cliente: TestClient) -> None:
    r = _pedido(cliente, ANA, "preciso de um comprovante")
    assert r["acao"] == "pedir_informacao" and r["status"] == "aguardando"
    r2 = cliente.post(
        f"/conversas/{r['id_conversa']}/mensagens",
        json={"texto": "da Acme de ontem", "solicitante_id": ANA},
    )
    assert r2.status_code == 200 and r2.json()["acao"] == "enviar"
    assert cliente.get(f"/conversas/{r['id_conversa']}").json()["status"] == "concluida"


def test_fluxo_3_ambiguidade_opcoes_e_escolha(cliente: TestClient) -> None:
    r = _pedido(cliente, ANA, "comprovante da Beta SA")
    assert r["acao"] == "pedir_informacao" and len(r["opcoes"]) == 2
    assert all(set(o) == {"indice", "data", "valor"} for o in r["opcoes"])
    ruim = cliente.post(f"/conversas/{r['id_conversa']}/escolher", json={"indice": 9})
    assert ruim.status_code == 400
    ok = cliente.post(f"/conversas/{r['id_conversa']}/escolher", json={"indice": 0})
    assert ok.status_code == 200 and ok.json()["acao"] == "enviar"
    assert "R$ 250,00" in ok.json()["resposta"]


def test_fluxo_4_folha_do_marketing_escala_e_nao_envia(cliente: TestClient) -> None:
    r = _pedido(cliente, MARCOS, "comprovante da Folha Co")
    assert r["acao"] == "escalar"
    lista = cliente.get("/financeiro/escalados").json()
    assert [i["id_escalonamento"] for i in lista] == [r["id_escalonamento"]]
    assert lista[0]["pode_enviar"] is False
    url = f"/financeiro/escalados/{r['id_escalonamento']}/resolver"
    negado = cliente.post(
        url,
        json={"acao_financeiro": "enviar", "protocolo": "PAG-2025-000004", "resolvido_por": FIN},
    )
    assert negado.status_code == 400
    ok = cliente.post(
        url,
        json={"acao_financeiro": "encerrar", "justificativa": "sem acesso", "resolvido_por": FIN},
    )
    assert ok.status_code == 200 and ok.json()["status"] == "resolvido"
    assert cliente.get("/financeiro/escalados").json() == []
    assert len(cliente.get("/financeiro/escalados", params={"status": "resolvido"}).json()) == 1


def test_fluxo_5_websocket_entrega_eventos_em_ordem(cliente: TestClient) -> None:
    with cliente.websocket_connect("/ws/eventos") as ws:
        _pedido(cliente, ANA, "comprovante da Acme de ontem")
        eventos = [ws.receive_json() for _ in range(len(SEQUENCIA) + 1)]
    nos = [e for e in eventos if e["tipo"] == "no_grafo"]
    assert [e["no"] for e in nos] == list(SEQUENCIA)
    assert all(e["departamento"] == "TI" for e in nos[1:])
    assert nos[-1]["regra"] == "envio_permitido" and nos[-1]["uso_llm"] is False
    assert set(EventoPainel.model_fields) <= set(nos[0])
    assert eventos[-1]["tipo"] == "notificacao_solicitante"
    textos = " ".join(str(v) for e in eventos for k, v in e.items() if k != "timestamp")
    assert not re.search(r"\d{5,}", textos) and CONTA not in textos


def test_websocket_avisa_o_financeiro_do_escalado(cliente: TestClient) -> None:
    with cliente.websocket_connect("/ws/eventos") as ws:
        _pedido(cliente, MARCOS, "comprovante da Folha Co")
        tipos = [ws.receive_json()["tipo"] for _ in range(7)]  # 5 nós + 2 avisos
    assert tipos[-2:] == ["notificacao_solicitante", "escalado_financeiro"]


def test_inexistentes_viram_404_e_saude(cliente: TestClient) -> None:
    assert cliente.get("/conversas/inexistente").status_code == 404
    assert cliente.get("/financeiro/escalados/inexistente").status_code == 404
    assert cliente.post("/conversas/inexistente/escolher", json={"indice": 0}).status_code == 404
    assert cliente.get("/saude").json()["status"] == "ok"
    assert [s["email"] for s in cliente.get("/solicitantes").json()] == [ANA, MARCOS]


def test_servir_usa_0_0_0_0_por_padrao(monkeypatch: pytest.MonkeyPatch) -> None:
    chamadas: list[dict[str, Any]] = []
    monkeypatch.setattr("uvicorn.run", lambda _app, **kw: chamadas.append(kw))
    assert CliRunner().invoke(cli_app, ["servir"]).exit_code == 0
    assert chamadas == [{"host": "0.0.0.0", "port": 8000}]


# --- ciclo de aprendizado (Fase 10B) -----------------------------------------

FIN_ANA = "ana.fin@empresa.example"
PEDIDO_AZUL = "comprovante da Agência Azul"


class Aprendizado:
    def __init__(self, c: TestClient, falso: ProvedorFalso, mem: MemoriaCasosDuckDB) -> None:
        self.c, self.falso, self.mem = c, falso, mem


@pytest.fixture
def aprendizado() -> Iterator[Aprendizado]:
    repo = RepositorioMemoria()
    barramento = BarramentoWebSocket()
    area = {s.email: s.area for s in SOLICITANTES}
    canal = CanalWebSocket(barramento, lambda chave: area.get(chave or "", ""))
    con = duckdb.connect(":memory:")
    mem = MemoriaCasosDuckDB(con)
    falso = ProvedorFalso({"agencia azul": {"fornecedor": "Agência Azul"}})
    grafo = GrafoAgente(
        repo,
        fornecedores_conhecidos=sorted({p.favorecido_normalizado for p in PAGAMENTOS}),
        provedor_llm=falso,
        ao_evento=criar_ao_evento(barramento.publicar_sync, canal),
        memoria=mem,
    )
    gerenciador = GerenciadorSessoes(
        con, grafo, repo, {c.codigo: c for c in CENTROS}, agora=lambda: AGORA, memoria=mem
    )
    api = criar_app(gerenciador=gerenciador, barramento=barramento, solicitantes=SOLICITANTES)
    with TestClient(api) as c:
        yield Aprendizado(c, falso, mem)


def test_ciclo_completo_apelido_aprendido_resolve_sem_llm(aprendizado: Aprendizado) -> None:
    c, falso = aprendizado.c, aprendizado.falso

    # 1. apelido desconhecido → escalar, com copiloto para o financeiro
    r = _pedido(c, ANA, PEDIDO_AZUL)
    assert r["acao"] == "escalar" and falso.chamadas == 1
    (item,) = c.get("/financeiro/escalados").json()
    assert item["pode_enviar"] is True and item["acao_sugerida"] == "localizar_e_enviar"
    assert "AGENCIA AZUL" in item["resumo_copiloto"] and "TI" in item["resumo_copiloto"]
    assert 0 < _linhas(item["rascunho_copiloto"]) <= 5
    assert c.get("/financeiro/aliases").json() == []  # nada aprendido sem o financeiro

    # 2. financeiro resolve e confirma o apelido
    url = f"/financeiro/escalados/{item['id_escalonamento']}/resolver"
    ok = c.post(
        url,
        json={
            "acao_financeiro": "enviar",
            "protocolo": "PAG-2025-000001",
            "resolvido_por": FIN_ANA,
            "alias_aprendido": "Agência Azul",
        },
    )
    assert ok.status_code == 200, ok.text
    conversa = c.get(f"/conversas/{r['id_conversa']}").json()
    assert conversa["acao"] == "enviar" and conversa["solicitante_id"] == ANA
    assert "****-9012" in conversa["resposta"]
    (alias,) = c.get("/financeiro/aliases").json()
    assert alias["alias_normalizado"] == "AGENCIA AZUL"
    assert alias["fornecedor"] == "ACME LTDA" and alias["confirmado_por"] == FIN_ANA
    caso = aprendizado.mem.buscar_caso(r["id_pedido"])
    assert caso is not None and caso.protocolo == "PAG-2025-000001"

    # 3. novo pedido com o apelido: enviar em 1 turno, sem LLM
    with c.websocket_connect("/ws/eventos") as ws:
        r2 = _pedido(c, ANA, PEDIDO_AZUL)
        eventos = [ws.receive_json() for _ in range(len(SEQUENCIA) + 1)]
    assert r2["acao"] == "enviar" and r2["status"] == "concluida"
    assert falso.chamadas == 1
    nos = [e for e in eventos if e["tipo"] == "no_grafo"]
    assert nos[-1]["uso_llm"] is False


def test_escalado_sem_permissao_nao_envia_nem_aprende(aprendizado: Aprendizado) -> None:
    c = aprendizado.c
    r = _pedido(c, MARCOS, "comprovante da Folha Co")
    assert r["acao"] == "escalar"
    (item,) = c.get("/financeiro/escalados").json()
    assert item["pode_enviar"] is False and item["acao_sugerida"] == "encerrar_sem_envio"
    assert _linhas(item["rascunho_copiloto"]) <= 5
    for texto in (item["resumo_copiloto"], item["rascunho_copiloto"]):
        assert "PAG-" not in texto and "Folha Co" not in texto and "9000" not in texto
        assert CONTA not in texto and not re.search(r"\d{5,}", texto)
    assert "não é permitido" in item["resumo_copiloto"]

    url = f"/financeiro/escalados/{item['id_escalonamento']}/resolver"
    negado = c.post(
        url,
        json={
            "acao_financeiro": "enviar",
            "protocolo": "PAG-2025-000004",
            "resolvido_por": FIN_ANA,
            "alias_aprendido": "Folha",
        },
    )
    assert negado.status_code == 400
    assert c.get("/financeiro/aliases").json() == []
    assert aprendizado.mem.buscar_caso(r["id_pedido"]) is None

    ok = c.post(url, json={"acao_financeiro": "encerrar", "resolvido_por": FIN_ANA})
    assert ok.status_code == 200
    caso = aprendizado.mem.buscar_caso(r["id_pedido"])
    assert caso is not None and caso.acao == "escalar" and caso.protocolo == ""
    assert c.get("/financeiro/aliases").json() == []  # encerrar nunca grava alias


def test_alias_em_branco_e_conversa_nao_gravam(aprendizado: Aprendizado) -> None:
    c = aprendizado.c
    r = _pedido(c, ANA, PEDIDO_AZUL)
    assert aprendizado.mem.buscar_caso(r["id_pedido"]) is None  # chat nunca grava
    (item,) = c.get("/financeiro/escalados").json()
    ok = c.post(
        f"/financeiro/escalados/{item['id_escalonamento']}/resolver",
        json={
            "acao_financeiro": "enviar",
            "protocolo": "PAG-2025-000001",
            "resolvido_por": FIN_ANA,
            "alias_aprendido": "   ",
        },
    )
    assert ok.status_code == 200
    assert c.get("/financeiro/aliases").json() == []


def test_api_sem_memoria_lista_aliases_vazio(cliente: TestClient) -> None:
    assert cliente.get("/financeiro/aliases").json() == []


def test_container_isola_memoria_por_padrao(monkeypatch: pytest.MonkeyPatch) -> None:
    class RepoContainer(RepositorioMemoria):
        def listar_fornecedores_conhecidos(self) -> list[str]:
            return ["ACME LTDA"]

    monkeypatch.setattr(
        "agente_comprovantes.container.RepositorioDuckDB", lambda _con: RepoContainer()
    )
    con = duckdb.connect(":memory:")
    assert montar_grafo_duckdb(con, com_auditoria=False).memoria is None
    assert isinstance(
        montar_grafo_duckdb(con, com_auditoria=False, com_memoria=True).memoria,
        MemoriaCasosDuckDB,
    )
