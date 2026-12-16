# Registro do Uso de IA (`docs/uso_ia.md`)

Documentação transparente das ferramentas de IA utilizadas no desenvolvimento do **Agente de Comprovantes (OLX)**, da metodologia de governança, dos principais prompts e das sugestões aceitas ou rejeitadas com justificativa técnica (atualizado até a **validação única no holdout — Fase 8A**).

---

## 1. Ferramentas e Divisão de Responsabilidades

O projeto adotou uma arquitetura de desenvolvimento com **separação de papéis** e **controle humano exclusivo** sobre decisões arquiteturais e Git:

| Ferramenta | Papel no Projeto | Limites Obrigatórios (`CLAUDE.md`) |
| :--- | :--- | :--- |
| **Claude Code** | Implementação incremental em blocos (código Python, testes `pytest`, `pyproject.toml`, `adaptadores/llm/prompts/*.md`). | Não edita `README.md` nem `docs/*.md`; não executa `git commit`/`git push`; não ativa skills nem dispara lotes pagos de LLM sem confirmação explícita; nunca acessa os `50` IDs de `holdout`. |
| **Antigravity** | Auditoria somente-leitura via skill `revisor-alinhamento`, estruturação de prompts em blocos XML por subfase e manutenção da documentação técnica (`docs/*.md`, `CLAUDE.md`, `.agent/skills/`). | Atua como auditor independente (o Claude Code é proibido de autoaprovar seu código); nunca inventa métricas não observadas nem expõe dados brutos da base. |
| **Desenvolvedor (Humano)** | Aprovação de planos, ativação explícita de skills, decisões de negócio/trade-offs, conferência amostral contra arquivos brutos e execução manual de todos os commits. | Autoridade final sobre escopo, segurança e sigilo do repositório público. |

---

## 2. Governança, Economia de Tokens e Proteção contra Vazamentos

1. **Contexto mínimo e *progressive disclosure*:** regras permanentes concentradas em um `CLAUDE.md` enxuto (~125 linhas) e procedimentos específicos isolados em 6 skills em `.agent/skills/`, carregadas somente na fase correspondente após autorização.
2. **Processamento agregado vs. leitura bruta:** proibido carregar arquivos brutos inteiros (`dados/entrada/`), `*.duckdb`, `.env`, `uv.lock` ou `resultados/predicoes.csv` inteiro no contexto; análises da base são executadas por scripts que retornam apenas contagens agregadas e padrões mascarados.
3. **Isolamento de validação (*data leakage*):** divisão estratificada `150 dev / 50 holdout` gerada e travada (`avaliacao/split.json`, semente `42`) antes de ler qualquer justificativa do gabarito; todas as consultas das Fases 3B e 6 filtram obrigatoriamente pela chave `dev` (`0` IDs de holdout acessados).
4. **Rastreabilidade por trailers de commit:** cada entrega registra `Decisao:`, `IA-Ferramenta:`, `IA-Aceito:` e `IA-Rejeitado:` (sem dados reais da base) para alimentar este documento e os ADRs.

---

## 3. Evolução dos Principais Prompts (Pré-Fase 1 a Fase 6)

- **Auditoria *red-team* de governança (`14/12`):** revisão do `CLAUDE.md` contra a política oficial de 6 regras, dicionário de layouts, todas as 6 skills e os 5 pilares de *AI Engineering* (Chip Huyen), eliminando riscos de *data leakage*, *memory poisoning* e fronteiras fracas contra *prompt injection*.
- **Prompts estruturados por subfase (blocos XML):** cada fase foi quebrada em etapas pequenas e testáveis (`1A/1B`, `2A/2B/2C`, `3A/3B`, `4A/4B`, `5A/5B/5C`, `6A`) com tags fixas (`<contexto>`, `<skill_autorizada>`, `<escopo_arquivos>`, `<restricoes>`, `<tarefas>`, `<verificacao>`, `<entrega>`), garantindo entregas focadas e verificáveis com `pytest`, `ruff` e `mypy`.
- **Prompts de diagnóstico mascarado (Fase 1B):** em vez de despejar linhas com erro no contexto, o diagnóstico da quarentena inicial (`3,7%`) usou apenas padrões mascarados (`9`/`A`), permitindo identificar e recuperar `953` centros de custo válidos (sem hífen ou prefixo `CC-`) e reduzir a quarentena para `3,05%` de defeitos reais.

---

## 4. Sugestões de IA: O que Foi Aceito e o que Foi Rejeitado

### 4.1. Sugestões Aceitas

| Fase | Sugestão Incorporada | Justificativa Técnica |
| :--- | :--- | :--- |
| **Pré-Fase 1** | Fronteira arquitetural explícita contra *prompt injection* no `CLAUDE.md` | Delimitar texto no prompt é insuficiente; segurança real exige LLM sem acesso ao DuckDB/envio e código como autoridade final sobre permissão. |
| **Fase 1A** | Releitura elemento a elemento para XMLs malformados (descartando parciais) | Recuperou `3.131` registros perdidos em 7 XMLs sem duplicação e mantendo `resolve_entities=False` e `no_network=True`. |
| **Fase 1B** | Inserção em lote com `pyarrow` em transação única + `CAMINHO_DUCKDB_BASE` separado do sandbox + tabela `carga_arquivos` | Garantiu carga rápida e idempotente (`150.440` lidos), evitou sobrescrever `sandbox.duckdb` por acidente e facilitou o relatório de qualidade por arquivo. |
| **Fase 2** | Identificação estrita por chave oficial (`email`, `id_slack`, `From.addresses` único) e `solicitante_id = None` para desconhecidos/homônimos | Bloqueia *prompt injection* via corpo/assinatura e simplifica o contrato no DuckDB (`IS NULL` / `IS NOT NULL`). |
| **Fase 3A** | Versionar `avaliacao/split.json` no repositório público com proteção contra sobrescrita | Contém apenas semente, contagens e IDs (sem dados sensíveis), garantindo reprodutibilidade auditável da divisão `150/50`. |
| **Fase 4** | Validador Pydantic em `Decisao` bloqueando `protocolo`/`arquivo` fora de `enviar`, limite de 5 linhas e `confirmado_por` em `MemoriaCasos` | Transforma regras críticas de sigilo e proteção contra *memory poisoning* em invariantes garantidas por construção. |
| **Fase 5** | Processador `structlog` mascarando textos/logs e poupando `id_pedido`, `protocolo` e `arquivo`; `RepositorioDuckDB` retornando vazio sem critério | Evita vazamento bancário em logs sem corromper identificadores de rastreio nem despejar a visão `pagamentos` inteira. |
| **Fase 6** | **Cache do catálogo de fornecedores em `extrair.py`** | Reduziu o tempo de `uv run agente avaliar` (150 `dev`) de **`70,9 s` para `17 s`** (~`4,1x` mais rápido) mantendo métricas idênticas (`0` envios indevidos, `94,67%` de acurácia). |
| **Fase 7C** | **Fallback LLM (`gemini-3.5-flash-lite` + `extracao_v1`) com `LLM_MAX_CHAMADAS=15` e `cache_llm.duckdb`** | Elevou a acurácia em `dev` de **`94,67%` para `98,00%` (`+3,33 p.p.`)** com **`0` envios indevidos**, acionando LLM em apenas `4,67%` (`7/150`) dos pedidos e comprovando `7/7` `cache_hits` na Rodada 2 (`38,6 s → 18,7 s`). |
| **Fase 8A** | **Validação única no holdout (`50` pedidos) com trava `FileExistsError`, sem `erros_holdout.csv` e teto de `10` chamadas** | Comprovou generalização sem *data leakage*: **`92,00%` (`46/50`)**, **`0` envios indevidos** (precisão `1,00` em `enviar` e `escalar`), `94,0%` resolvidos sem LLM (`3/50`) e todos os `4` erros no lado seguro (`pedir_informacao`). |

### 4.2. Sugestões Rejeitadas (e por quê)

| Fase | Sugestão / Abordagem Rejeitada | Motivo da Rejeição |
| :--- | :--- | :--- |
| **Arquitetura** | Extração multimodal por imagem, fila com S3, LangGraph, RAG vetorial e CAG sobre comprovantes | A base não tem imagens, roda em lote/API local com SQL determinístico no DuckDB e controle de acesso por área — complexidade e custo sem ganho. |
| **Fase 1A/1B** | Desempatar múltiplas 2ª vias pela coluna `Emissão` do Excel | Inspeção empírica mostrou que `Emissão` no Excel contém a via (`1ª via`/`2ª via`), não timestamp; adotado `emitido` (XML) com fallback determinístico por `arquivo`/`linha_origem`. |
| **Fase 1B** | Recuperar linhas posicionais de `103` caracteres sem protocolo | Os `78` casos tinham protocolo em branco na origem; tentar reconstruir violaria a Regra 5 — reclassificados corretamente para `sem_protocolo`. |
| **Fase 3B** | Preencher `protocolo`/`arquivo` fora de `enviar` (como anotação do treino) ou adicionar coluna `resposta_rascunho` no `predicoes.csv` | Preencher `protocolo` em `escalar` por permissão vazaria dado de pagamento proibido; alterar o cabeçalho de 5 colunas quebraria o formato exato do treino (`resposta_rascunho` fica no agente/API/juiz offline). |
| **Fase 3B** | Usar `rapidfuzz` em `estudo_dev.py` ou carregar `split.json` inteiro no estudo | Evitou dependência desnecessária no diagnóstico e garantiu que a chave `holdout` nunca fosse sequer lida em memória. |
| **Fase 5A** | Aplicar sanitização de texto livre em `arquivo` e `id_pedido` | Corromperia nomes de arquivo com datas embutidas (`comprovantes_20250315.xml`). |
| **Fase 6** | **Relaxar o corte do fuzzy (`88`) ou criar regras por molde de frase para os `8` erros de extração** | **Decisão preventiva contra regressões:** baixar o corte fuzzy ou criar regex por molde de frase para `8` casos (`6` fornecedores fora do cadastro + `2` grafias erradas) aumenta risco de falso positivo nos `8.000` pedidos e dificulta manutenção futura. Mantido o corte `88` intacto, direcionando esses `8` casos para o **fallback LLM (Fase 7)** e **aliases aprendidos (Fase 10)**. |
| **Fase 7C** | **`gemini-2.5-flash-lite` e alterar prompt antes de medir `extracao_v1` limpo** | `gemini-2.5-flash-lite` retornou `404` (indisponível para novos usuários, sem custo); manter `extracao_v1` intacto permitiu medir o ganho real limpo antes de qualquer ajuste fino. |

---

## 5. Evolução Verificada: Dev (`150`) vs. Holdout (`50`)

| Métrica | Fase 6 (`dev`, `--sem-llm`) | Fase 7C (`dev`, `--com-llm` R1 / R2 Cache) | Fase 8A (`holdout`, `50` cegos) |
| :--- | :--- | :--- | :--- |
| **Envios indevidos** | `0` | **`0`** | **`0`** |
| **Precisão em `enviar` / `escalar`** | `1,00` / `1,00` | `1,00` / `1,00` | **`1,00` / `1,00`** |
| **Acurácia geral** | `94,67%` (`142/150`) | **`98,00%`** (`147/150`) | **`92,00%`** (`46/50`) |
| **`%` resolvidos sem LLM** | `100%` | `95,33%` (`7/150` chamadas; `7/7` hits na R2) | **`94,00%`** (`3/50` chamadas) |
| **Erros restantes** | `8` (`extracao`) | `3` (`2` `extracao`, `1` `busca`) | `4` (`1` `enviar→pedir_info`, `3` `escalar→pedir_info`) |
| **Tempo total** | `17,2 s` | `38,6 s` (R1) / `18,7 s` (R2) | Execução única travada (`FileExistsError`) |

- **Análise `Dev` vs. `Holdout`:** a diferença de `6,00 p.p.` reflete o tamanho da amostra (`1` erro em `50` vale `2,00 p.p.`), mantendo o mesmo padrão estrutural (`~94–95%` determinístico, `0` envios indevidos e `100%` dos erros no lado seguro `pedir_informacao`).
- **Consumo e observação para `docs/custo.md`:** média empírica medida em `dev` de **`806` tokens de entrada** e **`40` de saída** por chamada (`gemini-3.5-flash-lite`, `extracao_v1`), com taxa de acionamento entre `4,67%` (`dev`) e `6,0%` (`holdout`). Nas `3` chamadas do holdout o contador registrou `0 / 0` tokens — ponto registrado para inspeção somente em código (`provedor_api.py` / `avaliar.py`, **sem rerodar o holdout**) antes de consolidar `docs/custo.md`.

> *Nota: os números finais de `resultados/predicoes.csv` (7.800 pedidos — Etapa 8B) e o fechamento de `docs/custo.md` serão incorporados na sequência.*
