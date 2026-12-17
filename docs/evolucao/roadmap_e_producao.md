# Roadmap, Evolução Arquitetural e Produção — Agente Juca

> **Escopo e Princípio Inegociável:** O núcleo de decisão e os entregáveis oficiais (`98,00%` em `dev`, `98,00%` no `holdout`, `0` envios indevidos, `7.800` linhas em `resultados/predicoes.csv` e `725` testes em `27` arquivos) permanecem **congelados e isolados**. Decisão de acesso, permissão e segurança continuam **100% determinísticas** (`dominio/politica.py`, mascaramento e anti-enumeração). A LLM atua apenas como camada de extração em fallback, síntese e apoio à decisão — nunca decide permissão nem inventa dados.

Este documento consolida as evoluções futuras do **Agente Juca** além do que já foi entregue fora do núcleo congelado (interface Web básica offline, `uv run agente testar-individual` em DuckDB `:memory:`, sandbox configurável `--tamanho`/`--seed`, `/sugerir-rascunho` *lazy*, `/sugerir-alias` top-5 determinístico, `GET /financeiro/pagamentos`, `justificativa_interna` vs. `mensagem_solicitante`, teto de `5` opções clicáveis, `eh_cortesia` e filtro `WinError 10054`).

---

## 1. Evolução Arquitetural Voltada para LLM (Código Enxuto)

Conforme o agente escala, o objetivo é manter o núcleo de código enxuto e evitar o acúmulo de regras improvisadas (*if/else* espalhados) para compensar limitações de linguagem:

- **Suíte de Avaliação Contínua (*Eval Harness* em CI):** disparar automaticamente um lote fixo de cenários críticos (anti-enumeração, duplicidade, ambiguidade e extração) a cada alteração de prompt, modelo ou regra, evitando regressões silenciosas.
- **Roteamento por Complexidade (Modelo Leve vs. Modelo Forte):** manter tarefas simples (extração direta, cortesias, respostas curtas) no caminho determinístico ou em modelos compactos/baratos, reservando modelos mais capazes apenas para ambiguidades reais e síntese complexa no Financeiro.
- **Contratos Rígidos de Saída (*Structured Outputs* + *Fallback*):** já implementado no fallback principal (`ResultadoExtracao` + `validacao.py`, com teto de `2` HTTP/pedido); expandir o mesmo padrão para todas as novas frentes assistivas de LLM.
- **Versionamento de Agentes/Modelos (*Model Registry* + *rollback* / *shadow mode*):** controlar em conjunto a versão de **modelo + prompt + schema** junto ao código-fonte, permitindo testar modelos mais leves ou mais fortes em paralelo (*shadow mode*) e executar *rollback* imediato sem risco em produção.

---

## 2. Evoluções de Produto e Experiência

### 2.1. Motor Conversacional e Extração *(exigem nova rodada de avaliação antes de ativar)*
- **Faixas de valor e pedidos compostos:** apoiar consultas com operadores de faixa (ex.: *"a partir de R$ 1.000"* ou *"entre 1 milhão e 1,5 milhão"* → `valor_min`/`valor_max`) e plural (*"os comprovantes"*), mantendo a trava segura de escalar (`varios_pagamentos`) quando houver ambiguidade de lote.
- **Ampliação de linguagem informal e datas relativas:** ampliar o fallback para expressões como *"sexta passada"* ou *"uns 5 mil e pouco"* — a LLM continua devolvendo a expressão literal, e o código Python resolve o intervalo contra `Pedido.data_envio` (nunca `date.today()`).
- **Refinamento guiado antes da `REGRA_5`:** permitir 1 turno de refinamento quando a busca não encontrar comprovante (mantendo corte imediato e anti-enumeração intactos em `REGRA_1`, `REGRA_2` e `REGRA_SOLICITANTE`).

### 2.2. Departamento e Interface Web
- **Persistência da conversa no `F5`:** salvar `id_conversa` em `sessionStorage` ou `?conversa=` no `web/static/app.js` para restaurar o histórico via `GET /conversas/{id}`, limpando apenas ao iniciar nova solicitação.
- **Histórico e resumo multi-conversa (`GET /conversas`):** área individual para o solicitante consultar os próprios pedidos recentes (estritamente filtrados e mascarados) e receber resumo amigável de status quando houver múltiplos atendimentos abertos.
- **Aba Web do Teste Individual:** espelhar na interface o modo `uv run agente testar-individual` (hoje disponível apenas na CLI), mantendo banco `:memory:` efêmero e exportação em quarentena para `cenarios/propostos/`.
- **Identidade Visual do Seu Juca:** reaplicar a paleta e o avatar/estilo editorial de forma gradual e isolada via **design tokens (variáveis CSS)**, após o *rollback* feito na reta final para preservar a estabilidade do frontend básico e do WebSocket.
- **Insights proativos nas respostas:** enriquecer respostas pós-validação determinística com orientações curtas (ex.: alertar sobre pedido semelhante recente), respeitando rigorosamente a anti-enumeração.

### 2.3. Centro de Operação do Financeiro e Integrações
- **Síntese executiva com LLM e Copiloto ampliado:** complementar o copiloto determinístico atual (`analisar_escalonamento`) com síntese via LLM sob clique (2–3 linhas) para casos longos multi-turno, mantendo aprovação final e auditoria com o analista.
- **Aprendizado contextual auditável:** evoluir a memória para padrões recorrentes por área/usuário (fornecedores frequentes, preferências de consulta), sempre exigindo **confirmação humana (`confirmado_por`)** para prevenir *memory poisoning* e nunca alterando permissões automaticamente.
- **Dashboards operacionais:** painéis com volume de pedidos por departamento, principais motivos de escalonamento, tempo médio de resolução e taxa de reaproveitamento de apelidos.
- **Chat ao vivo Financeiro ↔ Departamento:** evoluir o campo atual `mensagem_solicitante` para troca bidirecional em tempo real quando houver necessidade de alinhamento rápido.
- **MCP Tools e Agente Embarcável:** expor operações de domínio já protegidas pela política (ex.: `buscar_comprovante`, `consultar_historico_solicitante`, `abrir_escalonamento`) via protocolo MCP ou *widget*/API embarcável para conectar Slack, Teams, WhatsApp e ERPs sem duplicar regras nem expor SQL direto.

---

## 3. Diretriz Técnica: *Fine-Tuning* entra agora?

- **Recomendação:** **Não priorizar no curto prazo** (alinhado ao [ADR 005](../adr/005-cascata-llm-e-aprendizado-sem-retreino.md)).
- **Por quê:** em agentes corporativos com regras rígidas e dados financeiros sensíveis, *fine-tuning* eleva custo de manutenção, dificulta versionamento/auditoria e traz risco de o modelo memorizar padrões incorretos. O melhor retorno técnico está em **política determinística + prompts versionados + memória estruturada (`aliases_aprendidos`) + *evals* contínuos**.
- **Quando reavaliar:** apenas em produção madura, com alto volume real e métricas comprovando que prompts, *few-shot* e cache atingiram um teto em tarefa específica de extração ou estilo — nunca para armazenar dados dinâmicos de pagamentos.

---

## 4. O que Falta para Rodar em Produção

| Frente | O que já existe hoje | O que falta para produção |
| :--- | :--- | :--- |
| **Banco de dados** | DuckDB local (`agente.duckdb`, `sandbox.duckdb`, `cache_llm.duckdb` e `:memory:`) isolado pela porta `RepositorioComprovantes`. | Migrar estado transacional (sessões, auditoria, escalonamentos, histórico) para **PostgreSQL** (concorrência multiusuário), mantendo **DuckDB / MotherDuck** para cargas analíticas e dashboards (ver [ADR 002](../adr/002-duckdb-como-banco-local.md)). |
| **Camada de LLM resiliente** | Cache persistente (`cache_llm.duckdb`), *timeouts* (`LLM_TIMEOUT_S`), tetos (`LLM_MAX_CHAMADAS`/`LLM_MAX_TOKENS`), limite de `2` HTTP/pedido (`validacao.py`), `OrcamentoRascunho` e fallback automático. | Gestão de credenciais em cofre (**Vault / KMS**), *rate limit* por usuário/departamento e telemetria centralizada de `tokens_cache` e custo por funcionalidade. |
| **Autenticação e observabilidade** | Identificação por chave oficial (`email`/`id_slack`), logs `structlog` sanitizados e `/saude`. | Autenticação corporativa real (**SSO / OAuth**) sem seleção manual de perfil, alertas operacionais e *traces* distribuídos livres de dados bancários. |
| **Teste sob carga** | `uv run agente sandbox --tamanho grande` (~150 mil linhas via `pyarrow`) e `725` testes automatizados. | Testes de carga **HTTP e WebSocket concorrentes** (ex.: k6/Locust) validando múltiplos usuários simultâneos, reconexão de WebSocket e latência p95/p99. |

---

## 5. Fundamentos de Engenharia de IA e Controle de Custos

- **Desenvolvimento Orientado à Avaliação (*EDD*):** nenhuma mudança de prompt, modelo ou fluxo vai para produção sem passar por suíte fixa de avaliação (acurácia, taxa de escalonamento, latência, custo e **0 violações** de privacidade).
- **Progressão Controlada (Regras → Contexto → *Fine-Tuning*):** código resolve o determinístico (`96,60%` nos `7.800` pedidos); prompt/contexto resolve a linguagem ambígua; *fine-tuning* fica como último recurso.
- **Execução sob Demanda (*Lazy*) e Poda de Contexto (anti-CAG):** toda ação assistiva no Financeiro roda apenas sob clique; nunca enviar histórico completo nem cadastros inteiros no prompt (apenas `Pedido.data_envio`, turno atual/últimos 2 turnos mascarados e *top-K* pré-filtrado).
- ***Data Flywheel* Seguro:** cada confirmação humana do Financeiro (`confirmado_por`) alimenta `aliases_aprendidos` e migra casos recorrentes para o motor determinístico de custo zero, mantendo a curva de custo por pedido **decrescente** ao longo do tempo.
- **Defesa em Profundidade:** validação de entrada → permissão *fail-closed* em código → saída estruturada validada → mascaramento/omissão de boleto antes de chegar ao usuário ou aos logs.
