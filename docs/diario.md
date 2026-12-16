# Diário de Desenvolvimento com IA (`docs/diario.md`)

Registro cronológico e técnico, organizado por fase, dos prompts enviados, revisões de alinhamento e decisões validadas ao longo da construção do **Agente de Comprovantes (OLX)**.

> **Convenção de registro:** horários no fuso de Brasília (`UTC-3`), referentes ao envio do prompt e à entrega da resposta no fluxo de apoio/revisão (Antigravity) que alimenta a execução em blocos no Claude Code. Nenhum dado sensível ou registro bruto da base é exposto neste documento.

---

## Visão Geral das Fases

| Fase | Escopo Principal | Status | Janela (`UTC-3`) | Evidência / Validação |
| :--- | :--- | :--- | :--- | :--- |
| **Pré-Fase 1** | Governança, `CLAUDE.md`, skills e revisão *AI Engineering* | Concluída | 14/12 `23:11` – `23:43` | 4 lacunas fechadas + vulnerabilidades operacionais mitigadas |
| **Fase 1 (1A + 1B)** | Setup `src/`, leitores (`XML`/`TXT`/`Excel`), normalização, quarentena e carga DuckDB | Concluída | 15/12 `00:33` – `02:08` | `56` testes, `ruff`/`mypy` limpos, `145.426` válidos, `143.620` pagamentos, quarentena `3,05%` |
| **Fase 2 (2A + 2B + 2C)** | Cadastros oficiais, leitores canônicos de pedidos (`CSV`/`Slack`/`.eml`) e carga integrada | Concluída | 15/12 `08:08` – `12:54` | `8.000` pedidos (`100%` identificados), `200/200` gabarito vinculados, `0` áreas faltantes, idempotente |
| **Fase 3 (3A + 3B)** | Split estratificado `150 dev / 50 holdout` e estudo controlado de `dev` | Concluída | 15/12 `12:54` – `16:37` | `avaliacao/split.json` (`75/25`, `38/12`, `37/13`), `estudo_dev.py` (`0` holdout), `75/75` 2ª via |
| **Fase 4 (4A + 4B)** | Contratos do domínio, 4 portas e as 6 regras puras (`politica.py`) | Concluída | 15/12 `16:54` – `17:52` | `170` testes (`25` contratos + `59` política), domínio 100% puro, `ruff`/`mypy` limpos |
| **Fase 5 (5A + 5B + 5C)** | Mascaramento, templates, auditoria, `RepositorioDuckDB`, 7 nós e grafo completo | Concluída | 15/12 `18:07` – `18:44` | `341` testes, amostra real `10` de `dev` (`0` vazamentos, `10` linhas em `auditoria`) |
| **Fase 6 (6A + Otimização)** | Motor de avaliação nos `150` de `dev`, baseline Rodada 0 e cache do catálogo | Concluída | 15/12 `19:07` – `19:24` | `0` envios indevidos, acurácia `94,67%` (`142/150`), `100%` sem LLM, `70,9 s → 17 s` |
| **Fase 7 (7C — 1º Teste LLM)** | Fallback LLM (`gemini-3.5-flash-lite`, `extracao_v1`) + prova de cache em `150` de `dev` | Concluída | 15/12 `20:40` | **`98,00%`** (`+3,33 p.p.`), `0` envios indevidos, `95,33%` sem LLM (`7` chamadas), `7/7` cache hits |
| **Fase 8 (8A + 8B — Oficial)** | Validação oficial no holdout (`50`) e geração de `resultados/predicoes.csv` (`7.800`) | Concluída | 15/12 `21:04` – `23:38` | Holdout **`98,00%`** (`0` overfitting vs. `dev`), **`0`** envios indevidos; `predicoes.csv` `7.800` linhas (`96,60%` sem LLM, `0` violações) |

---

## Pré-Fase 1 — Governança, Alinhamento do `CLAUDE.md` e Segurança Operacional

**Objetivo técnico:** estabelecer contratos claros de leitura, sigilo, economia de tokens e divisão de responsabilidades antes de iniciar a implementação, evitando retrabalho e vazamento de dados durante o uso do Claude Code.

### Registro de Prompts e Respostas

| Data | Hora Prompt | Hora Resposta | Fluxo | Pedido / Foco | Resultado e Decisão Técnica |
| :--- | :--- | :--- | :--- | :--- | :--- |
| 14/12 | `23:11:39` | `23:12:10` | Revisão (`revisor-alinhamento`) | Auditar `CLAUDE.md` inicial contra política de 6 regras, layouts, manual e skills | Regras de negócio alinhadas; identificadas **4 lacunas** (`.env` fora da lista de proibição, `typer` em `dominio/`, mascaramento em `structlog` e isolamento de `predicoes.csv` sem dados da demo). |
| 14/12 | `23:43:44` | `23:43:59` | Revisão *red-team* (`revisor-alinhamento` + Chip Huyen) | Cruzar `CLAUDE.md` com todas as 6 skills e os 5 pilares de *AI Engineering* buscando vulnerabilidades em execução | Mapeados riscos de *data leakage* do holdout via `stdout`, deadlock de amostragem em `dados/entrada/`, omissão total de código de barras em boletos, proteção contra *memory poisoning* (aprendizado só pós-aprovação humana), reexecução de `politica.py` na resolução de escalados e 3 conflitos em `docs/qualidade_de_dados.md`. |

### Pontos Técnicos Consolidados
- **Divisão de responsabilidades:** Claude Code edita exclusivamente código, testes, configs e `adaptadores/llm/prompts/*.md`; documentação contínua (`docs/*.md`, `README.md`, ADRs) permanece no Antigravity.
- **Travas de governança e custo:** ativação de skills apenas mediante confirmação explícita, proibição de autoaprovação via `revisor-alinhamento`, proibição de lotes pagos de LLM sem estimativa e aprovação, e `LLM-as-a-Judge` restrito a avaliação offline sobre amostra.
- **Proteção contra *data leakage*:** bloqueio de leitura completa de arquivos brutos em `dados/entrada/` (permitindo no máximo 3–5 linhas/cabeçalho para fixtures) e separação estrita `150 dev / 50 holdout`.

---

## Fase 1 — Ingestão, Normalização, Qualidade e Carga de Comprovantes no DuckDB

**Objetivo técnico:** construir parsers tolerantes a falhas para os 175 arquivos legados (`100 XML`, `50 TXT`, `25 Excel`), aplicar normalização determinística e contrato Pydantic (`Comprovante`), isolar defeitos irrecuperáveis em quarentena e gerar a visão deduplicada `pagamentos` no DuckDB.

### Registro de Prompts e Respostas

| Data | Hora Prompt | Hora Resposta | Fluxo | Pedido / Foco | Resultado e Decisão Técnica |
| :--- | :--- | :--- | :--- | :--- | :--- |
| 15/12 | `00:33:04` | `00:33:04` | Revisão de plano (Etapa 1A) | Auditar plano de setup (`src/agente_comprovantes/`) e leitores brutos (`XML`, `TXT`, `Excel`) | **APROVADA / CONFORME** — detecção de layout por conteúdo (nunca pelo nome do arquivo), `lxml.iterparse` sem XXE/rede, `openpyxl` (`read_only`, `data_only`), fixtures sintéticas neutras. |
| 15/12 | `00:42:44` | `00:43:03` | Revisão de código (Etapa 1A) | Auditar `tipos.py`, `leitor_{txt,xml,excel}.py` (8 testes, `ruff`/`mypy` limpos) e decidir teste nos 175 arquivos reais | **APROVADA / CONFORME.** Descoberta empírica: coluna `Emissão` no Excel guarda a **via** (`1ª`/`2ª via`), não timestamp — definido fallback determinístico quando `emitido` for `None`. Autorizada contagem agregada (sem dados brutos) nos 175 arquivos. |
| 15/12 | `00:49:45` | `00:49:46` | Revisão de diagnóstico (Etapa 1A) | Avaliar contagem real (`3.131` registros perdidos em 7 XMLs malformados, `200` TXT sem protocolo, posicionais em branco) e 4 correções propostas | **APROVADAS** as 4 correções antes da 1B e antes do commit: reler XML malformado elemento a elemento (descartando parciais para não duplicar), ancorar posicional aceitando data/valor em branco como `None`, rejeitar protocolo vazio no TXT e investigar `colunas_incorretas` apenas com formatos mascarados. |
| 15/12 | `01:05:19` | `01:05:30` | Revisão estrutural (pré-commit 1A) | Conferir organização do repositório (`tests/fixtures/`, `README.MD`, `scripts_testes/`, `resultados/`, esqueleto antigo na raiz) e gerar prompt de limpeza | Confirmadas todas as pendências em disco; gerado prompt cirúrgico de consolidação sem tocar na lógica dos leitores. |
| 15/12 | `01:13:55` | `01:13:55` | Revisão pós-limpeza (Etapa 1A) | Validar remoção do esqueleto vazio (0 bytes) na raiz, limpeza de stubs em `tests/fixtures/`, `README.md`, `scripts_testes/` no `.gitignore` e `resultados/.gitkeep` | **APROVADA / CONFORME** — repositório pronto para `git init` e commit da Etapa 1A. |
| 15/12 | `01:20:14` / `01:21:17` | `01:20:24` / `01:21:18` | Revisão de prompt (Etapa 1B) | Revisar prompt de normalização, contrato `Comprovante`, `fornecedor_padrao`, carga DuckDB e CLI `uv run agente carregar` | **3 ajustes cirúrgicos aplicados:** fallback determinístico de 2ª via no Excel (`emitido` nulo), inclusão de `duckdb`/`typer`/`pydantic-settings` no `pyproject.toml`, e conversão posicional (`÷ 100`, protocolo sem hífen e cruzamento de CNPJ ausente por nome). |

### Pontos Técnicos Consolidados (Fase 1 Concluída)
- **Arquitetura de ingestão:** separação limpa entre extração bruta (`tratamento/comprovantes/`), normalização determinística (`tratamento/normalizacao.py`), validação/enriquecimento (`tratamento/qualidade.py`) e carga transacional única em lote com `pyarrow` (`tratamento/carga.py` + `cli.py`).
- **Visão `pagamentos`:** deduplicação por protocolo usando `QUALIFY row_number() OVER (PARTITION BY protocolo ORDER BY via DESC, emitido DESC NULLS LAST, arquivo, linha_origem, aba NULLS FIRST) = 1`.
- **Resultados reais consolidados (idempotentes em 2 execuções):**
  - **Total lido:** `150.440` registros (`49.993` XML, `50.142` TXT, `50.305` Excel).
  - **Válidos em `comprovantes`:** `145.426` (`143.620` protocolos únicos na visão `pagamentos`).
  - **Quarentena:** `4.575` (`3,05%`, reduzida de `3,7%` após recuperar `953` CCs válidos sem hífen/prefixo `CC-` e reclassificar `78` posicionais de 103 chars sem protocolo).
  - **Ignorados (rodapés/vazios/abas auxiliares):** `439`.
  - **Enriquecimento e contrato:** `1.498` CCs inferidos via `fornecedor_padrao`; `145.326` CNPJs e `100` sem documento (suporte a CPF de 11 dígitos preservado no contrato de `modelos.py`/`normalizacao.py`).
  - **Qualidade de código:** `56` testes passando, `ruff` e `mypy` limpos.

---

## Fase 2 — Cadastros Oficiais e Pedidos Canônicos (`CSV`, `Slack JSON`, `.eml`)

**Objetivo técnico:** unificar os três canais de solicitação (`3.000 CSV`, `3.000 Slack`, `2.000 .eml`) em um único modelo canônico `Pedido`, vincular solicitantes exclusivamente por chaves oficiais (defesa contra *prompt injection*) e carregar cadastros + `gabarito_treino` na mesma transação idempotente do DuckDB.

### Registro de Prompts e Respostas

| Data | Hora Prompt | Hora Resposta | Fluxo | Pedido / Foco | Resultado e Decisão Técnica |
| :--- | :--- | :--- | :--- | :--- | :--- |
| 15/12 | `08:08:58` | `08:09:53` | Alinhamento de contexto | Consolidar tudo o que foi entregue até a Fase 1 e mapear próximos passos | Estado do código revisado (`src/agente_comprovantes/` e `tests/`); confirmado que `tratamento/pedidos/`, `agente/` e `dominio/politica.py` eram os próximos alvos. |
| 15/12 | `08:16:35` | `08:17:22` | Geração de prompts (Fase 2) | Quebrar a Fase 2 em blocos executáveis para o Claude Code com padrão XML e autorização da skill `ingestao-qualidade-dados` | Fase 2 estruturada em **3 subfases**: **2A** (modelos + cadastros), **2B** (leitores canônicos de pedidos) e **2C** (carga integrada no DuckDB + validação). |
| 15/12 | `08:28:14` | `08:28:19` | Revisão de código (Etapa 2A — `revisor-alinhamento`) | Auditar `dominio/modelos.py`, `tratamento/cadastros.py` e `tests/test_cadastros.py` (11 testes; 67 no total) | **APROVADA / CONFORME** — domínio 100% puro, `CentroCusto.e_restrito` dinâmico, `Solicitante` aceitando `.example`, `IndiceSolicitantes` bloqueando homônimos/duplicados e `areas_sem_centro_custo` validando integridade. |
| 15/12 | `09:16:28` | `09:16:34` | Liberação de bloco (2A → 2B) | Validar avanço para o Prompt 2 (Etapa 2B) | Liberado com **2 ajustes finos** no Prompt 2B para alinhar exatamente ao contrato da 2A: `solicitante_id=None` para desconhecido e reutilização direta de `IndiceSolicitantes`. |
| 15/12 | `09:21:40` | `09:21:46` | Revisão de código (Etapa 2B — `revisor-alinhamento`) | Auditar `leitor_csv.py`, `leitor_slack.py`, `leitor_eml.py` e `test_leitores_pedidos.py` (9 testes) | **APROVADA / CONFORME** — identificação estrita por chave oficial (`email` no CSV sem fallback por nome quando a coluna existe, `user` no Slack, `From.addresses` único no `.eml`), remoção de citações `>`, conversão de timestamps para `FUSO_BRASILIA` (`UTC-3`) e testes de defesa contra *prompt injection* nos 3 canais. |
| 15/12 | `09:24:54` | `09:24:54` | Liberação de bloco (2B → 2C) | Confirmar aderência do Prompt 3 (Etapa 2C) após a 2B | Confirmado — alinhado à contagem `solicitante_id IS NOT NULL` vs. `IS NULL` no DuckDB. |
| 15/12 | `12:31:50` | `12:31:55` | Revisão de código (Etapa 2C — `revisor-alinhamento`) | Auditar `tratamento/carga.py`, `tests/test_carga.py` e resumo agregado da base real | **APROVADA / CONFORME** — transação única idempotente, `ResumoCarga` sem vazamento de dados brutos, `100%` dos critérios da Fase 2 atendidos. |
| 15/12 | `12:51:47` | `12:51:47` | Alinhamento conceitual (Regra 1) | Definir enquadramento correto da leitura dinâmica da coluna `restrito` | Registrado como **generalização defensiva** (atende `CC-RH-02` e futuros centros restritos sem sugerir erro no enunciado oficial). |
| 15/12 | `12:54:22` | `12:54:36` | Fechamento da Fase 2 + Geração da Fase 3 | Validar checklist final da Fase 2 e estruturar a Fase 3 em blocos | **Fase 2 encerrada.** Gerados os prompts da Fase 3 (**3A**: split 150/50; **3B**: estudo controlado dos 150 de dev). |

### Pontos Técnicos Consolidados (Fase 2 Concluída)
- **Segurança contra *prompt injection* na ingestão:** identidade e área do solicitante vêm exclusivamente da chave oficial de cada canal cruzada com `solicitantes` (`id_slack`, endereço único de `From`, ou `email` oficial do CSV); corpo do texto, assinaturas e nomes de exibição são ignorados para identificação.
- **Texto bruto preservado:** nenhuma interpretação de valores ou datas relativas ocorre na carga (responsabilidade exclusiva do nó `extrair` na Fase 5), preservando `Pedido.data_envio` em `UTC-3`.
- **Resultados reais consolidados (idempotentes em 2 execuções via `cmp`):**
  - **Cadastros:** `54` centros de custo (com `restrito`), `1.805` fornecedores, `24` solicitantes e `200` registros em `gabarito_treino`.
  - **Pedidos:** `8.000` linhas (`3.000` CSV, `3.000` Slack, `2.000` `.eml`), `0` `id_pedido` duplicados, `100%` de solicitantes identificados por canal (`0` desconhecidos), `200/200` IDs do gabarito vinculados em `pedidos` e `0` áreas de solicitantes sem centro de custo dono.

---

## Fase 3 — Estudo do Gabarito e Isolamento de Holdout

**Objetivo técnico:** criar a partição estratificada imutável `150 dev / 50 holdout` antes de inspecionar justificativas do gabarito (eliminando *data leakage*) e extrair exclusivamente dos `150` de `dev` a ordem definitiva das 6 regras e o contrato exato de saída de `predicoes.csv`.

### Registro de Prompts e Respostas

| Data | Hora Prompt | Hora Resposta | Fluxo | Pedido / Foco | Resultado e Decisão Técnica |
| :--- | :--- | :--- | :--- | :--- | :--- |
| 15/12 | `13:12:52` | `13:12:58` | Revisão de código (Etapa 3A — `revisor-alinhamento`) | Auditar `avaliacao/split.py`, `tests/test_split.py` (6 testes) e geração de `avaliacao/split.json` | **APROVADA / CONFORME** — função pura determinística (semente `42`, método do maior resto), `ler_gabarito` em modo `read_only` lendo apenas `id_pedido` e `acao`, trava contra sobrescrita e proporção exata 3:1 sem expor IDs de holdout. |
| 15/12 | `13:34:18` | `13:34:18` | Revisão de sigilo (Etapa 3A — `revisor-alinhamento`) | Avaliar se `avaliacao/split.json` pode ficar versionado no repositório público | **APROVADA / CONFORME** — zero dados sensíveis (apenas semente, contagens e IDs), garantindo reprodutibilidade auditável na banca; disciplina mantida para nunca consultar os 50 IDs de holdout até a Fase 8. |
| 15/12 | `13:36:39` | `13:36:39` | Liberação de bloco (3A → 3B) | Validar conclusão da 3A e gerar prompt refinado da Etapa 3B | Prompt XML da **Etapa 3B** liberado (`avaliacao/estudo_dev.py` com leitura `read_only` filtrando estritamente pelos `150` IDs de `dev` para responder às pendências `a–f`). |
| 15/12 | `16:33:54` | `16:34:02` | Revisão de código e decisões (Etapa 3B — `revisor-alinhamento`) | Auditar `avaliacao/estudo_dev.py` e definir 2 pontos antes da Fase 4 (`protocolo`/`arquivo` fora de `enviar` e colunas do `predicoes.csv`) | **APROVADA / CONFORME.** Confirmado `0` IDs de holdout acessados e `75/75` de batimento de `arquivo` com a visão `pagamentos`. Decisões fechadas: (1) manter `protocolo`/`arquivo` vazios quando `acao != "enviar"` (evitando vazamento de pagamento proibido); (2) manter exatamente as 5 colunas do treino (`id_pedido,acao,protocolo,arquivo,motivo`) em `predicoes.csv`, mantendo `resposta_rascunho` no agente/API/juiz offline. |
| 15/12 | `16:37:20` | `16:37:20` | Validação cruzada com `.md` da banca | Confrontar as 2 decisões com `politica_atendimento.md`, `dicionario_layouts.md` e `README.md` da base | Confirmado que manter `protocolo`/`arquivo` vazios fora de `enviar` é mais fiel à política de sigilo e manter o cabeçalho exato de 5 colunas evita quebrar o avaliador da banca. |
| 15/12 | `17:14:38` | `17:28:29` | Refinamento de governança (`CLAUDE.md`) | Avaliar 3 pontos externos (Regra 3 / 2ª via, processamento programático agregado vs. leitura bruta e fronteira arquitetural contra *prompt injection*) e aplicar no `CLAUDE.md` | Confirmado que a Regra 3 em `politica_atendimento.md` já respalda literalmente a distinção *pagamentos diferentes* vs. *2ª via/cópia do mesmo protocolo* (Fases 1–3 mantidas intactas). Atualizado `CLAUDE.md` (Seção 2 e Seção 6). |

### Pontos Técnicos Consolidados (Fase 3 Concluída)
- **Split estratificado (`avaliacao/split.json`, semente `42`):** `enviar` `75/25`, `pedir_informacao` `38/12`, `escalar` `37/13` (Total `150` dev / `50` holdout, disjuntos e protegidos contra sobrescrita).
- **Estudo controlado de `dev` (`avaliacao/estudo_dev.py`):** `0` IDs de holdout acessados; confirmada a ordem das regras (identificação → informação mínima → busca → permissão antes de ambiguidade → envio), tolerância `±R$ 50` para valores `"X mil"` e batimento `75/75` de `pagamentos` (2ª via vence).
- **Decisões de contrato:** `protocolo`/`arquivo` sempre vazios fora de `enviar` e cabeçalho exato de 5 colunas em `resultados/predicoes.csv`.

---

## Fase 4 — Domínio Puro, Portas e as 6 Regras da Política

**Objetivo técnico:** isolar 100% da política de permissão e dos contratos de dados em `src/agente_comprovantes/dominio/` como funções puras (sem DuckDB, FastAPI, Typer ou SDK de LLM), garantindo `0` envios sem permissão por construção.

### Registro de Prompts e Respostas

| Data | Hora Prompt | Hora Resposta | Fluxo | Pedido / Foco | Resultado e Decisão Técnica |
| :--- | :--- | :--- | :--- | :--- | :--- |
| 15/12 | `16:54:25` | `16:54:26` | Revisão de plano (Fase 4 — `revisor-alinhamento`) | Auditar plano de `dominio/{modelos,portas,politica}.py`, conferência de `tipo_documento`/folha (`0` CPFs reais na base) e autorização da skill `dominio-politica-regras` | **APROVADA / CONFORME** — confirmada pureza do domínio, suporte a `documento=None`, invariante em `Decisao` e leitura dinâmica da coluna `restrito`. |
| 15/12 | `17:34:20` | `17:34:25` | Revisão de código (Etapa 4A — `revisor-alinhamento`) | Auditar `dominio/modelos.py`, `dominio/portas.py` e `tests/test_dominio_contratos.py` (25 testes) | **APROVADA / CONFORME** — `Decisao` impõe por construção `protocolo`/`arquivo` apenas em `enviar` e limite de 5 linhas em `resposta_rascunho`; `Pagamento` valida coerência de `tipo_documento`; `MemoriaCasos` exige `confirmado_por` contra *memory poisoning*. `mypy` limpo em 33 arquivos. |
| 15/12 | `17:52:22` | `17:52:31` | Revisão de código (Etapa 4B — `revisor-alinhamento`) | Auditar `dominio/politica.py` e `tests/test_politica.py` (59 testes; 170 no total) | **APROVADA / CONFORME** — 6 funções puras + `decidir(...)` sem código de centro de custo fixo (validado por teste lendo o arquivo), permissão aplicada antes da ambiguidade, `mascarar_conta`/`omitir_boleto` conformes à Regra 4 e CC ausente do cadastro escalado por segurança. |

### Pontos Técnicos Consolidados (Fase 4 Concluída)
- **Contratos blindados por construção:** `Decisao` impede vazamento de `protocolo`/`arquivo` fora de `enviar` e limita `resposta_rascunho` a 5 linhas; `MemoriaCasos` exige `confirmado_por` nas gravações.
- **Política como código (`dominio/politica.py`):** zero I/O, zero hardcode de `CC-RH-02` (`CC-RH-02` e centro fictício `CC-JUR-99` cobertos em testes), defesa contra *prompt injection* validada e `170` testes passando com `ruff` e `mypy` limpos.

---

## Fase 5 — Grafo Determinístico (Sem LLM), Mascaramento, Auditoria e Repositório

**Objetivo técnico:** implementar o agente determinístico completo (7 nós desacoplados, executor do grafo, extração via regex + `rapidfuzz`, templates de até 5 linhas, logs JSON mascarados e adaptador `RepositorioDuckDB`) e validar em amostra real de 10 pedidos de `dev`.

### Registro de Prompts e Respostas

| Data | Hora Prompt | Hora Resposta | Fluxo | Pedido / Foco | Resultado e Decisão Técnica |
| :--- | :--- | :--- | :--- | :--- | :--- |
| 15/12 | `18:07:10` | `18:07:15` | Revisão de código (Etapa 5A — `revisor-alinhamento`) | Auditar `resposta/{mascaramento,templates}.py`, `auditoria.py`, `adaptadores/repositorio/duckdb.py` e 32 novos testes (202 no total) | **APROVADA / CONFORME** — `structlog` JSON mascarado poupando `id_pedido`/`protocolo`/`arquivo`, templates de até 5 linhas sem vazamento, `RepositorioDuckDB` lendo exclusivamente a visão `pagamentos` (e retornando vazio sem critério de busca). Inclusão de `structlog` no `pyproject.toml`/`uv.lock` aprovada. |
| 15/12 | `18:34:55` | `18:35:02` | Revisão de código (Etapa 5B — `revisor-alinhamento`) | Auditar `agente/estado.py`, os 7 nós em `agente/nos/` e 106 novos testes (`test_extracao.py` + `test_nos.py`; 308 no total) | **APROVADA / CONFORME** — datas relativas resolvidas contra `pedido.data_envio` (nunca data atual), tolerância de valor apenas na leitura do pedido (nunca aproximando registro), `rapidfuzz` conservador (corte `88`) e `permissao` antes de `ambiguidade`. |
| 15/12 | `18:44:15` | `18:44:20` | Revisão de código (Etapa 5C — `revisor-alinhamento`) | Auditar `agente/grafo.py`, `container.py`, `agente amostra --limite 10` e 33 novos testes (341 no total) | **APROVADA / CONFORME** — sequência fixa dos 7 nós, conexão DuckDB única, detector `houve_vazamento` e amostra real nos 10 primeiros pedidos de `dev` (`5 enviar`, `4 pedir_informacao`, `1 escalar`, `0` vazamentos, `10` linhas em `auditoria`, `0` acesso ao holdout). |

### Pontos Técnicos Consolidados (Fase 5 Concluída)
- **Grafo próprio e auditoria:** executor enxuto sobre os 7 nós (`identificar → extrair → verificar_info → buscar → permissao → ambiguidade → responder`), 1 linha por pedido na tabela `auditoria` (`INSERT OR REPLACE`) e logs JSON mascarados via `structlog`.
- **Qualidade:** `341` testes passando (incluindo testes com repositório em memória sem DuckDB), `ruff` e `mypy` limpos.

---

## Fase 6 — Avaliação nos 150 de `dev`, Otimização e Decisão Estratégica

**Objetivo técnico:** medir o baseline determinístico (`100%` sem LLM) nos `150` pedidos de `dev` com isolamento total do holdout, agrupar erros por causa e calibrar performance sem introduzir fragilidade ou falsos positivos.

### Registro de Prompts e Respostas

| Data | Hora Prompt | Hora Resposta | Fluxo | Pedido / Foco | Resultado e Decisão Técnica |
| :--- | :--- | :--- | :--- | :--- | :--- |
| 15/12 | `19:07:23` | `19:07:29` | Revisão de código e baseline (Etapa 6A — `revisor-alinhamento`) | Auditar `avaliacao/avaliar.py`, `cli.py` (`agente avaliar`), `test_avaliar.py` (22 testes) e resultados da Rodada 0 | **APROVADA / CONFORME** — baseline forte: **`0` envios indevidos**, acurácia geral **`94,67%` (`142/150`)**, **`100%` sem LLM**, `0` violações de integridade e apenas `8` erros (todos de `extracao`: `6` fornecedores fora do cadastro + `2` grafias erradas). Tempo inicial `70,9 s` (~90% no fuzzy). |
| 15/12 | `19:24:38` | `19:24:39` | Revisão da decisão estratégica e otimização (Fase 6 — `revisor-alinhamento`) | Validar otimização do cache do catálogo em `extrair.py` e decisão de **não** relaxar o fuzzy (`88`) nem criar regras por molde de frase para os 8 erros | **APROVADA / CONFORME** — cache do catálogo reduziu `agente avaliar` de **`70,9 s` para `17 s`** mantendo exatamente `0` envios indevidos e `94,67%` de acurácia. Decisão registrada para evitar regressões futuras: manter o corte `88` intacto e delegar os `8` casos de extração ao **fallback LLM (Fase 7)** e **aliases aprendidos (Fase 10)**. |

### Pontos Técnicos Consolidados (Fase 6 Concluída)
- **Métricas da Rodada 0 (150 `dev`, `100%` determinístico / sem LLM):**
  - **Envios indevidos:** `0`
  - **Acurácia geral:** `94,67%` (`142/150`)
  - **Por ação:** `enviar` (P=`1,00` · R=`0,973` · F1=`0,987`), `pedir_informacao` (P=`0,826` · R=`1,00` · F1=`0,905`), `escalar` (P=`1,00` · R=`0,838` · F1=`0,912`)
  - **Protocolo e arquivo corretos em `enviar` (`n=75`):** `97,33%` / `97,33%`
  - **Integridade de saída:** `0` violações (≤ 5 linhas, conta mascarada, zero código de barras)
  - **Performance:** `70,9 s` → **`17 s`** após cache do catálogo em `extrair.py` (ganho de ~`4,1x`, dentro da meta `< 60 s`).
- **Decisão preventiva de engenharia:** os `8` erros restantes (`resultados/erros_dev.csv`, todos de `extracao`) não foram "remendados" com heurísticas frágeis nem relaxamento do corte fuzzy (`88`), evitando risco de falso positivo em `8.000` pedidos; eles formam o conjunto exato de candidatos para a **Fase 7 (Fallback LLM com `provedor_falso.py` primeiro, `cache_extracao` e `agente/inedito.py`)**.

---

## Fase 7 — Fallback LLM e Primeiro Teste Real (Etapa 7C)

**Objetivo técnico:** validar o primeiro teste real com LLM no fallback de extração (`extracao_v1`) nos `150` pedidos de `dev` com teto de orçamento (`LLM_MAX_CHAMADAS=15`) e comprovar o funcionamento do cache (`cache_llm.duckdb`).

### Registro de Prompts e Respostas

| Data | Hora Prompt | Hora Resposta | Fluxo | Pedido / Foco | Resultado e Decisão Técnica |
| :--- | :--- | :--- | :--- | :--- | :--- |
| 15/12 | `20:40:09` | `20:40:09` | Registro de medição (Etapa 7C — **1º teste real com LLM**) | Consolidar medição `--com-llm` nos `150` de `dev` (`gemini-3.5-flash-lite`, `extracao_v1`) e prova de cache | **Acurácia subiu de `94,67%` para `98,00%` (`+3,33 p.p.`)** mantendo **`0` envios indevidos** e `0` violações de integridade, com apenas **`4,67%` (`7/150`)** acionando LLM. Cache validado na Rodada 2 (`0` chamadas novas, `7` `cache_hits`, tempo `38,6 s → 18,7 s`). |

### Pontos Técnicos Consolidados (1º Teste Real com LLM)
- **Baseline Fase 6 (`--sem-llm`) vs. Fase 7C (`--com-llm`, `gemini-3.5-flash-lite`):**
  - Acurácia geral: `94,67%` → **`98,00%`** (`37/37` `escalar` corretos; `6` casos de `escalar` recuperados).
  - Envios indevidos / integridade: **`0`** / **`0` violações**.
  - Protocolo e arquivo em `enviar` (`n=75`): `97,33%` (`73/75`, estável).
  - `% sem LLM`: `100%` → **`95,33%`** (`7` pedidos no fallback).
  - Erros restantes: `8` → **`3`** (`2` `extracao` que não passam pelo fallback + `1` efeito colateral `pedir_informacao → escalar` pela Regra 5).
  - Tempo total: `17,2 s` (sem LLM) → `38,6 s` (Rodada 1, cache frio) → **`18,7 s`** (Rodada 2, `7/7` cache hits).
- **Decisões operacionais e projeção de consumo:**
  - Google Gemini usado no lugar do Ollama (offline); `gemini-2.5-flash-lite` descartado por `404` (sem custo/gravação no cache) e substituído por `gemini-3.5-flash-lite` com chave apenas no `.env`.
  - **Tokens médios/chamada:** `806` entrada / `40` saída (`5.642` / `281` no total). Projeção em `8.000` pedidos (`4,67%` fallback): **`~373` chamadas** (`~301 mil` tokens de entrada / `~15 mil` de saída).

---

## Fase 8 — Validação Oficial no Holdout (`50`) e `resultados/predicoes.csv` (`7.800`)

**Objetivo técnico:** validar a generalização no holdout cego (`50` pedidos) sem *data leakage* e gerar o entregável oficial `resultados/predicoes.csv` (`7.800` pedidos sem gabarito) com integridade total.

### Registro de Prompts e Respostas

| Data | Hora Prompt | Hora Resposta | Fluxo | Pedido / Foco | Resultado e Decisão Técnica |
| :--- | :--- | :--- | :--- | :--- | :--- |
| 15/12 | `21:04:13` | `21:04:13` | Validação inicial (8A — degradada por `404`) | Consolidar primeira execução no holdout (`92,00%`, `0` envios indevidos) e investigar contador `0 / 0` de tokens | Identificada anomalia de `0 / 0` tokens nas `3` chamadas do holdout, levando ao diagnóstico do endpoint antes de fechar `docs/custo.md`. |
| 15/12 | `23:38:05` | `23:38:05` | Fechamento oficial (Etapas 8A + 8B) | Corrigir URL para endpoint OpenAI-compatível (`.../v1beta/openai/chat/completions`), arquivar rodada degradada (`metricas_holdout_sem_llm.json`) e executar 8A e 8B oficiais | **Holdout oficial: `98,00%` (`49/50`, `0,00 p.p.` vs. `dev`), `0` envios indevidos, `0` falhas (`2.442 / 122` tokens).** **`predicoes.csv` oficial: `7.800` linhas, `0` duplicados, `0` IDs do gabarito, `0` violações, `96,60%` sem LLM (`265` chamadas, `1` falha pontual degradada com segurança, `214.185 / 10.673` tokens, `1.488 s`).** Nenhuma regra, prompt ou limiar foi alterado. |

### Pontos Técnicos Consolidados (Fase 8 Concluída)
- **Transparência metodológica:** a 1ª execução da 8A degradou por `HTTP 404` de endpoint (arquivada em `resultados/metricas_holdout_sem_llm.json`). Após correção exclusiva de infraestrutura (URL OpenAI-compatível, sem tocar em regras/prompts/limiares) e diagnóstico sintético (`818 / 54` tokens, `0` falhas), a 8A atingiu **`98,00%`** (`24/25` `enviar`, `12/12` `pedir_informacao`, `13/13` `escalar`, `96%` protocolo/arquivo em `enviar`, `94%` sem LLM) — **zero sinal de overfitting** frente aos `98,00%` de `dev`.
- **Auditoria de `resultados/predicoes.csv` (`metricas_previsao.json`):** `7.800` linhas, cabeçalho idêntico ao treino, `0` duplicados, `0` IDs do gabarito e `0` violações de integridade. Distribuição (`48,36%` `enviar` / `26,17%` `pedir_informacao` / `25,47%` `escalar`) alinhada ao `dev` (`50,0% / 25,3% / 24,7%`) e ao `holdout`.
- **Resiliência em lote:** `1` falha pontual em `265` chamadas degradou apenas aquele pedido para o caminho determinístico (impacto máximo de `1/7.800`), sem derrubar o lote.
