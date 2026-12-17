<div align="center">
  <img src="./docs/img/juca_banner_hero.png" width="100%" alt="Agente Juca — Seu Juca, o Organizador de Comprovantes" />
  <p>
    <a href="#1-premissa-do-agente-e-resultados-medidos">Premissa e Resultados</a> &nbsp;&middot;&nbsp;
    <a href="#2-como-utilizar-o-projeto">Como Utilizar</a> &nbsp;&middot;&nbsp;
    <a href="#3-sistema-em-funcionamento-e-aprendizado-de-apelidos">Sistema em Funcionamento</a> &nbsp;&middot;&nbsp;
    <a href="#4-escopo-e-identidade-visual">Escopo e Identidade Visual</a> &nbsp;&middot;&nbsp;
    <a href="#5-próximos-passos-e-prontidão-para-produção">Prontidão para Produção</a>
  </p>
</div>

---

## 1. Premissa do Agente e Resultados Medidos

O **Agente Juca** automatiza a triagem, consulta e entrega de comprovantes de pagamento entre departamentos solicitantes e o time Financeiro a partir de um princípio arquitetural central:

> **Determinístico primeiro; a LLM não decide permissão nem consulta o banco diretamente.**

Em rotinas financeiras, delegar controle de acesso ou busca de valores diretamente a um modelo de linguagem eleva o risco de erro factual, exposição indevida de dados e custo variável. Por isso, o Juca executa em cascata determinística (*policy-as-code* e *fail-closed*): o código Python trata a identificação do solicitante, a extração estruturada, a consulta SQL no DuckDB e as 6 regras da política de atendimento. A LLM entra apenas como fallback opcional para extração em pedidos ambíguos e como apoio sob demanda (*lazy*) de rascunho no painel do Financeiro, sem acesso ao DuckDB e sem capacidade de contornar bloqueios de política.

### Resultados Observados no Case

| Indicador | Resultado Medido | Escopo da Medição e Observação |
| :--- | :--- | :--- |
| **Acurácia em desenvolvimento** | **98,00%** (`147/150`) | Split `dev` (`n = 150`). Baseline sem LLM atingiu `94,67%`; precisão `1,00` na classe `enviar` neste recorte. |
| **Acurácia em holdout cego** | **98,00%** (`49/50`) | Split `holdout` (`n = 50`, execução única). Mesmo índice do `dev`, sem degradação observada no recorte (cada caso equivale a `2,0 p.p.`); único erro foi `enviar -> pedir_informacao` (lado conservador). |
| **Envios indevidos e integridade** | **0 ocorrências** | Medido nos `200` pedidos rotulados (`150` dev + `50` holdout), nas `7.800` predições (`resultados/metricas_previsao.json`) e nos `7` cenários do sandbox (conta mascarada em até 4 dígitos; boleto omitido). |
| **Predições oficiais (`7.800` pedidos)** | **96,60% sem LLM** | `265` chamadas ao provedor (`1` falha pontual degradada com segurança para o fluxo determinístico); `275` chamadas no total do exercício de `8.000` pedidos (`7` dev + `3` holdout + `265` predições). |
| **Ingestão e qualidade de dados** | **143.620 protocolos** | Extraídos de `175` arquivos (XML, TXT, Excel): `150.001` registros processados (excluindo `439` linhas estruturais ignoradas) e `4.575` em quarentena rastreada (`3,05%`). |
| **Suíte automatizada** | **725 testes** | Distribuídos em `27` arquivos (`pytest`, `ruff check`, `ruff format --check` e `mypy src/`), executados offline. |

> **Contrato das predições ([`resultados/predicoes.csv`](./resultados/predicoes.csv)):** soma `7.800` pedidos sem gabarito aos `200` avaliados no split `150/50` (`8.000` pedidos da base). Replica o cabeçalho de 5 colunas de `respostas_treino.csv`, mantendo `protocolo` e `arquivo` vazios quando a ação é `pedir_informacao` ou `escalar`.

### Mapa dos Entregáveis

| Entregável | Conteúdo |
| :--- | :--- |
| [`docs/arquitetura.md`](./docs/arquitetura.md) | Arquitetura hexagonal modular, grafo de 7 nós (Mermaid), ordem das 6 regras e controles de segurança. |
| [`docs/adr/`](./docs/adr/) | 6 ADRs: política como código (`001`), DuckDB (`002`), grafo próprio (`003`), SQL vs. RAG/CAG (`004`), cascata LLM (`005`) e interface Web (`006`). |
| [`docs/qualidade_de_dados.md`](./docs/qualidade_de_dados.md) | Diagnóstico dos 175 arquivos, anomalias recuperadas e critérios de quarentena. |
| [`docs/custo_em_producao.md`](./docs/custo_em_producao.md) | Consumo medido de tokens, fórmula de projeção mensal (Ollama local vs. nuvem) e travas de orçamento. |
| [`docs/uso_ia.md`](./docs/uso_ia.md) | Uso de IA no desenvolvimento, governança, prompts e custos de assinatura ([versão PDF](./docs/pdf/Utilizacao_IA_Agente_Juca.pdf)). |
| [`docs/integracao.md`](./docs/integracao.md) | Referência de integração via API REST + WebSocket e biblioteca Python embarcada. |
| [`docs/evolucao/roadmap_e_producao.md`](./docs/evolucao/roadmap_e_producao.md) | Roadmap priorizado e requisitos obrigatórios para ambiente de produção. |
| [`docs/manual_desenvolvimento.md`](./docs/manual_desenvolvimento.md) | Manual de planejamento fase a fase (Fases 1 a 12) que guiou a construção do agente e as skills de IA. |
| [`resultados/predicoes.csv`](./resultados/predicoes.csv) | 7.800 predições acompanhadas das métricas agregadas em `resultados/metricas_*.json`. |
| [`cenarios/`](./cenarios/) e [`tests/`](./tests/) | 7 cenários YAML executáveis no sandbox e 725 testes automatizados. |

---

## 2. Como Utilizar o Projeto

### Pré-requisitos e Instalação

- **Python 3.12+** e **[uv](https://docs.astral.sh/uv/)**
- *(Opcional)* **Ollama local** ou **chave de API OpenAI-compatível / Gemini** apenas se quiser ativar `--com-llm`

```bash
git clone https://github.com/Uaugusto098/AI-Agente-Juca-Next_AI-Project.git
cd AI-Agente-Juca-Next_AI-Project
uv sync
```

### Base de Dados e Configuração (`.env`)

1. **Base bruta do case (para carga oficial e avaliação):** coloque os arquivos originais em `dados/entrada/base_candidato/`. Os bancos processados (`agente.duckdb`, `sandbox.duckdb` e `cache_llm.duckdb`) são gerados automaticamente em `dados/processados/`.

```text
dados/entrada/base_candidato/
├── centros_de_custo.xlsx
├── comprovantes/
│   ├── xml/
│   ├── txt/
│   └── excel/
├── pedidos/
│   ├── pedidos.csv
│   ├── slack_export.json
│   └── emails/             # arquivos .eml
└── treino/
    └── respostas_treino.csv
```

2. **Configuração padrão (`.env` mínimo — sandbox + Ollama local, custo zero):** copie [`.env.example`](./.env.example) para `.env`. Quando variáveis `LLM_*` são omitidas, `config.py` usa Ollama local por padrão (`http://localhost:11434/v1`, modelo `qwen2.5:7b`, `LLM_MAX_CHAMADAS=25`, `LLM_MAX_TOKENS=200`):

```env
AMBIENTE=sandbox
CAMINHO_BASE=dados/entrada/base_candidato
CAMINHO_DUCKDB=dados/processados/sandbox.duckdb
# Opcional para explicitar o padrão local (Ollama):
# LLM_BASE_URL=http://localhost:11434/v1
# LLM_MODELO=qwen2.5:7b
```

3. **Configuração alternativa (provedor em nuvem OpenAI-compatível / Gemini):** caso queira reproduzir a medição oficial em nuvem em vez do Ollama local, sobrescreva as variáveis abaixo no `.env`:

```env
LLM_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai
LLM_MODELO=gemini-3.5-flash-lite
LLM_API_KEY=sua_chave_aqui
LLM_MAX_CHAMADAS=25
LLM_MAX_TOKENS=200
```

> **Separação entre Terminal (CLI) e Interface Web (UI):**
> Nem todas as rotinas existem na interface Web. Carga oficial (`carregar`), avaliação (`avaliar` / `avaliar-holdout`), predições (`prever`), testes (`pytest`), geração do sandbox (`sandbox`) e o **Teste Individual em memória (`testar-individual`)** rodam exclusivamente pelo terminal. A Interface Web cobre a operação interativa do Departamento e do Financeiro.

---

### A. Comandos no Terminal (CLI)

**1. Carga oficial dos 175 arquivos (gera `dados/processados/agente.duckdb`)**
```bash
uv run agente carregar
```
Ingere XML, TXT, Excel, cadastros e pedidos, valida cada registro por contrato Pydantic com quarentena rastreada e cria a visão canônica `pagamentos`. Imprime apenas contagens agregadas, sem expor dados sensíveis.

**2. Amostra rápida de validação (10 pedidos de dev)**
```bash
uv run agente amostra
```
Executa os 10 primeiros pedidos de `dev` no fluxo determinístico, registra a trilha em `auditoria` e imprime o rastro sanitizado por nó. Retorna erro caso identifique qualquer vazamento de conta ou boleto.

**3. Avaliação no conjunto de desenvolvimento (`n = 150`)**
```bash
uv run agente avaliar --sem-llm
uv run agente avaliar --com-llm
```
Calcula acurácia, precisão/recall por classe, envios indevidos e integridade de saída, gravando `resultados/metricas_treino.json`. Com `--com-llm`, utiliza `cache_llm.duckdb` isolado e respeita `LLM_MAX_CHAMADAS`. *(O holdout cego possui trava de execução única em `uv run agente avaliar-holdout`.)*

**4. Geração das predições oficiais (`7.800` pedidos)**
```bash
uv run agente prever --com-llm --max-chamadas 600
```
Processa todos os pedidos sem gabarito, grava `resultados/predicoes.csv` e `resultados/metricas_previsao.json` e valida cabeçalho, duplicidade e integridade. Passe `--sem-llm` para executar sem chamadas externas.

**5. Preparação do Sandbox sintético e validação dos 7 cenários**
```bash
uv run agente sandbox --tamanho media --seed 42
```
Recria `dados/processados/sandbox.duckdb` com dados sintéticos reprodutíveis (`pequena` ~50, `media` ~5.000 ou `grande` ~150.000 comprovantes), executa os 7 cenários de [`cenarios/`](./cenarios/) e limpa as tabelas dinâmicas ao final para a demonstração começar zerada.

**6. Teste Individual em memória (`:memory:`) — somente via terminal**
```bash
uv run agente testar-individual --solicitante Marketing --sem-llm
```
Abre um REPL interativo sobre um DuckDB `:memory:` efêmero (relógio fixo `20/03/2025`), sem abrir nem modificar `agente.duckdb` ou `sandbox.duckdb`. Suporta `--com-llm`, `--salvar-artefatos` (grava pacote sanitizado em `saida/teste_individual/`) e `/exportar` (gera proposta de cenário em `cenarios/propostos/`).

**7. Suíte de testes e verificações estáticas**
```bash
uv run pytest
uv run ruff check .
uv run ruff format --check .
uv run mypy src/
```
Roda os 725 testes automatizados offline, lint, verificação de formatação e checagem de tipos em `src/`.

---

### B. Interface Web (Departamento e Financeiro)

> [!WARNING]
> **Aviso de Segurança Operacional (Demonstração vs. Produção):**
> A interface Web atual foi construída para **demonstração local e avaliação em ambiente controlado**, sem autenticação corporativa (SSO/OAuth/RBAC) nem TLS nativo — o seletor de solicitante existe para simular perfis durante testes no sandbox.
> - **Não exponha o servidor em rede aberta ou corporativa (`--host 0.0.0.0`) apontando para dados financeiros reais (`AMBIENTE=producao`)** sem antes implementar autenticação, controle de acesso (RBAC), TLS e isolamento de rede (ver [`docs/evolucao/roadmap_e_producao.md`](./docs/evolucao/roadmap_e_producao.md)).
> - Para testes locais na própria máquina, prefira `--host 127.0.0.1` em modo `AMBIENTE=sandbox`. Use `--host 0.0.0.0` apenas em rede isolada de demonstração com dados sintéticos (`sandbox`).

Para rodar localmente com dados sintéticos (`AMBIENTE=sandbox`):

```bash
uv run agente sandbox
uv run agente servir --host 127.0.0.1 --port 8000
```
*(Adicione `--com-llm` apenas se quiser testar fallback LLM e rascunho assistido no Financeiro.)*

Rotas no navegador:
- **Hub inicial:** `http://127.0.0.1:8000/`
- **Departamento (solicitante):** `http://127.0.0.1:8000/ui/departamento`
- **Financeiro (analista):** `http://127.0.0.1:8000/ui/financeiro`
- **Swagger / OpenAPI:** `http://127.0.0.1:8000/docs`
- **Healthcheck:** `http://127.0.0.1:8000/saude`

**Notas operacionais:**
- **Processo escritor único no DuckDB:** o servidor mantém uma única conexão DuckDB aberta durante seu ciclo de vida; encerre o `servir` antes de rodar `uv run agente sandbox` ou `uv run agente carregar`.
- **Inspeção local sobre a base carregada:** caso deseje testar a interface localmente (`127.0.0.1`) sobre `agente.duckdb`, altere `AMBIENTE=producao` no `.env` apenas na sua estação isolada e retorne para `AMBIENTE=sandbox` ao terminar.

---

### C. Como Integrar na Sua Aplicação

O núcleo desacoplado permite integração via **API REST + WebSocket** (`POST /pedidos`, `/financeiro/escalados/...`, `WS /ws/eventos`) ou como **biblioteca Python embarcada** (`montar_grafo_duckdb` em `container.py` e 4 portas `Protocol` em `dominio/portas.py`).

**Referência completa (payloads, endpoints e código Python):** [`docs/integracao.md`](./docs/integracao.md).

---

## 3. Sistema em Funcionamento e Aprendizado de Apelidos

### Execução Real no Sandbox (Terminal e Interface Web)

**1. Preparação do sandbox e validação automática dos 7 cenários (`2,61 s`, modo `sandbox`)**

<div align="center">
  <img src="./docs/img/demo_terminal_sandbox.png" width="100%" alt="Execução de uv run agente sandbox com 7 de 7 cenários aprovados no terminal" />
</div>

<br/>

**2. Interface do Departamento (`/ui/departamento`) — ciclo completo de atendimento**

Pedido vago recebe solicitação de dados mínimos (Regra 6); após envio de data e valor não localizados na base, o atendimento é escalado e recebe o retorno do Financeiro com status `Concluída` (com badges `SANDBOX` e `LLM: DESLIGADA`).

<div align="center">
  <img src="./docs/img/demo_ui_departamento.png" width="100%" alt="Chat do Departamento concluindo fluxo de pedido, complemento, escalonamento e retorno do Financeiro" />
</div>

<br/>

**3. Painel do Financeiro (`/ui/financeiro`) — fila, rastro de execução, copiloto e eventos ao vivo**

Exibe o caso escalado com o rastro numerado de 6 etapas do grafo, resumo e rascunho gerados pelo copiloto, botão para pesquisar na base (somente conta mascarada, sem código de barras) e conexão WebSocket ativa (`ao vivo`).

<div align="center">
  <img src="./docs/img/demo_ui_financeiro.png" width="100%" alt="Painel do Financeiro com fila de escalados, rastro de 6 etapas e copiloto" />
</div>

<br/>

**4. Guia operacional embutido no painel (`Como operar`)**

<div align="center">
  <img src="./docs/img/demo_ui_como_operar.png" width="100%" alt="Aba Como operar no painel do Financeiro detalhando bloqueio por política, apelidos e sandbox" />
</div>

### Como Funciona o Aprendizado de Apelidos (Sem Retreino)

O aprendizado contínuo de apelidos internos está implementado e validado de ponta a ponta (cenário `05_aprendizado_alias.yaml` na execução acima) sem fine-tuning de modelo:

1. **Escalonamento inicial:** quando um departamento solicita um pagamento usando um apelido interno ausente do cadastro (ex.: *"Agência Azul"*), a busca determinística não localiza o registro e escala o caso para o Financeiro (`regra_5_sem_comprovante`).
2. **Resolução e validação humana:** no painel do Financeiro, o analista encontra o pagamento oficial na aba **Base de Comprovantes**, vincula o protocolo (ex.: `PAG-2025-900040` / *Azul Publicidade Digital*) e informa o apelido a registrar. Antes de enviar o comprovante ao solicitante, o backend reexecuta `dominio/politica.py` em código.
3. **Gravação protegida contra *memory poisoning*:** `MemoriaCasosDuckDB.registrar_alias` persiste o vínculo na tabela `aliases_aprendidos` exigindo `confirmado_por` preenchido. O chat do solicitante nunca grava diretamente na memória — apenas a resolução autenticada do analista financeiro.
4. **Resolução determinística futura:** em novos pedidos contendo o apelido, `MemoriaCasosDuckDB.buscar_alias` aplica casamento determinístico por fronteira de palavra (ordenado do termo mais longo para o mais curto, normalizado sem acento/caixa) e mapeia para o fornecedor oficial sem acionar a LLM.

---

## 4. Escopo e Identidade Visual

### Implementado vs. Fora de Escopo

| Camada | Implementado nesta Entrega | Decisões Fora de Escopo (Documentadas) |
| :--- | :--- | :--- |
| **Dados e Busca** | Leitores XML/TXT/Excel com recuperação de anomalias, quarentena por motivo e visão canônica `pagamentos` (2ª via mais recente). | **RAG / CAG** descartados em favor de SQL exato ([ADR 004](./docs/adr/004-busca-estruturada-vs-rag-cag.md)); **Data Mesh** evitado para manter monólito modular simples. |
| **Motor e IA** | Grafo próprio de 7 nós, 6 regras em `dominio/politica.py` (permissão antes de ambiguidade), fallback LLM com cache isolado, teto de chamadas e proteção contra *prompt injection*. | **LangGraph** evitado por complexidade desnecessária ([ADR 003](./docs/adr/003-grafo-proprio-vs-langgraph.md)); **Fine-tuning** substituído por memória de apelidos confirmados ([ADR 005](./docs/adr/005-cascata-llm-e-aprendizado-sem-retreino.md)); filtros de faixa/lote mantidos fora do núcleo congelado. |
| **Operação e UI** | Interface Web funcional (Hub, Departamento, Financeiro, WebSocket), copiloto *lazy*, sandbox configurável (`pequena`/`media`/`grande`) e `testar-individual` em `:memory:`. | **App nativo Kotlin/Android** substituído por interface Web responsiva ([ADR 006](./docs/adr/006-templates-e-interface-web.md)); **tema visual completo do Juca** preservado como especificação para adoção incremental. |

### Identidade Visual do Seu Juca (Conceito para Adoção Futura)

A identidade visual do **Seu Juca** foi especificada em guia próprio — paleta, tipografia (*DM Serif Display*, *Inter*, *IBM Plex Mono*), estados de documento, layout alvo e microinterações.

> **Alinhamento com o código atual:** a interface Web em produção local hoje utiliza o **layout básico funcional** mostrado na Seção 3. Durante a reta final, a aplicação do redesign visual completo introduziu instabilidade na interface e optei por *rollback* deliberado para preservar estabilidade operacional e a suíte verde de 725 testes (registrado em [`docs/uso_ia.md`](./docs/uso_ia.md)). As peças abaixo servem de especificação para aplicação futura via *design tokens* CSS.

**Paleta oficial ("o escritório do Juca")**

<div align="center">
  <img src="./docs/img/juca_paleta.png" width="100%" alt="Paleta oficial de cores do escritório do Juca" />
</div>

<br/>

**Conceito de Interface Alvo (Chat, Comprovante Arquivado e Painel de Documento)**

<div align="center">
  <img src="./docs/img/juca_ui_conceito.png" width="100%" alt="Conceito visual da interface do Agente Juca" />
</div>

<br/>

**Microinterações Especificadas (Busca no Arquivo e Entrega Carimbada)**

<table>
  <tr>
    <td width="50%" align="center">
      <img src="./docs/img/juca_animacao_busca.png" width="100%" alt="Animação 1 — Juca procurando comprovantes" />
    </td>
    <td width="50%" align="center">
      <img src="./docs/img/juca_animacao_entrega.png" width="100%" alt="Animação 2 — Juca entregando o comprovante" />
    </td>
  </tr>
</table>

- **Guia completo de Identidade Visual (PDF de 5 páginas):** [`docs/pdf/Identidade_Visual_Juca.pdf`](./docs/pdf/Identidade_Visual_Juca.pdf)

<details>
  <summary><strong>Ver folha-resumo completa da marca (tipografia, avatar, estados e diretrizes)</strong></summary>
  <br/>
  <div align="center">
    <img src="./docs/img/juca_identidade_visual.png" width="820" alt="Folha completa de Identidade Visual do Seu Juca" />
  </div>
</details>

---

## 5. Próximos Passos e Prontidão para Produção

O plano priorizado de evolução está consolidado em **[`docs/evolucao/roadmap_e_producao.md`](./docs/evolucao/roadmap_e_producao.md)** e divide-se em duas frentes:

- **Prontidão para Produção (Pré-requisitos Obrigatórios):** migração do DuckDB local para **PostgreSQL** (múltiplas réplicas escritoras pela porta `RepositorioComprovantes`), autenticação corporativa (**SSO / OAuth 2.0 / OIDC** com RBAC), TLS e gestão de segredos em **Vault / KMS**, testes de carga concorrente HTTP/WebSocket e telemetria com avaliação offline (*LLM-as-a-Judge* sobre amostra).
- **Evolução de Produto e IA:** roteamento por complexidade (*Model Routing*), versionamento conjunto de modelo + prompt + schema (*Model Registry*, *shadow mode* e *rollback*), consultas por faixa de valor / múltiplos comprovantes, persistência de aba (`sessionStorage`), aba Web para Teste Individual, exposição via *MCP Tools* e adoção incremental da identidade visual por *design tokens*.
