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
| **Fase 3 (3A / 3B)** | Split estratificado `150 dev / 50 holdout` e estudo controlado de `dev` | Em andamento (**3A concluída**, 3B pronta) | 15/12 `12:54` – `13:36` | `avaliacao/split.json` (`75/25`, `38/12`, `37/13`), `6` testes isolados, `0` vazamento de holdout |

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

## Fase 3 — Estudo do Gabarito e Isolamento de Holdout *(em andamento)*

**Objetivo técnico:** criar a partição estratificada imutável `150 dev / 50 holdout` antes de inspecionar justificativas do gabarito (eliminando *data leakage*) e extrair exclusivamente dos `150` de `dev` a ordem definitiva das 6 regras e o contrato exato de saída de `predicoes.csv`.

### Registro de Prompts e Respostas

| Data | Hora Prompt | Hora Resposta | Fluxo | Pedido / Foco | Resultado e Decisão Técnica |
| :--- | :--- | :--- | :--- | :--- | :--- |
| 15/12 | `13:12:52` | `13:12:58` | Revisão de código (Etapa 3A — `revisor-alinhamento`) | Auditar `avaliacao/split.py`, `tests/test_split.py` (6 testes) e geração de `avaliacao/split.json` | **APROVADA / CONFORME** — função pura determinística (semente `42`, método do maior resto), `ler_gabarito` em modo `read_only` lendo apenas `id_pedido` e `acao`, trava contra sobrescrita e proporção exata 3:1 sem expor IDs de holdout. |
| 15/12 | `13:34:18` | `13:34:18` | Revisão de sigilo (Etapa 3A — `revisor-alinhamento`) | Avaliar se `avaliacao/split.json` pode ficar versionado no repositório público | **APROVADA / CONFORME** — zero dados sensíveis (apenas semente, contagens e IDs), garantindo reprodutibilidade auditável na banca; disciplina mantida para nunca consultar os 50 IDs de holdout até a Fase 8. |
| 15/12 | `13:36:39` | `13:36:39` | Liberação de bloco (3A → 3B) | Validar conclusão da 3A e gerar prompt refinado da Etapa 3B | Prompt XML da **Etapa 3B** liberado (`avaliacao/estudo_dev.py` com leitura `read_only` filtrando estritamente pelos `150` IDs de `dev` para responder às pendências `a–f`). |
| 15/12 | `17:14:38` | `17:28:29` | Refinamento de governança (`CLAUDE.md`) | Avaliar 3 pontos externos (Regra 3 / 2ª via, processamento programático agregado vs. leitura bruta e fronteira arquitetural contra *prompt injection*) e aplicar no `CLAUDE.md` | Confirmado que a Regra 3 em `politica_atendimento.md` já respalda literalmente a distinção *pagamentos diferentes* vs. *2ª via/cópia do mesmo protocolo* (Fases 1–3 mantidas intactas). Atualizado `CLAUDE.md`: Seção 2 diferenciando leitura bruta (proibida) de processamento integral por script retornando só agregados/padrões mascarados (permitido); Seção 6 explicitando fronteiras arquiteturais contra *prompt injection* (LLM sem acesso ao DuckDB, sem executar queries nem enviar mensagens; código como autoridade final). |

### Pontos Técnicos Consolidados até o Momento (Etapa 3A Concluída)
- **Split estratificado (`avaliacao/split.json`, semente `42`):**
  - `enviar`: `75` dev / `25` holdout
  - `pedir_informacao`: `38` dev / `12` holdout
  - `escalar`: `37` dev / `13` holdout
  - **Total:** `150` dev / `50` holdout (disjuntos e protegidos contra sobrescrita).
- **Qualidade de código:** `6` testes unitários isolados em `tests/test_split.py`; `ruff` e `mypy src/` limpos em `31` arquivos.
- **Próximo marco:** executar a **Etapa 3B** (`estudo_dev.py` exclusivamente nos 150 de `dev`) e consolidar a ordem das regras para iniciar a **Fase 4** (`dominio/portas.py` e `dominio/politica.py`).
