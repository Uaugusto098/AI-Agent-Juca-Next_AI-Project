"""Interface Web (`web/`): servimento seguro no FastAPI e higiene estática de HTML/JS."""

import re
from collections.abc import Iterator, Sequence
from datetime import date
from decimal import Decimal
from pathlib import Path

import duckdb
import pytest
from fastapi.testclient import TestClient

from agente_comprovantes.adaptadores.canal.websocket import BarramentoWebSocket, CanalWebSocket
from agente_comprovantes.agente.grafo import GrafoAgente
from agente_comprovantes.agente.sessao import GerenciadorSessoes
from agente_comprovantes.api.app import criar_app
from agente_comprovantes.api.eventos import criar_ao_evento
from agente_comprovantes.dominio.modelos import CentroCusto, Pagamento, Solicitante

RAIZ = Path(__file__).resolve().parents[1]
WEB = RAIZ / "web"
ANA = "ana@olx.example"

CENTROS = [CentroCusto(codigo="CC-TI-01", descricao="Infra", area_dona="TI")]
SOLICITANTES = [Solicitante(nome="Ana", email=ANA, area="TI")]


class _Repositorio:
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
        return []


def _montar(pasta_web: Path) -> TestClient:
    repo = _Repositorio()
    barramento = BarramentoWebSocket()
    canal = CanalWebSocket(barramento, lambda chave: "TI")
    grafo = GrafoAgente(
        repo,
        fornecedores_conhecidos=[],
        ao_evento=criar_ao_evento(barramento.publicar_sync, canal),
    )
    gerenciador = GerenciadorSessoes(
        duckdb.connect(":memory:"), grafo, repo, {c.codigo: c for c in CENTROS}
    )
    api = criar_app(
        gerenciador=gerenciador,
        barramento=barramento,
        solicitantes=SOLICITANTES,
        pasta_web=pasta_web,
    )
    return TestClient(api)


@pytest.fixture
def cliente() -> Iterator[TestClient]:
    with _montar(WEB) as c:
        yield c


@pytest.mark.parametrize("caminho", ["/", "/ui/departamento", "/ui/financeiro"])
def test_paginas_html(cliente: TestClient, caminho: str) -> None:
    r = cliente.get(caminho)
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/html")


@pytest.mark.parametrize("caminho", ["/static/styles.css", "/static/app.js"])
def test_estaticos(cliente: TestClient, caminho: str) -> None:
    assert cliente.get(caminho).status_code == 200


def test_sem_colisao_com_a_api(cliente: TestClient) -> None:
    docs = cliente.get("/docs")
    assert docs.status_code == 200
    assert docs.headers["content-type"].startswith("text/html")
    assert cliente.get("/saude").json()["status"] == "ok"
    assert cliente.get("/solicitantes").json()[0]["email"] == ANA
    assert cliente.get("/financeiro/escalados").json() == []
    assert cliente.get("/financeiro/aliases").json() == []
    with cliente.websocket_connect("/ws/eventos"):
        pass


def test_static_so_em_static(cliente: TestClient) -> None:
    assert cliente.get("/static/inexistente.js").status_code == 404
    assert cliente.get("/app.js").status_code == 404
    assert cliente.get("/styles.css").status_code == 404
    assert cliente.get("/ui").status_code == 404


def test_paginas_fora_do_openapi(cliente: TestClient) -> None:
    caminhos = cliente.get("/openapi.json").json()["paths"]
    assert "/" not in caminhos
    assert not any(c.startswith(("/ui", "/static")) for c in caminhos)
    assert "/saude" in caminhos


def test_pasta_web_sem_static_nao_quebra_o_app(tmp_path: Path) -> None:
    with _montar(tmp_path) as c:
        assert c.get("/static/app.js").status_code == 404
        assert c.get("/saude").status_code == 200


# ---- verificação estática de web/ -------------------------------------------------------

ARQUIVOS_WEB = [*sorted(WEB.glob("*.html")), WEB / "static" / "app.js"]
IP_FIXO = re.compile(r"\b\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}\b")


def _texto(caminho: Path) -> str:
    return caminho.read_text(encoding="utf-8")


def test_web_tem_os_arquivos_esperados() -> None:
    nomes = {p.name for p in ARQUIVOS_WEB}
    assert {"index.html", "departamento.html", "financeiro.html", "app.js"} <= nomes
    assert (WEB / "static" / "styles.css").is_file()


@pytest.mark.parametrize("caminho", ARQUIVOS_WEB, ids=lambda p: p.name)
def test_web_sem_host_fixo_cdn_ou_innerhtml(caminho: Path) -> None:
    texto = _texto(caminho)
    assert "localhost" not in texto
    assert "127.0.0.1" not in texto
    assert not IP_FIXO.search(texto)
    assert "http://" not in texto
    assert "https://" not in texto
    assert "innerhtml" not in texto.lower()


def test_app_js_usa_origem_e_host_dinamicos() -> None:
    js = _texto(WEB / "static" / "app.js")
    assert "window.location.origin" in js
    assert "window.location.host" in js
    assert 'window.location.protocol === "https:" ? "wss:" : "ws:"' in js
    assert '"/ws/eventos"' in js


def test_htmls_usam_assets_locais() -> None:
    for html in WEB.glob("*.html"):
        texto = _texto(html)
        assert 'href="/static/styles.css"' in texto
        assert 'src="/static/app.js"' in texto
