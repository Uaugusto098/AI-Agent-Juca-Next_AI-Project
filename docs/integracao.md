# Guia de Integração — Agente Juca

O núcleo do Agente Juca foi desenhado em **Arquitetura Hexagonal Enxuta** (*Ports & Adapters*), desacoplado de banco de dados, provedor de LLM e canal de mensageria. Existem dois modos diretos de integração: via **API REST + WebSocket** (recomendado para sistemas externos) ou como **biblioteca Python embarcada**.

---

## 1. Integração via API REST + WebSocket (Recomendado)

A API FastAPI expõe todo o fluxo de atendimento (Departamento e Financeiro) sem conter regras de negócio nas rotas — toda validação passa por `GerenciadorSessoes` e pelo motor de política em `dominio/politica.py`.

### Subindo o servidor e checando saúde

> [!WARNING]
> **Aviso de Segurança Operacional:** a API/interface atual não possui autenticação corporativa (SSO/OAuth/RBAC) nem TLS nativo. Em desenvolvimento e avaliação local, vincule o servidor a `127.0.0.1` com `AMBIENTE=sandbox`. Não exponha `--host 0.0.0.0` em rede corporativa/aberta nem aponte para dados financeiros reais (`AMBIENTE=producao`) sem camada de autenticação, RBAC e TLS na frente (ver [`docs/evolucao/roadmap_e_producao.md`](./evolucao/roadmap_e_producao.md)).

```bash
# Padrão seguro local: AMBIENTE=sandbox (dados/processados/sandbox.duckdb) restrito a localhost
uv run agente servir --host 127.0.0.1 --port 8000

# Opcional: ativa fallback LLM e copiloto lazy de rascunho
uv run agente servir --host 127.0.0.1 --port 8000 --com-llm
```

- **Healthcheck:** `GET /saude` -> `{"status": "ok", "ambiente": "sandbox", "com_llm": false}`
- **Documentação interativa (OpenAPI/Swagger):** `http://127.0.0.1:8000/docs`

### Fluxo do Solicitante (Departamento)

| Método e Rota | Finalidade | Payload / Parâmetros Principais |
| :--- | :--- | :--- |
| `GET /solicitantes` | Lista solicitantes cadastrados (`nome`, `email`, `area`). | — |
| `POST /pedidos` | Inicia uma conversa/pedido de comprovante. | `{"solicitante_id": "email@empresa.com", "texto": "...", "canal": "slack"}` |
| `GET /conversas/{id_conversa}` | Consulta status, mensagens, ação e opções pendentes. | `id_conversa` no path |
| `POST /conversas/{id_conversa}/mensagens` | Envia informação complementar quando `status == "aguardando"`. | `{"texto": "foi no dia 12/03", "solicitante_id": "email@empresa.com"}` |
| `POST /conversas/{id_conversa}/escolher` | Escolhe 1 opção quando o agente devolveu ambiguidade (Regra 3). | `{"indice": 1, "solicitante_id": "email@empresa.com"}` |

**Exemplo — iniciar pedido (`POST /pedidos`):**

```json
// Requisição
{
  "solicitante_id": "ana.silva@empresa.com",
  "texto": "Preciso do comprovante da Cloud Brasil pago em 10/03",
  "canal": "slack"
}

// Resposta (ConversaResponse)
{
  "id_conversa": "conv_...",
  "id_pedido": "ped_...",
  "solicitante_id": "ana.silva@empresa.com",
  "canal": "slack",
  "status": "concluida",
  "acao": "enviar",
  "regra": "regra_4_dados_bancarios",
  "resposta": "Comprovante localizado: ...",
  "opcoes": [],
  "mensagens": [...],
  "id_escalonamento": null
}
```

### Fluxo do Analista (Financeiro — Human-in-the-Loop)

| Método e Rota | Finalidade | Observação de Segurança |
| :--- | :--- | :--- |
| `GET /financeiro/escalados?status=aberto` | Lista a fila de casos escalados (`aberto`, `resolvido` ou todos). | Retorna `pode_enviar`, `rastro`, `resumo_copiloto` e `acao_sugerida`. |
| `GET /financeiro/escalados/{id}` | Detalha um escalonamento específico. | `pode_enviar: false` bloqueia envio em casos de permissão/folha. |
| `POST /financeiro/escalados/{id}/resolver` | Encerra ou envia comprovante com revisão humana. | Reexecuta `dominio/politica.py` antes de enviar; retorna `400` se `pode_enviar == false`. |
| `POST /financeiro/escalados/{id}/sugerir-rascunho` | Gera sugestão de resposta (*lazy*, sob clique do analista). | Nunca envia nem grava sozinho; devolve `origem` (`"llm"` ou `"template"`). |
| `POST /financeiro/escalados/{id}/sugerir-alias` | Sugere até 5 fornecedores candidatos para um apelido. | `confirmacao_obrigatoria: true`; só persiste via `/resolver` com `resolvido_por`. |
| `GET /financeiro/pagamentos?q=&limite=50` | Consulta operacional segura na visão `pagamentos`. | Expõe apenas `conta_mascarada`; nunca seleciona nem retorna `codigo_barras`. |
| `GET /financeiro/aliases` | Lista apelidos confirmados pelo Financeiro. | Exibe `alias_original`, `fornecedor`, `confirmado_por` e `criado_em`. |

**Exemplo — resolver escalonamento (`POST /financeiro/escalados/{id_escalonamento}/resolver`):**

```json
{
  "acao_financeiro": "enviar",
  "protocolo": "PROT-2025-000123",
  "justificativa_interna": "Fornecedor localizado pelo apelido interno da área.",
  "mensagem_solicitante": "",
  "resolvido_por": "analista.fin@empresa.com",
  "alias_aprendido": "servidor de ia"
}
```

- `justificativa_interna` fica restrita à auditoria do Financeiro e nunca é enviada crua ao solicitante.
- `mensagem_solicitante` (quando preenchida) é sanitizada pelo `GerenciadorSessoes`; se vazia, usa o rascunho seguro padrão.
- `alias_aprendido` só é gravado em `aliases_aprendidos` com `confirmado_por = resolvido_por`, prevenindo *memory poisoning*.

### Eventos em Tempo Real (`WS /ws/eventos`)

A rota WebSocket `/ws/eventos` publica eventos de execução dos nós do grafo e resoluções do Financeiro. Em clientes web, monte a URL dinamicamente a partir do host ativo (sem fixar `localhost:8000`):

```javascript
const protocolo = window.location.protocol === "https:" ? "wss:" : "ws:";
const ws = new WebSocket(`${protocolo}//${window.location.host}/ws/eventos`);
ws.onmessage = (evento) => {
  const payload = JSON.parse(evento.data);
  console.log(payload);
};
```

---

## 2. Integração como Biblioteca Python Embarcada

Para rodar o agente diretamente dentro de outro serviço Python (worker de fila, bot do Slack ou pipeline batch), use as fábricas de composição em [`src/agente_comprovantes/container.py`](../src/agente_comprovantes/container.py):

```python
from datetime import datetime
import duckdb

from agente_comprovantes.container import montar_grafo_duckdb
from agente_comprovantes.dominio.modelos import Pedido

with duckdb.connect("dados/processados/agente.duckdb") as conexao:
    grafo = montar_grafo_duckdb(
        conexao,
        com_auditoria=True,
        com_llm=False,      # True ativa fallback LLM respeitando cache e teto
        com_memoria=True,   # True habilita aliases confirmados pelo Financeiro
    )

    pedido = Pedido(
        id_pedido="PED-EXT-001",
        canal="slack",
        solicitante_id="ana.silva@empresa.com",
        texto="Preciso do comprovante da Cloud Brasil de 10/03",
        data_envio=datetime(2025, 3, 20, 10, 0),
    )

    estado = grafo.executar(pedido)
    print(estado.decisao.acao, estado.decisao.resposta_rascunho)
```

### Trocando Adaptadores pelas 4 Portas (`dominio/portas.py`)

Todas as dependências externas entram por interfaces `Protocol` definidas em [`src/agente_comprovantes/dominio/portas.py`](../src/agente_comprovantes/dominio/portas.py), permitindo substituir infraestrutura sem alterar uma linha de regra de negócio:

| Porta (`Protocol`) | Implementação Atual | Exemplo de Substituição em Produção |
| :--- | :--- | :--- |
| `RepositorioComprovantes` | `RepositorioDuckDB` (`adaptadores/repositorio/duckdb.py`) | PostgreSQL / Cloud SQL / Snowflake |
| `ProvedorLLM` | `ProvedorAPI` + `ProvedorComCache` (`adaptadores/llm/`) | Qualquer endpoint OpenAI-compatível, Vertex AI, Bedrock ou modelo local |
| `MemoriaCasos` | `MemoriaCasosDuckDB` (`aprendizado/aliases.py`) | Tabela relacional transacional com trilha de auditoria |
| `CanalNotificacao` | `CanalWebSocket` (`adaptadores/canal/websocket.py`) | Bot oficial do Slack, SMTP/SES (e-mail) ou Microsoft Teams |

---

## 3. Invariantes Obrigatórias de Integração

1. **Identidade pelo canal, nunca pelo texto:** passe sempre o identificador autenticado do solicitante (`email` ou `id_slack`) em `solicitante_id`. O texto da mensagem é tratado como dado não confiável e nunca concede permissão.
2. **Conexão escritora única no DuckDB:** o servidor da API mantém uma única conexão DuckDB aberta durante seu `lifespan` (`api/app.py`). Não rode dois processos escrevendo simultaneamente no mesmo arquivo `.duckdb`. Para múltiplas réplicas em produção, troque a porta `RepositorioComprovantes` para PostgreSQL (ver [`docs/evolucao/roadmap_e_producao.md`](./evolucao/roadmap_e_producao.md)).
3. **Sem regra de negócio fora do domínio:** clientes externos e rotas HTTP não devem reimplementar validação de centro de custo, restrição de folha ou mascaramento — sempre consuma o retorno da política (`acao`, `pode_enviar`, `conta_mascarada`).
4. **Erros HTTP padronizados:** `LookupError` → `404 Not Found`; `ValueError` (ex.: tentativa de envio bloqueada por permissão) → `400 Bad Request`.
