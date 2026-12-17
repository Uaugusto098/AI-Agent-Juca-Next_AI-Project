"""Interface Web (`web/`): servimento seguro no FastAPI e higiene estática de HTML/JS."""

import re
from collections.abc import Iterator, Sequence
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import get_args

import duckdb
import pytest
from fastapi.testclient import TestClient

from agente_comprovantes.adaptadores.canal.websocket import BarramentoWebSocket, CanalWebSocket
from agente_comprovantes.agente.grafo import SEQUENCIA, GrafoAgente
from agente_comprovantes.agente.inedito import REGRA_INEDITO
from agente_comprovantes.agente.sessao import REGRA_CORTESIA, GerenciadorSessoes
from agente_comprovantes.api.app import criar_app
from agente_comprovantes.api.eventos import TipoEvento, criar_ao_evento
from agente_comprovantes.dominio.modelos import CentroCusto, Pagamento, Solicitante
from agente_comprovantes.dominio.politica import (
    REGRA_1,
    REGRA_2,
    REGRA_3,
    REGRA_5,
    REGRA_6,
    REGRA_ENVIO,
    REGRA_SOLICITANTE,
)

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
    assert cliente.get("/financeiro/pagamentos", params={"q": "acme"}).json() == []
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
    assert "document.write" not in texto
    assert "eval(" not in texto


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


# ---- Bloco 2: chat contínuo, abas do financeiro e tradução humana ------------------------

JS = WEB / "static" / "app.js"


def test_financeiro_tem_as_4_abas_e_paineis() -> None:
    html = _texto(WEB / "financeiro.html")
    for rotulo in ("Escalados", "Base de Comprovantes", "Apelidos", "Como operar"):
        assert f">{rotulo}</button>" in html
    for painel in ("escalados", "base", "aliases", "guia"):
        assert 'role="tab"' in html
        assert html.count(f'data-painel="{painel}"') == 2  # botão + seção
    assert 'role="tabpanel"' in html
    assert 'data-filtro="aberto"' in html and 'data-filtro="resolvido"' in html
    for passo in ("Sem permissão ou folha", "Não encontrado ou apelido", "Aprendizado automático"):
        assert passo in html
    assert "Ambiente Sandbox" in html


def test_financeiro_consulta_a_base_de_comprovantes() -> None:
    js = _texto(JS)
    assert "/financeiro/pagamentos?q=" in js
    assert "limite=50" in js
    assert "encodeURIComponent(termo)" in js
    assert "Usar protocolo" in js and "Pesquisar na base" in js
    assert "conta_mascarada" in js
    assert "codigo_barras" not in js and "conta_destino" not in js
    html = _texto(WEB / "financeiro.html")
    for coluna in ("Protocolo", "Fornecedor", "Data", "Valor", "Área / Centro", "Forma", "Conta"):
        assert f"<th>{coluna}</th>" in html
    assert 'id="selo-base"' in html and 'type="search"' in html


def test_trava_pode_enviar_continua_espelhando_o_backend() -> None:
    js = _texto(JS)
    assert "item.pode_enviar === true" in js
    assert "itemAtual.pode_enviar === true" in js
    assert "Sem permissão: este caso só pode ser encerrado." in js


def test_departamento_tem_chat_continuo() -> None:
    html = _texto(WEB / "departamento.html")
    assert "Limpar tela" in html and 'id="limpar"' in html
    assert "Nova solicitação" not in html and 'id="nova"' not in html
    js = _texto(JS)
    assert "conversasPorPedido" in js
    assert '"Nova solicitação"' in js and "separador" in js
    assert 'ativa.status === "aguardando"' in js
    assert '"/pedidos"' in js
    assert "/mensagens" in js and "/escolher" in js
    assert '"notificacao_solicitante"' in js
    assert " — Finanças (exceção: apenas folha)" in js
    # ids de pedido com 5+ dígitos chegam mascarados (`*`) no evento: relê as conversas abertas
    assert 'indexOf("*")' in js and "recarregarAbertas" in js


def _chaves_quoted(js: str, codigo: str) -> bool:
    return f'"{codigo}":' in js


def test_traducoes_cobrem_nos_eventos_e_regras_do_backend() -> None:
    js = _texto(JS)
    nos = set(SEQUENCIA)
    assert nos == {"identificar", "extrair", "verificar_info", "buscar", "permissao",
                   "ambiguidade", "responder"}  # fmt: skip
    regras = {
        REGRA_1, REGRA_2, REGRA_3, REGRA_5, REGRA_6, REGRA_ENVIO, REGRA_SOLICITANTE,
        REGRA_INEDITO, "resolucao_financeiro",
    }  # fmt: skip
    codigos = nos | set(get_args(TipoEvento)) | regras
    faltando = {c for c in codigos if not _chaves_quoted(js, c)}
    assert not faltando


def test_traducoes_usam_rotulos_humanos() -> None:
    js = _texto(JS)
    rotulos = [
        "Identificação do solicitante", "Leitura do pedido", "Dados mínimos", "Busca na base",
        "Verificação de permissão", "Checagem de ambiguidade", "Emissão do comprovante",
        "Etapa do agente", "Novo caso escalado", "Retorno ao departamento",
        "Folha de pagamento (restrito)", "Pagamento de outra área", "Mais de um pagamento",
        "Comprovante não encontrado", "Informação insuficiente", "Solicitante não identificado",
        "Caso fora do padrão", "Envio autorizado", "Resolvido pelo Financeiro",
    ]  # fmt: skip
    assert [r for r in rotulos if r not in js] == []


def test_codigos_internos_so_aparecem_como_chave_de_traducao() -> None:
    """Fora das tabelas, nenhum nome interno pode ser escrito direto na tela."""
    js = _texto(JS)
    sem_tabelas = re.sub(
        r"const (NOS|TIPOS_EVENTO|REGRAS|ACOES|STATUS) = \{.*?\n  \};", "", js, flags=re.S
    )
    assert sem_tabelas != js  # as tabelas foram de fato removidas
    for codigo in ("regra_1_", "regra_2_", "regra_5_", "no_grafo", "verificar_info"):
        assert codigo not in sem_tabelas


# ---- Bloco 3: acabamento visual offline e contrato de IDs com o app.js ---------------------

CSS = WEB / "static" / "styles.css"
IDS_USADOS_PELO_JS = [
    "solicitante", "chat", "opcoes", "status-conversa", "erro", "formulario", "texto",
    "enviar", "limpar", "lista", "detalhe", "feed", "conexao", "lista-aliases", "selo-llm",
    "tabela-base", "busca-termo", "contexto-base", "msg-base", "selo-ambiente",
]  # fmt: skip


def test_css_sem_host_fixo_nem_recurso_externo() -> None:
    css = _texto(CSS)
    assert "localhost" not in css and "127.0.0.1" not in css
    assert not IP_FIXO.search(css)
    assert "http://" not in css and "https://" not in css
    assert "url(" not in css.lower()  # sem fontes, imagens ou CSS externos: 100% offline
    assert "@import" not in css and "@font-face" not in css


def test_css_tokens_fonte_de_sistema_e_layouts_da_demo() -> None:
    css = _texto(CSS)
    assert ":root" in css and "--marca:" in css and "--sombra:" in css
    assert "system-ui" in css
    assert "100dvh" in css  # Departamento e Financeiro ocupam a tela inteira
    assert re.search(r"\.chip\s*\{[^}]*min-height:\s*44px", css)  # alvo de toque
    assert re.search(r"\.envio\s*\{[^}]*env\(safe-area-inset-bottom", css)
    assert "prefers-reduced-motion" in css


@pytest.mark.parametrize(
    "classe",
    ["tag-aberto", "tag-resolvido", "tag-bloqueado", "tag-pode-enviar", "tag-restrito",
     "selo-restrito", "sandbox", "separador", "guia-passos", "passos", "tabela"],
)  # fmt: skip
def test_css_define_as_classes_de_badge_e_blocos(classe: str) -> None:
    assert f".{classe}" in _texto(CSS)


def test_hub_tem_os_tres_atalhos() -> None:
    html = _texto(WEB / "index.html")
    for destino in ("/ui/departamento", "/ui/financeiro", "/docs"):
        assert f'href="{destino}"' in html
    assert (
        len(re.findall(r'class="cartao( cartao-ref)?"', html)) == 3 and 'id="selo-ambiente"' in html
    )


def test_ids_usados_pelo_js_continuam_no_html() -> None:
    js = _texto(JS)
    html = "".join(_texto(h) for h in WEB.glob("*.html"))
    for ident in IDS_USADOS_PELO_JS:
        assert f'getElementById("{ident}")' in js or ident == "selo-ambiente"
        assert f'id="{ident}"' in html


def test_guia_como_operar_tem_4_cards_com_legenda_de_badges() -> None:
    html = _texto(WEB / "financeiro.html")
    guia = html.split('class="guia-passos"')[1].split("</ol>")[0]
    assert guia.count("<li>") == 4
    assert "tag-bloqueado" in guia and "tag-pode-enviar" in guia and "selo sandbox" in guia


# ---- Subfase 13B: selo da LLM e tradução de "cortesia" ------------------------------------


def _montar_com_llm(com_llm: bool) -> TestClient:
    repo = _Repositorio()
    gerenciador = GerenciadorSessoes(
        duckdb.connect(":memory:"),
        GrafoAgente(repo, fornecedores_conhecidos=[]),
        repo,
        {c.codigo: c for c in CENTROS},
    )
    return TestClient(
        criar_app(gerenciador=gerenciador, solicitantes=SOLICITANTES, com_llm=com_llm)
    )


def test_saude_informa_se_a_llm_esta_ativa(cliente: TestClient) -> None:
    assert cliente.get("/saude").json() == {"status": "ok", "ambiente": "sandbox", "com_llm": False}
    with _montar_com_llm(True) as ligado:
        assert ligado.get("/saude").json()["com_llm"] is True
    with _montar_com_llm(False) as desligado:
        assert desligado.get("/saude").json()["com_llm"] is False


def test_selo_llm_nos_dois_apps_e_no_js() -> None:
    for pagina in ("departamento.html", "financeiro.html"):
        html = _texto(WEB / pagina)
        assert 'id="selo-llm"' in html and 'id="selo-ambiente"' in html
    js = _texto(JS)
    assert 'getElementById("selo-llm")' in js
    assert "LLM: ATIVA" in js and "LLM: DESLIGADA" in js and "saude.com_llm" in js
    assert ".selo-llm" in _texto(CSS)


def test_regra_cortesia_e_traduzida_na_tela() -> None:
    assert REGRA_CORTESIA == "cortesia" and _chaves_quoted(_texto(JS), REGRA_CORTESIA)
    assert "Cortesia (sem pedido)" in _texto(JS)


# ---- Auditoria da interface: travas, corrida, dica informativa e sugestões lazy -----------


def test_semacento_usa_escape_unicode() -> None:
    js = _texto(JS)
    assert "\\u0300-\\u036f" in js
    assert not re.search("[\u0300-\u036f]", js)


def test_humanizar_nao_aplica_replace_global_sobre_nos() -> None:
    js = _texto(JS)
    corpo = js.split("function humanizar(")[1].split("\n  }\n")[0]
    assert "NOS" not in corpo
    assert "REGRAS" in corpo and '"\\\\b"' in corpo


def test_abrir_detalhe_descarta_resposta_velha() -> None:
    js = _texto(JS)
    corpo = js.split("async function abrirDetalhe(")[1].split("// ---- feed")[0]
    assert "const minhaSeq = ++sequenciaDetalhe" in corpo
    assert "minhaSeq !== sequenciaDetalhe" in corpo
    assert "let sequenciaDetalhe = 0" in js


def test_dica_informativa_nao_usa_aviso_vermelho() -> None:
    js = _texto(JS)
    trecho = js.split("Em branco, vale o texto padrão")[0].rsplit("el(", 1)[1]
    assert 'classe: "nota-info"' in trecho and "aviso" not in trecho
    assert ".nota-info" in _texto(CSS)
    assert js.count('classe: "aviso"') == 1  # só o bloqueio "Sem permissão"


def test_travas_de_duplo_clique() -> None:
    js = _texto(JS)
    assert "c.disabled = true" in js and "botaoResolver.disabled = true" in js
    assert "botaoResolver.disabled = false" in js


def test_sugestoes_lazy_so_sob_clique_e_sem_gravar() -> None:
    js = _texto(JS)
    assert "/sugerir-rascunho" in js and "/sugerir-alias" in js
    assert "topicos_analista" in js and "termo:" in js
    assert "Sugerir rascunho" in js and "Sugerir apelido" in js
    assert "A gravação só ocorre ao clicar em Resolver." in js
    for rota in ("/sugerir-rascunho", "/sugerir-alias"):
        assert js.count(rota) == 1
    assert 'botaoRascunho.addEventListener("click"' in js


def test_protocolo_e_apelido_seguem_a_acao_escolhida() -> None:
    js = _texto(JS)
    assert "function sincronizarEnvio" in js
    assert "protocolo.disabled = !ativo" in js and "alias.disabled = !ativo" in js
    assert 'corpo.acao_financeiro === "enviar"' in js


def test_humanizar_preserva_cortesia_e_alias_checa_radio_apos_await() -> None:
    js = _texto(JS)
    assert _chaves_quoted(js, "cortesia")
    corpo = js.split("function humanizar(")[1].split("\n  }\n")[0]
    assert 'codigo.includes("_")' in corpo
    handler = js.split("botaoAlias.addEventListener(")[1].split("return form;")[0]
    depois_await = handler.split("await api(")[1]
    assert "!enviarRadio.checked" in depois_await
    assert "seqDetalhe !== sequenciaDetalhe" in depois_await
    assert "finally" in depois_await and "sincronizarEnvio()" in depois_await.split("finally")[1]
