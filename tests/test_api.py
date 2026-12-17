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
from agente_comprovantes.adaptadores.repositorio.duckdb import RepositorioDuckDB
from agente_comprovantes.agente.grafo import SEQUENCIA, GrafoAgente
from agente_comprovantes.agente.sessao import GerenciadorSessoes
from agente_comprovantes.api.app import criar_app
from agente_comprovantes.api.eventos import EventoPainel, criar_ao_evento
from agente_comprovantes.aprendizado.aliases import MemoriaCasosDuckDB
from agente_comprovantes.cli import app as cli_app
from agente_comprovantes.container import montar_grafo_duckdb
from agente_comprovantes.dominio.modelos import CentroCusto, Pagamento, Solicitante
from agente_comprovantes.tratamento.carga import _VISAO_PAGAMENTOS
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
    # id_pedido é chave de rastreio (preservado); timestamp tem microssegundos
    textos = " ".join(
        str(v) for e in eventos for k, v in e.items() if k not in ("timestamp", "id_pedido")
    )
    assert not re.search(r"\d{5,}", textos) and CONTA not in textos
    assert len({e["id_pedido"] for e in eventos}) == 1 and "*" not in eventos[0]["id_pedido"]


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
    assert "folha de pagamento" in item["resumo_copiloto"]
    assert "acesso exclusivo" in item["resumo_copiloto"]
    assert not re.search(r"regra_\d", item["resumo_copiloto"] + item["rascunho_copiloto"])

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


# --- consulta de pagamentos do painel do financeiro --------------------------

CODIGO_BARRAS = "34191790010104351004791020150008291070026000"
CAMPOS_PAINEL = {
    "protocolo", "data", "valor", "fornecedor", "centro_custo", "area_dona",
    "restrito", "forma", "conta_mascarada", "arquivo",
}  # fmt: skip


def _linha_painel(
    protocolo: str,
    dia: date,
    valor: str,
    favorecido: str,
    centro: str,
    conta: str | None = CONTA,
    barras: str | None = None,
) -> list[object]:
    return [
        protocolo, dia, Decimal(valor), favorecido, nome_normalizado(favorecido), None, None,
        centro, "arquivo", "PIX" if conta else "Boleto", conta, barras, 2,
        datetime(2023, 8, 1), f"{protocolo}.xml", 1, None,
    ]  # fmt: skip


@pytest.fixture
def painel() -> Iterator[TestClient]:
    con = duckdb.connect(":memory:")
    con.execute(
        "CREATE TABLE comprovantes (protocolo VARCHAR, data DATE, valor DECIMAL(14,2), "
        "favorecido VARCHAR, favorecido_normalizado VARCHAR, documento VARCHAR, "
        "tipo_documento VARCHAR, centro_custo VARCHAR, cc_origem VARCHAR, forma VARCHAR, "
        "conta_destino VARCHAR, codigo_barras VARCHAR, via INTEGER, emitido TIMESTAMP, "
        "arquivo VARCHAR, linha_origem INTEGER, aba VARCHAR)"
    )
    con.executemany(
        "INSERT INTO comprovantes VALUES (" + ", ".join(["?"] * 17) + ")",
        [
            _linha_painel("PAG-2025-000001", date(2023, 8, 15), "100.00", "Acme Ltda", "CC-TI-01"),
            _linha_painel("PAG-2025-000004", date(2023, 8, 1), "9000.50", "Folha Co", "CC-RH-02"),
            _linha_painel(
                "PAG-2025-000009", date(2023, 8, 15), "75.30", "Café Boleto", "CC-MKT-01",
                conta=None, barras=CODIGO_BARRAS,
            ),
            _linha_painel("PAG-2025-000010", date(2023, 7, 1), "10.00", "Tarifa", "CC-FIN-01"),
        ],
    )  # fmt: skip
    con.execute(_VISAO_PAGAMENTOS)
    con.execute(
        "CREATE TABLE centros_custo "
        "(codigo VARCHAR, descricao VARCHAR, area_dona VARCHAR, restrito VARCHAR)"
    )
    con.executemany(
        "INSERT INTO centros_custo VALUES (?, ?, ?, ?)",
        [
            (c.codigo, c.descricao, c.area_dona, c.restrito)
            for c in [
                *CENTROS,
                CentroCusto(codigo="CC-FIN-01", descricao="Caixa", area_dona="Finanças"),
            ]
        ],
    )
    repo = RepositorioDuckDB(con)
    centros = {c.codigo: c for c in repo.listar_centros()}
    barramento = BarramentoWebSocket()
    grafo = GrafoAgente(repo, centros=centros, fornecedores_conhecidos=[])
    gerenciador = GerenciadorSessoes(con, grafo, repo, centros, agora=lambda: AGORA)
    api = criar_app(gerenciador=gerenciador, barramento=barramento, solicitantes=SOLICITANTES)
    with TestClient(api) as c:
        yield c
    con.close()


def _protocolos(r: Any) -> list[str]:
    assert r.status_code == 200, r.text
    return [p["protocolo"] for p in r.json()]


def test_painel_sem_filtro_ordena_por_data_desc_e_protocolo(painel: TestClient) -> None:
    r = painel.get("/financeiro/pagamentos")
    assert _protocolos(r) == [
        "PAG-2025-000001",
        "PAG-2025-000009",
        "PAG-2025-000004",
        "PAG-2025-000010",
    ]
    assert all(set(p) == CAMPOS_PAINEL for p in r.json())


def test_painel_busca_por_fornecedor_protocolo_area_e_valor(painel: TestClient) -> None:
    def buscar(q: str) -> list[str]:
        return _protocolos(painel.get("/financeiro/pagamentos", params={"q": q}))

    assert buscar("acme") == ["PAG-2025-000001"]  # sem caixa
    assert buscar("CAFE") == ["PAG-2025-000009"]  # sem acento
    assert buscar("pag-2025-000004") == ["PAG-2025-000004"]
    assert buscar("rh") == ["PAG-2025-000004"]  # área dona
    assert buscar("CC-MKT") == ["PAG-2025-000009"]
    assert buscar("2023-08-01") == ["PAG-2025-000004"]
    assert buscar("9000,50") == ["PAG-2025-000004"]  # vírgula decimal
    assert buscar("%") == [] and buscar("inexistente") == []  # curinga não vira "tudo"


def test_painel_marca_restrito_e_area_dona(painel: TestClient) -> None:
    por_protocolo = {p["protocolo"]: p for p in painel.get("/financeiro/pagamentos").json()}
    folha = por_protocolo["PAG-2025-000004"]
    assert folha["restrito"] is True and folha["area_dona"] == "RH"
    assert por_protocolo["PAG-2025-000001"]["restrito"] is False
    assert por_protocolo["PAG-2025-000001"]["area_dona"] == "TI"


def test_painel_acha_area_com_acento_sem_digitar_acento(painel: TestClient) -> None:
    achados = _protocolos(painel.get("/financeiro/pagamentos", params={"q": "finanças"}))
    assert achados == ["PAG-2025-000010"]
    assert _protocolos(painel.get("/financeiro/pagamentos", params={"q": "FINANCAS"})) == achados


def test_painel_mascara_conta_e_omite_codigo_de_barras(painel: TestClient) -> None:
    r = painel.get("/financeiro/pagamentos")
    por_protocolo = {p["protocolo"]: p for p in r.json()}
    assert por_protocolo["PAG-2025-000001"]["conta_mascarada"] == "****-9012"
    assert por_protocolo["PAG-2025-000009"]["conta_mascarada"] is None  # boleto: sem conta
    corpo = r.text
    assert CONTA not in corpo and CODIGO_BARRAS not in corpo
    assert "codigo_barras" not in corpo and "conta_destino" not in corpo
    # só protocolo (6 dígitos) e arquivo podem ter 5+ dígitos seguidos; conta e boleto não
    sem_ids = re.sub(r"PAG-\d{4}-\d{6}", "", corpo)
    assert not re.search(r"\d{5,}", sem_ids)


def test_painel_limite(painel: TestClient) -> None:
    assert len(_protocolos(painel.get("/financeiro/pagamentos", params={"limite": 2}))) == 2
    assert painel.get("/financeiro/pagamentos", params={"limite": 0}).status_code == 422
    assert painel.get("/financeiro/pagamentos", params={"limite": 201}).status_code == 422


def test_painel_com_repositorio_em_memoria_devolve_vazio(cliente: TestClient) -> None:
    r = cliente.get("/financeiro/pagamentos", params={"q": "acme"})
    assert r.status_code == 200 and r.json() == []


# --- EventoPainel: id_pedido preservado, texto sempre mascarado ----------------------------

ID_LONGO = "PED-20251216-987654"
BARRAS = "34191790010104351004791020150008291070026000"


def test_evento_preserva_id_pedido_com_muitos_digitos() -> None:
    evento = EventoPainel(tipo="no_grafo", id_pedido=ID_LONGO)
    assert evento.id_pedido == ID_LONGO
    assert EventoPainel(tipo="no_grafo", id_pedido="PED-7967792a81f4").id_pedido == (
        "PED-7967792a81f4"
    )


def test_evento_continua_mascarando_conta_e_codigo_de_barras_no_texto() -> None:
    evento = EventoPainel(
        tipo="escalado_financeiro",
        id_pedido=ID_LONGO,
        detalhe=f"conta {CONTA} e boleto {BARRAS}",
        departamento=f"TI {CONTA}",
        no=f"buscar {CONTA}",
        acao=f"escalar {CONTA}",
        regra=f"regra {CONTA}",
    )
    assert evento.id_pedido == ID_LONGO
    assert "****-9012" in evento.detalhe and CONTA not in evento.detalhe
    assert BARRAS not in evento.detalhe and "[código de barras omitido]" in evento.detalhe
    for texto in (evento.departamento, evento.no, evento.acao, evento.regra):
        assert CONTA not in texto and "****-9012" in texto
    textos = (evento.detalhe, evento.departamento, evento.no, evento.acao, evento.regra)
    assert not any(re.search(r"\d{5,}", t) for t in textos)


def test_evento_remove_codigo_de_barras_ate_do_id_pedido() -> None:
    evento = EventoPainel(tipo="no_grafo", id_pedido=f"PED-{BARRAS}")
    assert BARRAS not in evento.id_pedido


class _CanalFalso:
    def responder_solicitante(self, pedido: Any, decisao: Any) -> None:  # noqa: ARG002
        return None

    def enfileirar_financeiro(self, pedido: Any, decisao: Any) -> None:  # noqa: ARG002
        return None


def test_ao_evento_publica_o_id_pedido_exato() -> None:
    from agente_comprovantes.agente.estado import EstadoPedido, registrar
    from agente_comprovantes.dominio.modelos import Pedido

    estado = EstadoPedido(
        pedido=Pedido(
            id_pedido=ID_LONGO, canal="slack", solicitante_id=ANA, texto="x", data_envio=AGORA
        )
    )
    registrar(estado, "identificar", f"conta {CONTA}")
    publicados: list[EventoPainel] = []
    criar_ao_evento(publicados.append, _CanalFalso())(estado, estado.eventos[-1])
    (evento,) = publicados
    assert evento.id_pedido == ID_LONGO
    assert CONTA not in evento.detalhe


# --- Subfase 13A: resolver com justificativa interna e mensagem ao solicitante ------------


def test_resolver_separa_justificativa_interna_da_mensagem_ao_solicitante(
    cliente: TestClient,
) -> None:
    r = _pedido(cliente, MARCOS, "comprovante da Folha Co")
    url = f"/financeiro/escalados/{r['id_escalonamento']}/resolver"
    longa = cliente.post(
        url,
        json={
            "acao_financeiro": "encerrar",
            "mensagem_solicitante": "x" * 1001,
            "resolvido_por": FIN,
        },
    )
    assert longa.status_code == 422
    ok = cliente.post(
        url,
        json={
            "acao_financeiro": "encerrar",
            "justificativa_interna": "motivo interno",
            "mensagem_solicitante": "Olá! O PAG-2025-000004 de R$ 9.000,00 existe.",
            "resolvido_por": FIN,
        },
    )
    assert ok.status_code == 200 and ok.json()["justificativa"] == "motivo interno"
    conversa = cliente.get(f"/conversas/{r['id_conversa']}").json()
    assert "PAG-" not in conversa["resposta"] and "9.000" not in conversa["resposta"]
    assert all("motivo interno" not in m["texto"] for m in conversa["mensagens"])


def test_web_continua_offline_e_sem_innerhtml() -> None:
    from pathlib import Path

    web = Path(__file__).resolve().parents[1] / "web"
    for arquivo in (*web.glob("*.html"), *(web / "static").glob("*")):
        texto = arquivo.read_text(encoding="utf-8")
        assert "innerHTML" not in texto, arquivo.name
        assert "url(" not in texto and "@import" not in texto, arquivo.name


def test_cortesia_pela_api_nao_escala(cliente: TestClient) -> None:
    r = _pedido(cliente, ANA, "muito obrigado")
    assert r["status"] == "concluida" and r["acao"] is None and r["regra"] == "cortesia"
    assert r["id_escalonamento"] is None and _linhas(r["resposta"]) <= 5
    assert cliente.get("/financeiro/escalados").json() == []
    assert cliente.get(f"/conversas/{r['id_conversa']}").json()["regra"] == "cortesia"
