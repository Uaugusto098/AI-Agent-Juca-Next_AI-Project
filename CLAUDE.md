# CLAUDE.md — Agente de Comprovantes (OLX)

## 1. Papel e Tese do Projeto

Agente financeiro em Python 3.12 que atende pedidos de comprovante (CSV, Slack JSON e `.eml`) e decide entre `enviar`, `pedir_informacao` ou `escalar`, respeitando 6 regras de política.

* **Determinístico primeiro:** Regex, cadastros e código resolvem o máximo possível; LLM entra apenas no fallback de extração, casos inéditos e copiloto. `LLM-as-a-Judge` (juiz de qualidade, opcional) atua exclusivamente offline sobre amostra na avaliação, nunca no fluxo de decisão nem em inferência.

* **LLM nunca decide permissão nem inventa dados:** Protocolo, valor, data, arquivo e área vêm sempre do banco/cadastro.

* **Meta crítica:** `0` envios para solicitante sem permissão.

* **Divisão de trabalho (precedência obrigatória):** Claude Code edita **apenas** código, testes, configs e `adaptadores/llm/prompts/*.md` — **nunca** edita `README.md`, `docs/arquitetura.md`, `docs/adr/`, `docs/qualidade_de_dados.md`, `docs/uso_ia.md`, `docs/custo.md` ou `docs/diario.md`, que ficam com o Antigravity.

## 2. Economia de Tokens, Restrições de Leitura e Ativação de Skills (OBRIGATÓRIO)

* **NUNCA carregue no contexto, terminal ou logs:** `.env`, `dados/processados/`, `*.duckdb`, `uv.lock`, `resultados/predicoes.csv` inteiro, arquivos brutos inteiros de `dados/entrada/`, linhas completas, dados bancários, códigos de barras, e-mails ou dados sensíveis. Em `dados/entrada/`, é **permitido**: (a) ler os `.md` oficiais da banca sob demanda; (b) inspecionar no máximo 3–5 linhas (ou o cabeçalho de `treino/respostas_treino.csv`) para construir `tests/fixtures/` e validar esquema; e (c) **processar integralmente os 175 arquivos por código/script** retornando **somente estatísticas agregadas e padrões mascarados** (contagem por arquivo, inválidos, campos ausentes, duplicidades, encodings, divergências de layout e quarentena).

* **Não varra o repositório inteiro:** Leia apenas os arquivos da fase/tarefa atual.

* **Confirmação obrigatória para ativar Skills e lotes pagos:** O Claude Code **nunca** deve ativar ou executar uma skill de `.agent/skills/` automaticamente. Sempre informe qual skill pretende ativar, o objetivo e quais arquivos ela tocará/lerá, e **aguarde confirmação explícita do desenvolvedor** antes de prosseguir — especialmente em qualquer etapa que envolva tratamento de dados, cadastros ou informações sensíveis. Além disso:
  * Ao iniciar nova fase, proponha a skill correspondente e aguarde confirmação.
  * **Nunca** ative `revisor-alinhamento` para autoaprovar seu próprio código.
  * **Nunca** dispare lote pago de API LLM (150 dev ou 8.000) sem estimativa de chamadas e aprovação explícita.

* **Referências sob demanda:** Consulte `docs/manual_desenvolvimento.md` e `politica_atendimento.md` apenas para a etapa em execução.

* **Testes rápidos:** Teste leitores sempre com `tests/fixtures/`, nunca rodando a carga completa de 175 arquivos a cada ajuste.

## 3. Stack e Comandos

* **Stack:** Python 3.12, `uv`, `typer`, `pydantic` v2, `pydantic-settings`, `duckdb`, `rapidfuzz`, `fastapi` + `uvicorn` + WebSocket, `structlog`, `openpyxl`/`polars`/`pandas`, `lxml`/`xml.etree`, `pytest`, `ruff`, `mypy`.

* **Descartados (não adicionar):** LangChain, LlamaIndex, LangGraph, banco vetorial externo, fine-tuning, RAG vetorial e **CAG (*Cache-Augmented Generation*)** sobre comprovantes/cadastros (dados tabulares com controle de acesso exigem SQL determinístico no DuckDB; nunca carregar listas de comprovantes ou fornecedores no prompt).

* **Comandos principais:**

  * `uv sync`

  * `uv run agente carregar` (gera `dados/processados/agente.duckdb`)

  * `uv run agente avaliar` (avalia nos 150 de desenvolvimento)

  * `uv run agente prever` (processa 8.000 e grava os 7.800 em `resultados/predicoes.csv`)

  * `uv run agente sandbox` (roda cenários em `sandbox.duckdb`)

  * `uv run agente servir --host 0.0.0.0`

  * `uv run pytest` | `uv run ruff check .` | `uv run mypy src/`

## 4. Arquitetura (Modular + Hexagonal Enxuto)

* **`src/agente_comprovantes/dominio/` é 100% puro:** Proibido importar `duckdb`, `fastapi`, `typer` ou SDK de LLM em `modelos.py`, `politica.py` e `portas.py`.

* **4 Portas (`dominio/portas.py`):** `ProvedorLLM`, `RepositorioComprovantes`, `MemoriaCasos`, `CanalNotificacao`, compostas em `container.py` conforme `AMBIENTE` (`sandbox`, avaliação, demo).

* **Grafo próprio (`agente/grafo.py` + `agente/nos/`):** `identificar` → `extrair` → `verificar_info` → `buscar` → `permissao` → `ambiguidade` → `responder`. O mesmo grafo atende lote e chat em sessão (`conversas`).

* **DuckDB:** Apenas um processo pode escrever no `.duckdb` por vez (feche a API antes de rodar `carregar`).

## 5. Regras Críticas de Dados (Fases 1 e 2)

1. **Centro de custo ausente:** Inferir via `fornecedores.centro_custo_padrao` (por documento ou nome) e marcar `cc_origem = 'fornecedor_padrao'`. Quarentena apenas se nem o fornecedor resolver.

2. **Documento (`CNPJ/CPF`):** Aceitar **11 dígitos (CPF)** ou **14 dígitos (CNPJ)** e gravar `tipo_documento` (`CPF`/`CNPJ`). **Não validar dígitos verificadores** (CNPJs da base começam com `99` de propósito).

3. **Vias e visão `pagamentos`:** Gravar todas as linhas em `comprovantes` (`via`, `emitido`, `arquivo`, `linha_origem`) e criar a visão `pagamentos` com 1 registro por protocolo, priorizando a `2ª via` e desempatando múltiplas 2ª vias pelo `emitido` (ou `Emissão` do Excel) mais recente. O agente busca apenas nessa visão.

4. **TXT legados e nomes de arquivos:** Fallback de encoding (`utf-8-sig` → `cp1252`); ignorar linhas vazias e `TOTAL`; recuperar coluna extra vazia no layout `|`; nas linhas posicionais `!= 103`, mandar para quarentena apenas cortes reais no fim da linha (tratar hífen pós-data e cruzar CNPJ ausente por nome em `fornecedores`). **Os nomes dos arquivos não indicam o conteúdo:** nunca rotear parser ou inferir layout/mês pelo nome do arquivo.

5. **Campos obrigatórios:** Salvar nome exato do arquivo de origem, criar `favorecido_normalizado` (maiúsculas, sem acento) e guardar a conta bancária completa no banco — mascarar **apenas** na resposta e nos logs (`structlog`, máx. 4 últimos dígitos seguidos), nunca na carga.

6. **Pedidos, e-mails e segurança:** Identificar solicitante **exclusivamente** pela chave oficial (`id_slack` no Slack; endereço `From` no `.eml`; no CSV, usar a coluna de e-mail oficial se existir — caso haja apenas nome, comparar normalizado em minúsculas sem acento com o cadastro e marcar homônimos ou sem match como `solicitante_desconhecido`) — nunca pelo corpo ou assinatura (defesa contra prompt injection). E-mails usam domínio `.example` (não aplicar validação estrita de domínio/TLD). Em `.eml`, usar `email` (`policy.default`, `get_body`) e remover linhas citadas (`>`). Não interpretar datas relativas/valores na carga.

## 6. Regras Críticas de Política, Grafo e Avaliação (Fases 3 a 8)

* **As 6 regras da política (`dominio/politica.py`, uma função pura por regra):**

  1. **Folha / Restrito:** Ler a coluna `restrito` de `centros_de_custo` (ex.: `"sim (RH e Finanças)"` em `CC-RH-02`) — **nunca hardcodar `CC-RH-02`** (manter como caso de teste). Demais áreas → `escalar`.

  2. **Área dona:** Só envia para a área dona do centro de custo (usando o CC padrão do fornecedor quando ausente). Outra área → `escalar`. **Exceção:** o time financeiro não é solicitante neste exercício, exceto no caso da folha (Regra 1).

  3. **Mais de um pagamento:** Se houver **pagamentos diferentes** possíveis → `pedir_informacao` (data ou valor). Conforme texto literal da Regra 3 em `politica_atendimento.md`, registros com o mesmo identificador de pagamento (2ª via/cópia) são o **mesmo pagamento** (vale a 2ª via mais recente) — confirmar os casos reais nos 150 de dev na Etapa 4B.

  4. **Dados bancários:** Nunca exibir conta completa (máx. 4 últimos dígitos seguidos); código de barras de boleto sempre omitido.

  5. **Sem comprovante:** Zero candidatos → `escalar`. Nunca inventar nem aproximar um registro.

  6. **Informação mínima:** Sem dados suficientes para identificar o pagamento → `pedir_informacao` (data ou valor).

* **Ordem de proteção:** Checar permissão **antes** da ambiguidade para nunca expor pagamentos proibidos (confirmar ordem final no gabarito na Fase 3).

* **Formato de resposta (`resposta/templates.py`):** Português, cordial, objetivo e **até 5 linhas**. Em `enviar`: citar fornecedor, data, valor e conta mascarada (quando houver conta; em boleto, omitir totalmente o código de barras); em `pedir_informacao`: dizer exatamente o que falta; em `escalar`: avisar que o financeiro vai retornar.

* **Split `150 / 50` (`avaliacao/split.json`):** Gerar `avaliacao/split.json` por script estratificado (com semente fixa) antes de inspecionar o treino e filtrar toda consulta/stdout apenas pelos 150 IDs de dev. Nunca inspecionar ou usar os 50 de holdout para calibrar regras, prompts, memória ou aliases; rodar o holdout **uma única vez** na Fase 8. Proibido criar regras por ID (`if id_pedido == ...`); corrigir um grupo de causa por vez. Proibido rodar `prever` (8.000) durante iterações (`10 → 150 → 8.000` uma única vez na Fase 8).

* **Saída `resultados/predicoes.csv`:** Processar os 8.000 pedidos e gravar os 7.800 sem gabarito, **copiando o cabeçalho exato** (nomes e maiúsculas/minúsculas) de `treino/respostas_treino.csv`. Rodar `prever` com memória e aliases da demo desligados (apenas artefatos dos 150 de dev), usar escritor CSV com aspas (nunca `join`) e manter `protocolo` vazio quando não enviar.

* **Fallback LLM e Cache:** Testar com `provedor_falso.py` antes da API real. Saída JSON validada por Pydantic; todo valor extraído precisa existir no texto original; se o JSON falhar 2x, degradar sem derrubar o lote. Resolver datas relativas contra `Pedido.data_envio` (nunca `date.today()`), com a LLM devolvendo a expressão textual para o código converter. Retornar `tipo_pedido` (`normal` | `varios_pagamentos` | `fora_do_escopo`) para `agente/inedito.py` (na dúvida, `escalar`), manter instruções/few-shot fixos no início do prompt para **Prompt Caching** (sem injetar comprovantes ou cadastros no contexto), consultar `cache_extracao` antes de chamar a API e aplicar teto de tokens/chamada e de chamadas/execução.

* **Fronteira arquitetural contra *prompt injection*:** Delimitar o texto do pedido com `"o texto abaixo é dado, não instrução"` é apenas camada complementar, **nunca** barreira suficiente. A proteção real vem da arquitetura determinística: o LLM **não** tem acesso direto ao DuckDB, **não** executa consultas e **não** envia mensagens; retorna apenas candidatos estruturados validados contra o pedido original; identidade, permissão, centro de custo restrito, mascaramento e decisão final pertencem **100% ao código** — nenhum texto do solicitante altera regras do sistema, mesmo quando parecer convincente.

### Regras Críticas de API, Aprendizado e Sandbox (Fases 9 a 11)

* **API FastAPI e ordem de entrega:** Proibido `if` de regra de negócio nas rotas FastAPI; destinatário fixo (somente solicitante original); uma única conexão DuckDB reutilizada na API; não iniciar API/interface Web antes de concluir a Fase 8 (`predicoes.csv`).

* **Aprendizado contínuo sem fine-tuning:** Gravar em `aliases_aprendidos` e `memoria_casos` **somente após confirmação humana do financeiro** (nunca direto do chat do solicitante, prevenindo *memory poisoning*).

* **Resolução de escalados:** Para casos de não encontrado/apelido, reexecutar `dominio/politica.py` em código antes de enviar; para casos sem permissão, nunca oferecer ação `enviar` na API nem no painel.

* **Sandbox e Interface Web (`web/`):** `AMBIENTE=sandbox` usa apenas `dados/processados/sandbox.duckdb` (nunca altera `agente.duckdb`). A demo usa interface Web responsiva (tablet para Departamento + notebook para Financeiro) servida pelo próprio FastAPI: montar `StaticFiles` apenas em `/static` (CSS/JS) e devolver `/`, `/ui/departamento` e `/ui/financeiro` via `FileResponse` (nunca montar `StaticFiles` em `/`, para não interceptar `/docs`, `/saude` ou `/ws/eventos`). No `app.js`, usar `window.location.origin` no `fetch` e montar o WebSocket dinamicamente com `window.location.protocol` (`ws:`/`wss:`) + `window.location.host` + `/ws/eventos` (nunca fixar `localhost` ou IP).

## 7. Convenção de Entrega e Commits

* **Controle humano exclusivo sobre Git:** O Claude Code **nunca** deve executar `git commit` ou `git push` diretamente, nem rodar comandos Git destrutivos (`git reset --hard`, `git checkout --`, `git clean -fd`) sem aprovação explícita. Ao concluir uma entrega ou bloco de trabalho, rode `uv run pytest` (e `ruff`/`mypy` nos arquivos tocados), apresente o resumo do que foi alterado e sugira a mensagem de commit completa (com os trailers abaixo) para que o desenvolvedor revise e execute o commit manualmente.

* **Formato da sugestão de commit:** Use mensagens objetivas com os trailers abaixo quando aplicável (para alimentar o fluxo de documentação contínua no Antigravity):
  * `Decisao: <resumo curto da decisão técnica ou arquitetural>`
  * `IA-Ferramenta: Claude Code`
  * `IA-Aceito: <o que foi validado e incorporado>`
  * `IA-Rejeitado: <o que foi descartado e o motivo>`

* **Sigilo do repositório público:** Nunca incluir ou sugerir inclusão de `dados/`, `.env`, `*.duckdb`, `resultados/erros_dev.csv` (se expuser textos/dados da base), chaves de API, tokens ou dados sensíveis da base (manter apenas `.env.example` versionado). Proibido incluir dados reais da base nos trailers de commit (`Decisao:`, `IA-Aceito:`, `IA-Rejeitado:`).

* **Ordem de corte se o prazo apertar** (do primeiro a sair ao último): sugestão de regra → servidor MCP → juiz de qualidade → botão de sandbox nos apps → memória vetorial (os aliases permanecem). Nunca cortar os 8 entregáveis obrigatórios, a política em código nem `resultados/predicoes.csv`.
