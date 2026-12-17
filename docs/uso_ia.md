# Utilização da IA no Desenvolvimento do Agente Juca

**Autor:** Pedro Augusto Borges de Sá | **Projeto:** Agente Juca (Gestão de Comprovantes) | **Case:** Next AI — Grupo OLX | **Data:** Dezembro/2026

> **Versão em PDF (leitura / download):** [Baixar Utilizacao_IA_Agente_Juca.pdf (13 páginas)](./pdf/Utilizacao_IA_Agente_Juca.pdf)

---

## Sumário

- [1. Resumo](#1-resumo)
- [2. IA utilizada no desenvolvimento e práticas](#2-ia-utilizada-no-desenvolvimento-e-práticas)
  - [2.1 Claude](#21-claude)
  - [2.2 Antigravity](#22-antigravity)
  - [2.3 Gemini Chat (modo Auto / Pro) — Ambiente de Exploração Prévia](#23-gemini-chat-modo-auto--pro--ambiente-de-exploração-prévia)
  - [2.4 Skills, Bloqueios e Regras Rígidas](#24-skills-bloqueios-e-regras-rígidas)
  - [2.5 Assinaturas e Custos no Desenvolvimento](#25-assinaturas-e-custos-no-desenvolvimento)
  - [2.6 Julgamento Crítico: Sugestões Aceitas, Ajustadas e Rejeitadas](#26-julgamento-crítico-sugestões-aceitas-ajustadas-e-rejeitadas)
- [3. Relato de formalização inicial de ideias, estruturas e engenharia (método pessoal)](#3-relato-de-formalização-inicial-de-ideias-estruturas-e-engenharia-método-pessoal)
  - [3.1 Início do projeto — Estruturação de ideias e decisões](#31-início-do-projeto--estruturação-de-ideias-e-decisões)
  - [3.2 Meio do projeto — Execução guiada pelo manual](#32-meio-do-projeto--execução-guiada-pelo-manual)
  - [3.3 Fim do projeto — Verificação crítica e excelência](#33-fim-do-projeto--verificação-crítica-e-excelência)

---

## 1. Resumo

Meu uso de IA neste projeto se baseou em duas principais LLMs: o **Claude Code**, utilizando apenas o modelo Sonnet e alternando o nível de esforço conforme a tarefa, e o **Antigravity**, com Gemini Carbon e Hydrogen seguindo a mesma regra de esforço. O agente tem enfoque em Arquitetura Hexagonal (*Ports & Adapters*) enxuta, organizada em Monólito Modular, com foco em economia de tokens — resolvendo a solicitação via código e deixando a LLM como último recurso. Isso torna o agente eficiente e preciso, apoiado em práticas de engenharia como Grafo de Estados com cascata determinística, *policy-as-code* e *fail-closed*. Desde o início, o planejamento do projeto foi estruturado para economia, considerando IAOps e outras bases sólidas da OLX. Também utilizei práticas como higienização e mascaramento de dados, bloqueio estrito de política e isolamento em ambiente sandbox separado do agente principal, voltado a testes manuais e comprovação de eficiência.

---

## 2. IA utilizada no desenvolvimento e práticas

No desenvolvimento, isolei o Antigravity do Claude. Utilizei o Antigravity 100% para criação de skills, revisão de prompts e documentações, validações e revisão de código. Já o Claude ficou totalmente focado na base pesada do código — responsável por desenvolver toda a aplicação —, tendo sido utilizado em chat apenas no começo para a criação do manual de desenvolvimento, por meio de uma conversa detalhada para garantir que o agente nascesse com a premissa bem estruturada.

O Claude assumiu o papel de responsável pela criação de todo o manual de desenvolvimento e pela implementação pesada do código, aplicando as melhores decisões de engenharia de software mencionadas anteriormente, sempre focado no modelo Sonnet 5.5 com variação apenas de esforço conforme o peso da tarefa. No início de cada prompt, utilizei `/plan` para montar o plano estruturado a partir do prompt gerado pelo Antigravity e `/clear` após o término de cada fase.

O Antigravity foi responsável pela estruturação da documentação durante o desenvolvimento e pela geração de prompts com regras concisas para o Claude economizar tokens e entregar cada tarefa com excelência. Mantive chats separados para cada frente (revisor de prompts, avaliador da resposta do Claude, atualização de documentações e apontamento de pontos fracos). Cada chat tinha uma função específica e puxava contextos dos outros chats para aprimorar o próprio, funcionando como um diretor crítico de documentação do início ao fim do projeto, sem violar o que foi definido na estruturação.

O Gemini Chat (modo Auto) foi utilizado como repositório de dúvidas, perguntas, ideias e refinamento. Como minha meta era economizar o uso de IA tanto no processo quanto no agente, separei muito bem cada necessidade do desenvolvimento para não gastar tokens à toa. Essa foi uma das práticas mais importantes do projeto, pois me permitiu testar ideias, conversar e tomar decisões sem consumir cota das ferramentas principais.

---

### 2.1 Claude

Conforme introduzido na Seção 2, utilizei o **Claude** (modelo **Sonnet 5.5**, alternando apenas o nível de esforço conforme o peso de cada tarefa) de forma estritamente integrada e isolada do **Antigravity**. No início do projeto, utilizei o Claude em chat para estruturar o manual consolidado de desenvolvimento ([`docs/manual_desenvolvimento.md`](./manual_desenvolvimento.md)) — e, mais tarde, cheguei a explorar a definição editorial de uma identidade visual mais elaborada ("o escritório do Juca"), que acabou revertida após quebrar o frontend. A partir do momento em que o manual ficou pronto, o uso passou a ser **100% via Claude Code**, sempre sob orquestração do Antigravity: tudo o que o Claude Code processava e implementava partia dos prompts estruturados e tratados pelo Antigravity e seguia a documentação continuamente mantida por ele.

**Transparência sobre autoria manual vs. assistida:** deixo explícito que minha atuação manual direta no código ficou restrita a **ajustes pontuais em alguns arquivos JSON e em funções específicas**, além da condução de todas as decisões de arquitetura, ativação de skills, testes manuais e execução da maioria dos commits (com exceção pontual de alguns commits em que, trabalhando remotamente longe do computador enquanto fazia estudos, solicitei e autorizei explicitamente o Claude Code a executá-los). A grande maioria do código não foi escrita manualmente linha a linha **por restrição real de tempo do prazo da entrega** — por mais que eu desejasse codificar mais partes à mão, não houve tempo hábil, então concentrei meu esforço no controle rigoroso de engenharia, aderência às regras de negócio e verificação automatizada.

#### Estruturação do Manual de Desenvolvimento (antes do código)

A estruturação do manual foi **fundamental**, pois definiu a espinha dorsal inteira do projeto antes de escrever a primeira linha de código. Como prática pessoal, todo projeto que inicio começa por uma conversa aberta (por voz/diálogo iterativo) com a LLM escolhida para organizar a arquitetura. Alimentei o Claude com minhas próprias skills técnicas e resumos de estudos de arquitetura de IA — incluindo *AI Engineering* (Chip Huyen), **Arquitetura Hexagonal enxuta (Ports & Adapters)** organizada em **Monólito Modular**, *policy-as-code*, *fail-closed* e práticas de *IAOps* — discutindo cada trade-off até consolidar o plano completo.

**Decisão emblemática — por que descartei RAG e CAG:** inicialmente eu queria utilizar **RAG** no projeto, pois já possuo experiência prática em um projeto anterior com RAG (não com CAG). Durante a etapa de estruturação, porém, o Claude apresentou argumentos técnicos e comparativos objetivos demonstrando por que o RAG vetorial não era a melhor escolha para este cenário: a base de **143.620 pagamentos** exige exatidão determinística em chaves fortes (protocolo, data, valor em `Decimal` e centro de custo), filtro estrito de permissão por área e detecção inequívoca de ambiguidade (1 vs. 2+ pagamentos distintos). A busca por similaridade vetorial introduziria falsos positivos, complexidade e custo de indexação sem ganho; já o CAG (inserir a base inteira no contexto) seria inviável em volume e inseguro para o isolamento entre departamentos. A partir dessa análise, adotei **busca estruturada SQL no DuckDB (visão pagamentos) combinada com fuzzy matching determinístico (rapidfuzz)** na etapa de extração — decisão registrada formalmente no [ADR 004 (`docs/adr/004-busca-estruturada-vs-rag-cag.md`)](./adr/004-busca-estruturada-vs-rag-cag.md).

Com o manual consolidado, derivei diretamente dois pilares de execução: (1) a criação das **6 skills operacionais** no Antigravity (`.agent/skills/`), cada uma cobrindo uma fronteira arquitetural (ingestão, domínio, orquestração, integração, avaliação e auditoria); e (2) a divisão do projeto em **13 fases**, quebradas em **blocos menores conforme a complexidade** (ex.: 1A–1B, 2A–2C, 5A–5C, 8A–8B, 11A–11C e 13A–13B), garantindo que o desenvolvimento ficasse conciso, rastreável e com consumo controlado de tokens.

#### Organização, regras e bloqueios

- **Contrato permanente (`CLAUDE.md`):** contexto fixo enxuto (~125 linhas) definindo papéis, proibições explícitas e fronteira arquitetural contra *prompt injection* — o LLM não acessa DuckDB, não executa SQL, não envia mensagens e não decide permissão.
- **Isolamento de escrita e Git:** o Claude Code só podia editar código Python (`src/`), interface Web (`web/`), testes (`tests/`), configurações e prompts de runtime (`extracao_v1.md` e `rascunho_financeiro_v1.md`). Era proibido de editar `README.md` e `docs/*.md` (exclusivos do Antigravity) e de rodar `git commit`, `git push` ou comandos destrutivos sem autorização.
- **Skills sob demanda e anti-autoaprovação:** ao iniciar cada fase, o Claude Code propunha a skill correspondente e aguardava minha confirmação; nunca podia ativar a skill auditora `revisor-alinhamento` para autoaprovar o próprio código.
- **Gestão de contexto e orçamento:** toda tarefa começava com `/plan` para estruturar o plano a partir do prompt gerado pelo Antigravity e terminava com `/clear` ao fechar cada fase. Lotes pagos de API (`150` dev ou `7.800` predições) exigiam estimativa de chamadas e aprovação explícita, travados por `LLM_MAX_CHAMADAS` e `LLM_MAX_TOKENS`.
- **Sigilo de dados e *holdout* cego:** proibido de despejar arquivos brutos de `dados/entrada/`, `*.duckdb`, `.env` ou `predicoes.csv` inteiro no contexto (apenas scripts devolvendo contagens agregadas e padrões mascarados); bloqueio total aos `50` IDs de `holdout` durante todas as iterações.
- **Núcleo congelado pós-Fase 8:** após validar `98,00%` em `dev` e `holdout`, `0` envios indevidos e `7.800` predições, domínio, grafo, nós, `extracao_v1.md`, avaliação, resultados e `agente.duckdb` foram travados via matriz explícita de arquivos proibidos em todo prompt subsequente.

#### Decisões por fase no Claude Code (Fases 1 a 13)

O histórico completo de rastreabilidade está registrado em `docs/HISTORICO_IA.md` (arquivo interno de apoio, com os trailers `Decisao:`, `IA-Ferramenta:`, `IA-Aceito:` e `IA-Rejeitado:` dos commits). Abaixo, o recorte com dois exemplos representativos (um aceito e um rejeitado/ajustado) em cada uma das 13 fases:

| Fase | Aceito / Incorporado | Rejeitado / Ajustado |
| :--- | :--- | :--- |
| **Fase 1 — Ingestão e Qualidade (1A–1B)** | Releitura elemento a elemento para XMLs malformados (recuperou `3.131` registros sem brecha XXE), carga transacional em lote com `pyarrow` e recuperação de `953` CCs sem hífen/prefixo (quarentena caiu de `3,7%` para `3,05%`). | Rejeitado validar dígito verificador em CNPJs sintéticos (`99...`) e desempatar 2ª vias pela coluna `Emissão` do Excel (ela guarda a via, não timestamp); `78` posicionais sem protocolo foram reclassificados para `sem_protocolo`. |
| **Fase 2 — Cadastros e Pedidos (2A–2C)** | Identificação estrita por chave oficial (`email`, `id_slack` e endereço único de `From`), atingindo `100%` nos `8.000` pedidos e `200/200` do gabarito. | Rejeitado inferir solicitante pelo corpo/assinatura do texto ou atribuir homônimos (mantido `solicitante_id = None` para desconhecidos, barrando *prompt injection*). |
| **Fase 3 — Gabarito e Holdout (3A–3B)** | Versionar `avaliacao/split.json` (`150` dev / `50` holdout, semente `42`) antes de inspecionar o treino, travando todas as consultas em `dev`. | Rejeitado preencher `protocolo`/`arquivo` fora de `enviar` ou adicionar `resposta_rascunho` no CSV oficial (preservado o cabeçalho exato de 5 colunas de `respostas_treino.csv`). |
| **Fase 4 — Domínio e Política (4A–4B)** | Implementar as 6 regras em código puro (`dominio/politica.py`), validadores Pydantic em `Decisao` (≤ 5 linhas e bloqueio de protocolo fora de `enviar`) e `confirmado_por` em `MemoriaCasos`. | Substituído o hardcode de `CC-RH-02` pela leitura dinâmica da coluna `restrito` (mantendo `CC-RH-02` como caso de teste); rejeitado citar centro de custo no motivo de bloqueio. |
| **Fase 5 — Grafo Determinístico (5A–5C)** | Grafo próprio de 7 nós (`GrafoAgente`), `RepositorioDuckDB` retornando vazio sem critério e mascaramento via `structlog` com omissão total de código de barras. | Rejeitado adotar LangGraph (complexidade sem ganho para fluxo de 7 etapas) e aplicar sanitização de texto livre em `arquivo`/`id_pedido` (corromperia datas em nomes de arquivo). |
| **Fase 6 — Avaliação e Performance (`dev`)** | Cache do catálogo de fornecedores em `extrair.py`, derrubando o tempo de avaliar os `150` pedidos de `dev` de `70,9 s` para `17,2 s` (`94,67%` sem LLM, `0` envios indevidos). | Rejeitado relaxar o corte do fuzzy (`88`) ou criar regex frágeis por molde de frase para os `8` erros restantes de extração (direcionados ao fallback LLM). |
| **Fase 7 — Fallback LLM e Cache (7A–7C)** | Prompt `extracao_v1.md` com `gemini-3.5-flash-lite`, `cache_llm.duckdb` separado (`7/7` cache hits na Rodada 2) e conversão de datas relativas em Python contra `Pedido.data_envio` (`dev` subiu para `98,00%`). | Rejeitado `gemini-2.5-flash-lite` (indisponível, `HTTP 404`) e rejeitado alterar `extracao_v1` antes de medir o baseline limpo. |
| **Fase 8 — Holdout e `predicoes.csv` (8A–8B)** | Arquivar a rodada degradada por `404` (`metricas_holdout_sem_llm.json`), expor `falhas`/`modelo` nas métricas e executar holdout oficial (`98,00%`, `0,0 p.p.` de gap) e `7.800` predições (`96,60%` sem LLM, `0` violações). | Rejeitado reescrever `ProvedorAPI` para `/interactions` — bastou corrigir a URL OpenAI-compatível (`.../v1beta/openai/chat/completions`) sem alterar regras ou prompt. |
| **Fase 9 — Sessões e API (9A–9B)** | `GerenciadorSessoes` com retomada via `executar_a_partir_de`, conexão DuckDB única na API FastAPI e eventos em tempo real via `WS /ws/eventos`. | Rejeitado repassar a justificativa interna do Financeiro ao solicitante e chutar preço de modelo no payload de eventos. |
| **Fase 10 — Aprendizado e Copiloto (10A–10B)** | Aprendizado sem retreino (`aliases_aprendidos` e `memoria_casos`) exigindo `confirmado_por` humano (fronteira de palavra, alias mais longo primeiro) e copiloto determinístico por template. | Rejeitado memória vetorial (`fastembed`) e gravação autônoma de apelidos a partir do chat do solicitante (prevenção de *memory poisoning*). |
| **Fase 11 — Sandbox e Web (11A–11C)** | Sandbox isolado em `sandbox.duckdb` (`7` cenários YAML), interface Web offline (`web/`) com `StaticFiles` só em `/static` e `FileResponse` nas páginas, além do Teste Individual em DuckDB `:memory:`. | Rejeitado montar `StaticFiles` na raiz `/` (interceptaria `/docs`, `/saude` e `/ws/eventos`), usar CDN/bundler e manter apps móveis Kotlin. |
| **Fase 12 — Consolidação Documental** | Manter Claude Code restrito ao código enquanto o Antigravity consolidava os 8 entregáveis documentais (arquitetura, 6 ADRs, custos, qualidade, uso de IA e diário) a partir de evidências reais. | Rejeitado alterar `extrair.py`/`buscar.py` para faixas de valor (`>=`/`<=`) após a Fase 8 — movido para `docs/evolucao/` para preservar os `98,00%` oficiais. |
| **Fase 13 — Refinamento e UI Offline (13A–13B + UI)** | Copiloto humanizado com rascunho idêntico para `REGRA_1`/`REGRA_2` (anti-enumeração), `GET /financeiro/pagamentos` mascarado, `justificativa_interna` vs. `mensagem_solicitante`, teto de `5` opções clicáveis, `eh_cortesia` em `sessao.py`, sandbox em Arrow (`50`/`5k`/`150k`), filtro `WinError 10054` e endurecimento do frontend Web básico (`66eee2d`, `16e9577`). | Rejeitado criar 4ª ação `responder_cortesia` no domínio, truncar `mensagem_solicitante` em silêncio (retorna `400` acima de 5 linhas), usar Google Fonts/CDN, usar LLM para reordenar aliases e **revertida (*rollback*) a camada de identidade visual elaborada do Juca**, pois quebrou o código do frontend (mantido o frontend básico funcional). |

#### Prompts-chave utilizados

> **Prompt #1 — Estruturação do Manual e descarte de RAG/CAG (Claude)**
> - **Objetivo:** Construir o manual fase a fase do agente antes de codar, validando se RAG/CAG e frameworks pesados faziam sentido para a base de 150 mil comprovantes.
> - **Trecho-chave (estrutura):**
>   ```text
>   "Com base nas minhas notas de arquitetura de IA (Hexagonal, Monólito Modular, policy-as-code,
>   fail-closed) e nos 175 arquivos da base, estruturamos o manual em fases quebradas em blocos.
>   Compare tecnicamente RAG/CAG vs. SQL no DuckDB considerando exatidão de protocolo/valor e
>   permissão por área [...]"
>   ```
> - **Decisão após a resposta:** Aceito o manual consolidado (Fases 1–12), a quebra em blocos e a busca estruturada SQL + `rapidfuzz`; rejeitados RAG vetorial, CAG, LangGraph e extração multimodal por imagem.

> **Prompt #2 — Execução atômica em blocos XML no Claude Code (Fases 1–8)**
> - **Objetivo:** Implementar cada subfase (1A a 8B) com mínimo consumo de tokens, sem varrer o repositório nem vazar dados brutos ou o holdout de 50 pedidos.
> - **Trecho-chave (estrutura):**
>   ```xml
>   <skill_autorizada>...</skill_autorizada>
>   <escopo_arquivos>somente arquivos da subfase</escopo_arquivos>
>   <restricoes>não ler dados/entrada/ inteiro; não tocar no holdout; não editar docs/; não commitar</restricoes>
>   <verificacao>uv run pytest, ruff check e mypy src/</verificacao>
>   ```
> - **Decisão após a resposta:** Aceito o padrão em todas as subfases (sempre iniciando com `/plan` e encerrando com `/clear`); entregou o núcleo em `98,00%` (`dev` e `holdout`), `0` envios indevidos e `96,60%` determinístico nos `7.800` pedidos.

> **Prompt #3 — Evolução pós-Fase 8 sem tocar no núcleo congelado (Fases 11B–13)**
> - **Objetivo:** Entregar interface Web offline (Departamento + Financeiro), Teste Individual em `:memory:`, apoio LLM *lazy* e refinamentos operacionais preservando as métricas oficiais.
> - **Trecho-chave (estrutura):**
>   ```text
>   "NÃO altere dominio/politica.py, agente/grafo.py, agente/nos/, extracao_v1.md, avaliacao/,
>   resultados/ nem agente.duckdb. Monte StaticFiles só em /static; use WS dinâmico sem IP fixo;
>   separe justificativa_interna de mensagem_solicitante; mantenha 0 CDN e 0 innerHTML [...]"
>   ```
> - **Decisão após a resposta:** Aceita a matriz rígida de arquivos permitidos vs. proibidos; rejeitados `StaticFiles` na raiz, Google Fonts/CDN, 4ª ação de cortesia no domínio e LLM reordenando aliases. Núcleo permaneceu intacto com `725` testes.

---

### 2.2 Antigravity

O **Antigravity** foi a ferramenta que **mais utilizei ao longo de todo o projeto**, pois atuou como a camada central de validação, engenharia de prompts, auditoria e governança. Desde o início, todo o trabalho dentro dele girou em torno das **políticas oficiais do Case Next AI — Grupo OLX** (`politica_atendimento.md` e `dicionario_layouts.md`) e de práticas de *IAOps* voltadas à economia de tokens. Assim, o Antigravity impedia que o código ou a documentação fossem inferidos fora das regras oficiais, funcionando como um filtro crítico contínuo sobre o Claude Code.

**Supervisão humana ativa:** participei diretamente de todas as etapas do Claude Code e do Antigravity. Li ao máximo as respostas de ambas as ferramentas para tomar cada decisão; sempre que algum ponto parecia incoerente, pesquisava e validava no **Gemini Chat (Auto / Pro)** (meu repositório de dúvidas e pesquisas) ou no próprio Antigravity antes de seguir. Também **não permiti commits autônomos sem autorização**: revisei e executei manualmente a maioria dos commits. Apenas em alguns momentos pontuais — quando precisei operar remotamente fora do computador enquanto realizava estudos — solicitei e autorizei explicitamente o Claude Code a executar o commit (no histórico Git, os 32 commits usam minha autoria local; 4 deles trazem o trailer explícito `Co-Authored-By: Claude Sonnet 5.5`: `20a05dd`, `47dfb3c`, `5ed7c7a` e `9927d62`, nas Fases 2A–3A). Aceitei sem nova rodada apenas ajustes triviais em que eu já tinha certeza absoluta.

#### Separação de chats e boas práticas

Organizei o Antigravity em **2 projetos ativos** (separando o workspace de prompts/documentação do repositório `agente-juca`) e **5 chats especializados**, cada um focado em uma única responsabilidade para evitar poluição de contexto e desperdício de tokens:

| Chat / Frente | Função no fluxo | Regra de ouro (contexto e tokens) |
| :--- | :--- | :--- |
| **1. Criação de Prompt / Tools (Skills)** *(Prompts & Docs)* | Primeiro chat criado. A partir do manual feito no Claude, estruturou todas as skills em `.agent/skills/` e os refinamentos feitos ao longo do desenvolvimento. Na prática, foi usado exclusivamente para skills (não criei tools avulsas). | Prompt padrão com papel, objetivo e regras de economia de tokens; nenhuma fase de código começava sem a respectiva skill definida. |
| **2. Revisão do Prompt** *(`agente-juca`)* | Traduziu o manual e o parecer da etapa anterior no próximo prompt pronto para o Claude Code, já no formato XML esperado. | Indicar exatamente qual skill ativar (nunca todas de uma vez), deixando o prompt tão conciso que no Claude Code bastava rodar `/plan` e aprovar. |
| **3. Revisão de Alinhamento (`CLAUDE.md`)** *(`agente-juca`)* | Recebeu a resposta de cada entrega do Claude Code e auditou se tudo cumpria rigorosamente o `CLAUDE.md` e as políticas do case (usando a skill `revisor-alinhamento`). | Devolver uma confirmação enxuta de poucas linhas (aprovado ou achados), pronta para colar de volta na Revisão do Prompt sem queimar tokens. |
| **4. Verificação de Pontos de Atenção** *(`agente-juca`)* | Entrou em uso nas etapas críticas (como sessões `/grill-me`) para investigar riscos sutis de domínio, política e bugs antes que se propagassem. | Apontar apenas erros, desvios e riscos reais (ex.: `resposta_rascunho`, `motivo` sem vazamento e `HTTP 404`), sem reescrever o que já estava certo. |
| **5. Atualização de Documentação** *(Prompts & Docs)* | Consolidou o `CLAUDE.md` e manteve atualizados todos os entregáveis em Markdown (`README.md`, `arquitetura.md`, 6 ADRs, qualidade, custo, `uso_ia.md` e `diario.md`). | Somente leitura sobre o código; registrar apenas métricas observadas e trailers reais de commit, nunca inventar números. |

#### Skills construídas e refinadas (`.agent/skills/`)

Como boa prática, decidi não iniciar o desenvolvimento sem skills. As 6 skills abaixo nasceram no chat de *Criação de Prompt / Tools* e foram refinadas iterativamente conforme defeitos reais da base e ajustes de escopo (como os 6 pontos de qualidade/política e a adoção da interface Web):

- **`ingestao-qualidade-dados`:** leitores XML/TXT/Excel, normalização, quarentena rastreada e carga transacional no DuckDB.
- **`dominio-politica-regras`:** domínio puro, 6 regras da política oficial, leitura dinâmica de `restrito` e meta de `0` envios indevidos.
- **`orquestracao-agente-estado`:** grafo próprio de 7 nós, fallback LLM, casos inéditos, sessões multi-turno e `aprendizado/aliases.py`.
- **`integracao-api-operacao`:** FastAPI, WebSocket em tempo real, sandbox isolado e interface Web offline.
- **`avaliacao-confiabilidade-custos`:** split `150/50`, holdout cego, `predicoes.csv`, cache de LLM e telemetria de custos.
- **`revisor-alinhamento`:** auditora 100% somente leitura contra as políticas do case (proibida de ser usada pelo Claude Code para autoaprovação).

#### Fluxo cíclico e práticas de economia de tokens (IAOps)

> **Ciclo padrão de execução de cada bloco/fase**
> 1. **Revisão do Prompt →** monta o prompt estruturado (papel, objetivo, escopo, restrições e 1 única skill autorizada).
> 2. **Claude Code →** recebe o prompt pronto, executa `/plan` para validar o plano e implementa o bloco/fase (quase sem decisões em aberto).
> 3. **Revisão humana →** leio a resposta; se houver dúvida, valido no Gemini Chat (Auto / Pro) ou no Antigravity.
> 4. **Revisão de Alinhamento (`CLAUDE.md`) →** audita a entrega contra as regras e devolve um parecer enxuto de poucas linhas.
> 5. **Retorno à Revisão do Prompt + Documentação →** o parecer enxuto gera o próximo prompt; ao fechar a fase, atualizo os `.md` e realizo o commit (ou autorizo explicitamente em sessões remotas).

- **Skill única sob demanda:** a Revisão do Prompt sempre restringe a tarefa à skill da fase atual — carregar todas de uma vez queimaria tokens sem ganho.
- **Handoff enxuto entre chats:** em vez de colar saídas longas do Claude Code, eu repassava apenas o resumo de aprovação (poucas linhas) da Revisão de Alinhamento.
- **Prompts padronizados e prontos para `/plan`:** a estrutura fixa (papel, objetivo, regras de economia, escopo e verificação) reduzia retrabalho e idas e vindas no Claude Code.
- **Contexto isolado por função:** separar criação de skills, revisão de prompts, auditoria, pontos de atenção e documentação evitou contextos gigantes e deriva de instruções.

#### Prompts-chave utilizados

> **Prompt #1 — Destilação do manual em 6 skills (Chat: Criação de Prompt / Tools)**
> - **Objetivo:** Compactar o manual feito no Claude em 6 arquivos `SKILL.md` independentes (~50–120 linhas cada), com carregamento sob demanda e uma 6ª skill auditora 100% somente leitura.
> - **Trecho-chave (estrutura):**
>   ```xml
>   <papel>Arquiteto de skills para o Agente Juca</papel>
>   <objetivo>destilar docs/manual_desenvolvimento.md em 5 skills operacionais + 1 auditora (revisor-alinhamento)</objetivo>
>   <regras_economia>50–120 linhas por SKILL.md, leitura sob demanda, sem ler dados/entrada/ inteiro</regras_economia> [...]
>   ```
> - **Decisão após a resposta:** Aceita a divisão por fronteira arquitetural (6 skills em `.agent/skills/`) e o realinhamento aos 6 ajustes reais da base; rejeitados LangGraph, RAG/CAG e validação de dígito verificador em CNPJs sintéticos (`99...`).

> **Prompt #2 — Auditoria de alinhamento com `CLAUDE.md` (Chat: Revisão de Alinhamento)**
> - **Objetivo:** Confrontar `CLAUDE.md` e cada entrega do Claude Code contra `politica_atendimento.md` e `dicionario_layouts.md`, devolvendo um parecer enxuto para alimentar o próximo prompt.
> - **Trecho-chave (estrutura):**
>   ```text
>   "Utilize a skill revisor-alinhamento (somente leitura) para auditar a entrega/CLAUDE.md contra
>   a política oficial. Verifique permissão antes da ambiguidade, omissão total de boleto, 0
>   acesso ao holdout e devolva apenas achados ou APROVADA em poucas linhas [...]"
>   ```
> - **Decisão após a resposta:** Aceito o parecer enxuto como handoff para a Revisão do Prompt, `motivo` sem citar centro de custo/protocolo e `sanitizar_identificador` em `api/eventos.py`; rejeitadas 5 opções com `(PAG-...)` no texto e criação de 4ª ação `responder_cortesia` no domínio.

> **Prompt #3 — Fechamento dos 8 entregáveis e ajustes cirúrgicos (Chat: Atualização de Documentação)**
> - **Objetivo:** Consolidar `README.md`, `arquitetura.md`, 6 ADRs, `custo_em_producao.md`, `qualidade_de_dados.md`, `uso_ia.md` e `diario.md` usando apenas métricas verificadas e trailers de commit, sem referências antigas a Kotlin/Android.
> - **Trecho-chave (estrutura):**
>   ```text
>   "Feche a Fase 12 sem inventar métricas nem ler dados brutos ou .duckdb. Alinhe a ordem das 6
>   regras no Mermaid e em politica.py:decidir(), remova referências a kotlin/android/apk, separe
>   o roadmap em docs/evolucao/ e mantenha os trailers reais dos commits [...]"
>   ```
> - **Decisão após a resposta:** Aceitos os 6 ADRs estruturados, a reconciliação com os `725` testes em `27` arquivos e a separação código vs. docs; rejeitados preencher preços de API não confirmados em custos e manter timestamps/logs verbosos de chats no `diario.md`.

---

### 2.3 Gemini Chat (modo Auto / Pro) — Ambiente de Exploração Prévia

Além do Antigravity e do Claude Code, utilizei o **chat padrão do Gemini (Google)** — interface pura, **sem MCP, sem tools e sem integração ao repositório** — como meu *sandbox cognitivo* e camada de triagem. Como já possuía assinatura do Gemini Pro (plano estudantil), mantive o chat preferencialmente no **modo Auto** (mais leve e econômico, recorrendo ao **Pro** apenas em dúvidas mais complexas), evitando gastar tokens ou cota das IAs principais (Claude Code e Antigravity) em conversas exploratórias.

**Apoio a decisões e depuração pontual:** foi nesse chat que testei hipóteses antes de levá-las ao projeto. Quando revisava o código do Claude Code e identificava uma função com falha ou comportamento suspeito, levava apenas o trecho/problema isolado para o Gemini Auto para entender a causa, validar a correção em Python e só então voltar ao Claude Code com um prompt objetivo de ajuste — poupando idas e vindas no ambiente principal.

#### Boas práticas de Engenharia de IA e descarte de *fine-tuning*

Apoiado no livro *AI Engineering* (Chip Huyen), discuti e consolidei nesse chat decisões que moldaram o motor do agente:

- **Determinístico primeiro (*rule-based before LLM*):** como refinar o código para que ele seja autossuficiente antes de acionar uma LLM — resultado comprovado nos `96,60%` dos `7.800` pedidos resolvidos sem nenhuma chamada de modelo.
- **Prompt Caching e Exact Cache local:** estruturar o prompt de extração (`extracao_v1.md`) com parte fixa no início (regras, schema JSON e exemplos) e dados variáveis no final, somado ao cache exato em `cache_llm.duckdb`.
- **Descarte de *fine-tuning*:** avaliei usar *fine-tuning*, mas descartei por não ser viável neste contexto — exigiria alto custo e esforço de treinamento/manutenção, dificultaria a auditoria em compliance financeiro e não refletiria instantaneamente novos apelidos cadastrados pelo Financeiro. Em vez disso, adotei aprendizado sem retreino via `aliases_aprendidos` e `memoria_casos` com confirmação humana (`confirmado_por`), registrado no [ADR 005](./adr/005-cascata-llm-e-aprendizado-sem-retreino.md).
- **Saída estruturada mínima e avaliação cega:** JSON curto com teto rígido de tokens (`LLM_MAX_TOKENS`) e separação estrita do holdout (`150` dev / `50` holdout) para medir ganho real sem vazamento.

#### Conceitos de Data Mesh aproveitados (sem implementar Data Mesh completo)

Inicialmente cogitei adotar uma arquitetura **Data Mesh** completa, mas nas discussões com o Gemini entendi que ela é voltada a múltiplos times e domínios distribuídos — superdimensionada para um único agente em monólito modular com DuckDB local. Em vez de adotar o Data Mesh inteiro, aproveitei **quatro princípios práticos** no código para garantir integridade dos dados:

- **Contratos de Dados (*Data Contracts*):** validação explícita na entrada com schemas Pydantic (`Comprovante`, `Pedido`, `Decisao` em `dominio/modelos.py`), isolando registros inválidos na tabela `comprovantes_quarentena` com rastreabilidade do motivo.
- **Separação orientada a domínio:** tabelas bem delimitadas por responsabilidade (`comprovantes`, visão `pagamentos`, `centros_de_custo`, `fornecedores`, `solicitantes`, `pedidos`, `auditoria` e `aliases_aprendidos`).
- **Dados como produto e linhagem:** exposição da visão consolidada `pagamentos` (`143.620` protocolos, 1 linha por pagamento com 2ª via priorizada) e da tabela `carga_arquivos`, preservando `arquivo`, `linha_origem` e `cc_origem`.
- **Governança automatizada em código:** normalização canônica (`ISO-8601`, `Decimal`, CPF/CNPJ sem dígito verificador), mascaramento automático (conta e boleto) e isolamento físico de bancos (`agente.duckdb`, `sandbox.duckdb` e `:memory:`).

#### Raio-X inicial e tratamento em duas etapas

Antes de iniciar a Fase 1, usei o Gemini para planejar o diagnóstico dos 175 arquivos brutos — evitando tratar tabelas manualmente — por meio de scripts curtos de exploração em Python (`scripts_testes/raio_x.py`, `inspecionar_base.py` e `inspecionar_detalhes.py`). Esse "raio-x" inicial compactou o mapeamento de encodings, layouts (XML, TXT pipe/posicional e Excel) e defeitos antes da primeira linha do agente, agilizando muito a Fase 1A. Depois, durante o desenvolvimento no Claude Code e as auditorias no Antigravity, esse tratamento foi refinado de forma contínua (por exemplo, na recuperação dos `953` centros de custo sem hífen/prefixo e dos `3.131` registros em XMLs malformados).

#### Prompts-chave utilizados

*Nota: os blocos abaixo registram a estrutura fiel dos prompts utilizados no chat externo do Gemini (modo Auto / Pro), reconstruída a partir de `docs/uso_ia.md`, `docs/HISTORICO_IA.md` e das notas de desenvolvimento.*

> **Prompt #1 — Raio-X inicial da base de 175 arquivos (antes da Fase 1A)**
> - **Objetivo:** Evitar o tratamento manual de planilhas brutas, criando scripts curtos em Python para mapear encodings, layouts e defeitos de forma agregada antes de iniciar o agente.
> - **Trecho-chave (estrutura):**
>   ```text
>   "Tenho 175 arquivos heterogêneos (XML, TXT e Excel) com layouts variados. Em vez de tratar
>   manualmente, me ajude a estruturar um script de raio-x em Python que inspecione encodings,
>   colunas, linhas truncadas e totais agregados sem despejar registros inteiros [...]"
>   ```
> - **Decisão após a resposta:** Aceita a exploração via `scripts_testes/raio_x.py`, `inspecionar_base.py` e `inspecionar_detalhes.py`, agilizando a Fase 1A e embasando [`docs/qualidade_de_dados.md`](./qualidade_de_dados.md); rejeitado o tratamento manual de tabelas.

> **Prompt #2 — Validação de Data Mesh e descarte de *fine-tuning* (*AI Engineering*)**
> - **Objetivo:** Avaliar se fazia sentido adotar Data Mesh completo e *fine-tuning* para o agente, comparando custo, integridade de dados e aderência ao compliance financeiro (apoiado em Chip Huyen).
> - **Trecho-chave (estrutura):**
>   ```text
>   "Estou desenhando um agente financeiro de comprovantes com DuckDB local e 150 mil registros.
>   Faz sentido aplicar Data Mesh completo ou fine-tuning para ensinar apelidos de fornecedores?
>   Compare com contratos de dados, Prompt Caching e memória de aliases [...]"
>   ```
> - **Decisão após a resposta:** Rejeitados Data Mesh completo e *fine-tuning* (alto custo/complexidade e baixa auditabilidade); aceitos os 4 princípios práticos de Data Mesh (Contratos Pydantic + quarentena, domínio, dados como produto e linhagem), *Prompt Caching* e `aliases_aprendidos` com `confirmado_por` (ADR 005).

> **Prompt #3 — Triagem de testes manuais e refinamento pós-entrega**
> - **Objetivo:** Transformar falhas e comportamentos anotados no bloco de notas durante os testes manuais (ou trechos isolados de funções do Claude Code) em decisões objetivas antes de gastar tokens no ambiente principal.
> - **Trecho-chave (estrutura):**
>   ```text
>   "Testei o agente manualmente e anotei estes comportamentos (ex.: 'obrigado' escalando para o
>   Financeiro, busca por fornecedor retornando opções demais, função com falha). Como resolver de
>   forma segura e determinística sem alterar as 6 regras do núcleo congelado? [...]"
>   ```
> - **Decisão após a resposta:** Aceita a triagem em 2 rodadas de refinamento fora do núcleo (`eh_cortesia` por lista fechada, teto de `5` opções clicáveis, `justificativa_interna` vs. `mensagem_solicitante` e correções de UI); rejeitado alterar `extrair.py`/`buscar.py` após a Fase 8.

---

### 2.4 Skills, Bloqueios e Regras Rígidas

Cada skill em `.agent/skills/` foi desenhada no Antigravity a partir das **fases do manual criado no Claude** e ancorada nas políticas oficiais do case, para que o desenvolvimento cumprisse o plano sem desvios. Todas seguem uma arquitetura enxuta com **escopo fechado e contrato explícito**: domínio único, objetivo, checklist verificável, arquivos permitidos, restrições do que não pode ser alterado e preservação do estilo original do autor — sem floreios nem reescritas criativas onde há texto de segurança e compliance.

#### Como os bloqueios garantem aderência às 6 regras da política

- **Policy-as-code (domínio puro):** as 6 regras ficam codificadas de forma determinística em `dominio/politica.py` e são validadas antes de qualquer resposta. A LLM não decide permissão e não consegue contornar esse gate.
- **Proibição de envio sem permissão:** quando a política avalia permissões via `centros_de_custo` (leitura dinâmica da coluna `restrito`) e retorna `pode_enviar = False`, tanto a API quanto a interface Web bloqueiam a ação de envio.
- **Anti-enumeração em Regra 1 e Regra 2:** permissão é avaliada antes da ambiguidade, e o rascunho/resposta para folha restrita (`REGRA_1`) e outra área (`REGRA_2`) é idêntico e genérico, sem confirmar a existência do pagamento.
- **Mascaramento na origem:** por segurança e sigilo bancário (Regra 4), `codigo_barras` nunca é selecionado nas queries nem exposto nas respostas (omissão total em boletos de 44–47 dígitos), e `conta_destino` passa sempre por `mascarar_conta` (máx. 4 dígitos finais).

#### Regras rígidas de Engenharia de IA e isolamento em sandbox

- **Arquitetura em camadas e SQL encapsulado:** zero regras de negócio nas rotas HTTP FastAPI ou no JS; todo SQL fica parametrizado e encapsulado em `adaptadores/repositorio/duckdb.py` sobre conexão única.
- **Cascata determinística em grafo (código acima da LLM):** por ser um agente financeiro, a integridade exige que o código resolva tudo o que é previsível. O fluxo em grafo (`GrafoAgente`, 7 nós) opera de forma determinística por padrão; a LLM entra apenas de modo opcional (fallback de extração e apoio *lazy* de rascunho no Financeiro), sempre com *human-in-the-loop* na hora certa.
- **Separação interno vs. externo:** códigos internos de regra e `justificativa_interna` ficam restritos à auditoria; o solicitante recebe apenas texto sanitizado (`mensagem_solicitante`, ≤ 5 linhas) no tom sóbrio do Juca.
- **Isolamento de ambientes (Sandbox):** testar diretamente na base oficial (`agente.duckdb`) poderia corromper dados e invalidar as predições oficiais. Por isso, o agente opera em três bancos físicos isolados: `agente.duckdb` (base oficial congelada), `sandbox.duckdb` (`AMBIENTE=sandbox`, padrão, com 7 cenários YAML e porte configurável de ~50 a ~150.000 linhas via `--tamanho`/`--seed`) e DuckDB `:memory:` efêmero no comando `uv run agente testar-individual` (exportando rascunhos em quarentena para `cenarios/propostos/`).

---

### 2.5 Assinaturas e Custos no Desenvolvimento

*Nota: os valores abaixo referem-se exclusivamente às assinaturas das ferramentas de apoio ao desenvolvimento (custo total aproximado de **R$ 120,00**). O custo de execução do agente via API (`USD 0,00` no Ollama local; `275` chamadas reais — `222.269` tokens de entrada e `11.076` de saída — no exercício oficial) e a projeção em produção constam em [`docs/custo_em_producao.md`](./custo_em_producao.md).*

| Assinatura | Valor | Papel principal | Consumo real observado de cota |
| :--- | :--- | :--- | :--- |
| **Claude Pro** *(adquirida para o projeto)* | R$ 110,00 | Criação do manual (chat) e implementação pesada via Claude Code (`Sonnet 5.5`). | **`34%` consumidos** da cota semanal (`0%` na nova janela de 5 h; `Cache hit 95%` na última sessão). *Ver observação abaixo.* |
| **Gemini Pro (plano estudantil)** *(já existente há ~1 ano)* | R$ 10,00/mês | Antigravity (ferramenta mais usada: 5 chats, validações e docs) + Gemini Chat (Auto/Pro). | **`34%` restantes (`66%` consumidos)** da cota semanal (`83%` restantes / `17%` consumidos na janela de 5 h). |

> **Observação sobre o consumo do Claude Pro (`34%`):** esse percentual era para estar **bem abaixo** (o núcleo inteiro do agente, API, sandbox e frontend básico consumiram cerca de `20%–25%` da cota semanal). O aumento até `34%` ocorreu porque decidi desenvolver uma versão mais elaborada do frontend com a **identidade visual do Juca**; essa alteração **quebrou o código**, então voltei atrás (*rollback*) e mantive o **frontend básico funcional** para preservar a estabilidade da entrega.

#### Evidências de consumo de cota (prints oficiais)

| Claude Code (`Claude Pro` — `34%` semanal) | Antigravity (`Gemini Models` — `34%` restantes / `66%` consumidos) |
| :---: | :---: |
| ![Uso Claude Pro](./img/uso_claude_pro.png) | ![Uso Antigravity Gemini](./img/uso_antigravity_gemini.png) |

---

### 2.6 Julgamento Crítico: Sugestões Aceitas, Ajustadas e Rejeitadas

Abaixo registro 8 decisões reais em que revisei e direcionei a saída da IA — incluindo momentos em que o Claude Code **interrompeu a execução e pediu permissão explícita** por tocar arquivos fora do escopo fechado, e as escolhas decisivas nas fases de avaliação (`dev` e `holdout`) que sustentaram os **`98,00%` de acurácia com `0` envios indevidos**:

| Fase / Tema | Sugestão da IA / Situação | Decisão | Motivo técnico e ação manual |
| :--- | :--- | :--- | :--- |
| **Fase 1 (1B)** — Quarentena e Excel | Validar dígito verificador de CNPJs e desempatar 2ª vias pela coluna `Emissão` do Excel. | **Rejeitada** | CNPJs sintéticos começam com `99` e `Emissão` guarda a via (`1ª`/`2ª`), não timestamp. Mantido desempate por `emitido` (XML) + fallback determinístico. |
| **Fase 5 (5B)** — Escopo restrito | Claude Code parou e pediu permissão para rodar `uv add rapidfuzz` e criar `tests/test_nos.py` (fora da lista). | **Aceita (com aval)** | Autorizei ambas as extensões controladas: `rapidfuzz` instalado via `uv` e `tests/test_nos.py` criado com `42` testes dos 7 nós em memória. |
| **Fase 6** — Otimização / `rapidfuzz` | Relaxar o corte do `rapidfuzz` (`88`) ou criar regex frágeis para os `8` erros de extração nos `150` de `dev`. | **Rejeitada / Ajustada** | Em vez de afrouxar o corte e arriscar falsos positivos nos `8.000` pedidos, mantive o corte `88`, otimizei o cache do catálogo (`70,9 s → 17,2 s`) e deleguei os `8` casos ambíguos ao fallback LLM — elevando `dev` e `holdout` de `94,67%` para **`98,00%`** (`0` envios indevidos). |
| **Fase 7 (7B)** — Retry de API | Em falha de API, `ProvedorAPI` devolvia extração vazia e o nó `extrair` repetia até `4` HTTP/pedido. | **Ajustada** | Autorizei editar 1 linha em `validacao.py` (fora do escopo) para tratar o vazio como degradação segura, reduzindo para no máximo `2` HTTP/pedido. |
| **Fase 8 (8A–8B)** — Holdout / `404` | Reescrever `ProvedorAPI` para o endpoint `/interactions` após erro `HTTP 404` no holdout. | **Rejeitada / Ajustada** | Mantive o adaptador OpenAI-compatível, corrigi apenas a URL (`.../v1beta/openai/chat/completions`), arquivei o `404` (`metricas_holdout_sem_llm.json`) e fechei `98,00%` no holdout e `7.800` predições com `0` violações. |
| **Fase 11 (11C)** — Rotas *lazy* | Claude Code pediu autorização para editar ~6 linhas em `api/app.py` (fora do escopo) para publicar `gerador_texto` e `fornecedores`. | **Aceita (com aval)** | Aprovei a extensão pontual para ligar `/sugerir-rascunho` e `/sugerir-alias` de ponta a ponta no servidor real, mantendo núcleo congelado. |
| **Fase 13 (13A)** — Anti-enumeração | Listar 5 opções com `(PAG-...)` no texto de `pedir_informacao` e rascunhos distintos para folha vs. outra área. | **Rejeitada** | Estourava 5 linhas e vazava protocolo/tipo de bloqueio. Mantidos até 5 chips clicáveis sem protocolo e rascunho idêntico para `REGRA_1` e `REGRA_2`. |
| **Fase 13 (UI)** — Identidade visual do Juca | Aplicar camada visual elaborada do Juca nos cabeçalhos e interface sobre o frontend básico (com rótulos de `"Tablet"` e `"Notebook"`). | **Ajustada e depois revertida (*rollback*)** | Removi inicialmente os rótulos de `"tablet"` e `"notebook"` para focar nos perfis de negócio, mas a mudança visual acabou **quebrando o código do frontend**. Voltei atrás e mantive o **frontend básico funcional** (estável, offline e endurecido com `66eee2d` e `16e9577`). |

---

## 3. Relato de formalização inicial de ideias, estruturas e engenharia (método pessoal)

O Agente Juca foi o projeto **mais ambicioso e com maior uso de IA** que já conduzi — praticamente 100% apoiado por LLMs, com exceção de edições manuais pontuais (em alguns arquivos JSON, funções específicas e revisões diretas neste próprio documento). Ele reforçou a disciplina pessoal que aplico para tirar qualquer projeto do zero com apoio de IA sem perder o controle técnico.

### 3.1 Início do projeto — Estruturação de ideias e decisões

- **Etapa 1 — Exploração falada (*Speak*) e contexto técnico:** sempre começo tirando tudo da minha mente por voz — exatamente como redigi esta documentação — e discutindo diretamente com a LLM (neste projeto, o Claude). Não delego no vazio: agrego minhas próprias skills técnicas, resumos de estudos e experiência prévia para provocar soluções (*"não dá para estruturar essa função ou API desse jeito?"*) até a ideia ficar redonda.
- **Etapa 2 — Refinamento e criação do manual prévio (aprender enquanto programo):** em todo projeto que começo, crio um manual antes de escrever qualquer linha de código. Para mim, o manual não serve apenas para gerar skills e guiar o Claude Code — ele existe principalmente para me ensinar. Mesmo quando já conheço parte do tema, peço à IA que explique os conceitos técnicos e as melhores práticas como para uma pessoa leiga, do zero. Assim eu programo e aprendo ao mesmo tempo, e continuo refinando o manual conforme descubro pontos novos durante o desenvolvimento.
- **Etapa 3 — Iteração crítica com LLMs (nunca copiar e colar):** não trabalho no escuro nem aceito código sem entender. Embora algum detalhe pontual possa escapar na correria, faço questão de acompanhar o processo de ponta a ponta — da escrita até o commit. Mesmo quando quem digita o código é o Claude Code, eu domino as regras de negócio, a política, o fluxo completo do agente, onde ele pode errar e o que fazer para evitar o erro. Isso me permite antecipar falhas antes que aconteçam e validar cada entrega com senso crítico.
- **Etapa 4 — Transição para execução (um dia inteiro só planejando):** somente depois de consolidar o manual é que inicio o código. Dediquei um dia inteiro exclusivamente à fase de ideias, decisões e refinamento do manual com o Claude. Para mim, essa é a etapa mais crítica: quando tudo já está premeditado, a execução flui rápido e com poucos erros — tanto que os principais resultados saíram praticamente de primeira (`94,67%` no baseline 100% sem LLM e `98,00%` em `dev` e no holdout cego com `0` envios indevidos).

### 3.2 Meio do projeto — Execução guiada pelo manual

Durante a execução, segui o manual à risca com as 6 skills, prompts estruturados e agentes alinhados ao direcionamento original. Essa disciplina sustentou a eficácia do núcleo: **`98,00%` de acurácia em `dev` (`147/150`) e no `holdout` (`49/50`)**, **`0` envios indevidos**, **`96,60%` dos `7.800` pedidos resolvidos sem LLM** (`0` violações de integridade) e **`725` testes em `27` arquivos**.

**Lição aprendida na reta final (front-end):** os poucos bugs relevantes apareceram justamente quando comecei a acelerar no final, tentando deixar o front-end mais bonito com pressa. Por conectar a API e respeitar as travas das skills, o front-end exige o mesmo cuidado — ao aplicar o **frontend com a identidade visual elaborada do Juca**, o código acabou quebrando e gerou um gasto extra de tokens no Claude Code (elevando o consumo semanal até `34%`). Por responsabilidade técnica, **voltei atrás (*rollback*) e deixei o frontend básico funcional**, preservando a estabilidade da entrega e adiando o redesign visual para implementações futuras.

### 3.3 Fim do projeto — Verificação crítica e excelência

Na reta final, concentrei a validação técnica no **Antigravity** (motivo pelo qual foi onde mais consumi cota semanal), mantendo o **Claude Code** focado apenas em código. Assim que o agente ficou pronto, parti para **testes manuais reais** tentando "quebrar" o fluxo: enviando pedidos incompletos, mensagens seguidas, tentativas de borda e cortesias.

Anotei cada achado em um **bloco de notas** e levei essas críticas para o **Gemini Chat (modo Auto / Pro)** para discutir o que melhorar antes de voltar ao Claude Code. Com base exclusivamente nesses testes manuais, executei **duas rodadas completas de refinamento pós-entrega** (registradas no histórico Git): a primeira focada em operação e resiliência (copiloto em português natural, busca segura de pagamentos, chat contínuo em 4 abas, separação de `justificativa_interna` vs. `mensagem_solicitante`, teto de `5` opções, cortesias sem escalar, sandbox configurável e filtro `WinError 10054`); e a segunda focada em endurecimento da interface básica (humanização de textos, travas de duplo clique, correção de corrida no detalhe e conexão das sugestões *lazy* do copiloto, após o *rollback* do redesign visual que havia quebrado o frontend).
