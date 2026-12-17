<div align="center">
  <img src="./docs/img/juca_banner_hero.png" width="100%" alt="Agente Juca — Seu Juca, o Organizador de Comprovantes" />
  <p>
    <a href="#1-premissa-do-agente">Premissa e Métricas</a> &nbsp;&middot;&nbsp;
    <a href="#mapa-dos-entregáveis">Entregáveis</a> &nbsp;&middot;&nbsp;
    <a href="#2-como-utilizar-o-projeto">Como Utilizar</a> &nbsp;&middot;&nbsp;
    <a href="#3-o-que-foi-implementado-fora-de-escopo-e-identidade-visual">Escopo e Identidade Visual</a> &nbsp;&middot;&nbsp;
    <a href="#4-implementações-futuras-e-prontidão-para-produção">Próximos Passos</a>
  </p>
</div>

---

## 1. Premissa do Agente

O **Agente Juca** automatiza a triagem, busca e entrega de comprovantes de pagamento entre departamentos solicitantes e o time Financeiro sob uma tese arquitetural inegociável:

> **Determinístico primeiro; a LLM nunca decide permissão nem inventa dados.**

Em operações financeiras, delegar regras de acesso ou busca de valores diretamente a um modelo de linguagem introduz risco de alucinação, vazamento de dados sensíveis e custo imprevisível. Por isso, o Juca opera em **cascata determinística (*policy-as-code* e *fail-closed*)**: o código Python resolve a identificação do solicitante, a extração estruturada, a consulta SQL no DuckDB e as 6 regras oficiais da política de atendimento. A LLM atua apenas como último recurso (extração em pedidos ambíguos e apoio *lazy* de rascunho sob clique do Financeiro), sem acesso ao banco de dados, sem executar SQL e sem conseguir contornar travas de permissão.

### Principais Métricas Oficiais

| Indicador | Resultado Oficial | Garantia / Observação |
| :--- | :--- | :--- |
| **Acurácia em dev (150 pedidos)** | **98,00%** (147/150) | Baseline 100% sem LLM já atingiu 94,67%; precisão `1,00` em `enviar`. |
| **Acurácia em holdout cego (50 pedidos)** | **98,00%** (49/50) | `0,0 p.p.` de gap (zero overfitting); único erro foi `enviar -> pedir_informacao` (lado seguro). |
| **Envios indevidos / Vazamentos** | **0** | Anti-enumeração estrita, conta mascarada (máx. 4 dígitos) e boleto 100% omitido. |
| **Predições oficiais (7.800 pedidos)** | **96,60% sem LLM** | `265` chamadas reais de fallback LLM nos 7.800 pedidos (`275` no total dos 8.000); `0` violações. |
| **Ingestão e Qualidade de Dados** | **143.620 protocolos** | 175 arquivos (XML, TXT, Excel); 150.001 registros processados (excl. 439 estruturais) e quarentena rastreada (3,05%). |
| **Testes e Qualidade de Código** | **725 testes** | 27 arquivos de teste (`pytest`, `ruff check`, `ruff format --check` e `mypy src/`). |

> **Contrato das predições ([`resultados/predicoes.csv`](./resultados/predicoes.csv)):** `7.800` pedidos sem gabarito + `200` avaliados no split `150/50` = `8.000` pedidos da base. O CSV replica exatamente o cabeçalho de 5 colunas de `respostas_treino.csv`, mantendo `protocolo` e `arquivo` vazios sempre que a ação for `pedir_informacao` ou `escalar`.

### Mapa dos Entregáveis

| Entregável | O que contém |
| :--- | :--- |
| [`docs/arquitetura.md`](./docs/arquitetura.md) | Arquitetura hexagonal em camadas, grafo de 7 nós (Mermaid), ordem das 6 regras e segurança. |
| [`docs/adr/`](./docs/adr/) | 6 ADRs formais cobrindo política como código (`001`), DuckDB (`002`), grafo próprio (`003`), SQL vs. RAG/CAG (`004`), cascata LLM (`005`) e Web/templates (`006`). |
| [`docs/qualidade_de_dados.md`](./docs/qualidade_de_dados.md) | Diagnóstico dos 175 arquivos, anomalias encontradas, recuperações e quarentena rastreada. |
| [`docs/custo_em_producao.md`](./docs/custo_em_producao.md) | Consumo real medido em tokens, fórmula de projeção mensal (Ollama local vs. nuvem) e travas de orçamento. |
| [`docs/uso_ia.md`](./docs/uso_ia.md) | Relatório de uso de IA no desenvolvimento, governança, prompts reais e custos de assinatura ([versão PDF](./docs/pdf/Utilizacao_IA_Agente_Juca.pdf)). |
| [`docs/integracao.md`](./docs/integracao.md) | Guia técnico de integração via API REST + WebSocket e biblioteca Python embarcada. |
| [`docs/evolucao/roadmap_e_producao.md`](./docs/evolucao/roadmap_e_producao.md) | Roadmap priorizado de evolução de produto/IA e requisitos para subir em produção. |
| [`resultados/predicoes.csv`](./resultados/predicoes.csv) | Entregável oficial de 7.800 predições acompanhado das métricas agregadas em `resultados/metricas_*.json`. |
| [`cenarios/`](./cenarios/) e [`tests/`](./tests/) | 7 cenários YAML executáveis no sandbox e suíte de 725 testes automatizados. |

---

## 2. Como Utilizar o Projeto

### Pré-requisitos

- **Python 3.12+**
- **[uv](https://docs.astral.sh/uv/)** (gerenciador de ambiente virtual e dependências)
- *(Opcional)* **Ollama local** ou **chave de API OpenAI-compatível / Gemini** para rodar o fallback LLM (`--com-llm`)

### Onde Colocar a Base de Dados e Configurar o `.env`

1. **Base bruta do case:** coloque os arquivos originais na pasta `dados/entrada/base_candidato/` respeitando a estrutura abaixo (os bancos processados `agente.duckdb`, `sandbox.duckdb` e `cache_llm.duckdb` são gerados automaticamente em `dados/processados/`):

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

2. **Configuração (`.env`):** copie [`.env.example`](./.env.example) para `.env` na raiz do repositório. O padrão já aponta para o ambiente seguro (`sandbox`) e Ollama local (custo zero):

```env
# "sandbox" (padrão seguro para testes/UI) ou "producao" (usa agente.duckdb)
AMBIENTE=sandbox
CAMINHO_BASE=dados/entrada/base_candidato
CAMINHO_DUCKDB=dados/processados/sandbox.duckdb

# Opcional — para usar Gemini/OpenAI-compatível no lugar do Ollama local (padrão: qwen2.5:7b)
LLM_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai/chat/completions
LLM_MODELO=gemini-3.5-flash-lite
LLM_API_KEY=sua_chave_aqui
LLM_MAX_CHAMADAS=25
LLM_MAX_TOKENS=200
```

### Instalação do Zero

```bash
git clone https://github.com/Uaugusto098/Next_AI-Project.git
cd Next_AI-Project
uv sync
```

> **Atenção — Nem todas as funcionalidades estão na Interface Web:**
> - **Via Terminal (CLI):** ingestão oficial da base, avaliação (`dev`/`holdout`), geração de `predicoes.csv`, suíte de 725 testes, geração do sandbox (`pequena`, `media`, `grande`) e o **Teste Individual em memória (`testar-individual`)**.
> - **Via Interface Web (UI):** atendimento interativo do **Departamento** e painel operacional do **Financeiro** (fila de escalados, consulta segura de pagamentos, copiloto sob clique, apelidos e feed em tempo real) — rodando sobre `sandbox.duckdb` ou `agente.duckdb`.

---

### A. Executando via Terminal (CLI)

**1. Carga oficial dos 175 arquivos (gera `dados/processados/agente.duckdb`)**
```bash
uv run agente carregar
```
Ingere XML, TXT, Excel, cadastros e pedidos, aplica o contrato Pydantic com quarentena rastreada e cria a visão `pagamentos` (1 linha canônica por protocolo). Imprime apenas contagens agregadas no terminal, sem expor dados brutos.

**2. Validação rápida em amostra de 10 pedidos (smoke test)**
```bash
uv run agente amostra
```
Executa os 10 primeiros pedidos de `dev` no grafo determinístico, grava trilha na tabela `auditoria` e exibe o rastro sanitizado por nó. Falha automaticamente se detectar qualquer vazamento de conta ou boleto.

**3. Avaliação no conjunto de desenvolvimento (150 pedidos)**
```bash
uv run agente avaliar --sem-llm
uv run agente avaliar --com-llm
```
Mede acurácia, precisão/recall por ação, envios indevidos e violações de integridade no conjunto `dev`, gravando `resultados/metricas_treino.json`. No modo `--com-llm`, usa `cache_llm.duckdb` separado e respeita `LLM_MAX_CHAMADAS` do `.env`. *(O holdout cego possui trava de execução única em `uv run agente avaliar-holdout`.)*

**4. Geração das predições oficiais (7.800 pedidos)**
```bash
uv run agente prever --com-llm --max-chamadas 600
```
Processa todos os pedidos sem gabarito, gera `resultados/predicoes.csv` + `resultados/metricas_previsao.json` e valida cabeçalho, duplicidade e integridade de saída. Use `--sem-llm` se quiser rodar a versão 100% determinística sem chamadas externas.

**5. Preparação e validação do Sandbox sintético (sem tocar na base oficial)**
```bash
uv run agente sandbox --tamanho media --seed 42
```
Recria `dados/processados/sandbox.duckdb` com dados sintéticos reprodutíveis (`pequena` ~50, `media` ~5.000 ou `grande` ~150.000 comprovantes), executa os 7 cenários de [`cenarios/`](./cenarios/) (incluindo *prompt injection*, folha restrita e aprendizado de apelido) e limpa o estado dinâmico para a demo começar zerada.

**6. Teste Individual interativo em memória (`:memory:`) — exclusivo via terminal**
```bash
uv run agente testar-individual --solicitante Marketing --sem-llm
```
Abre um chat REPL no terminal sobre um DuckDB `:memory:` efêmero (relógio fixo `20/03/2025`), sem abrir nem alterar `agente.duckdb` ou `sandbox.duckdb`. Aceita `--com-llm`, `--salvar-artefatos` (grava pacote sanitizado em `saida/teste_individual/`) e o comando `/exportar` para propor cenários em quarentena (`cenarios/propostos/`).

**7. Suíte de testes e checagens estáticas**
```bash
uv run pytest
uv run ruff check .
uv run ruff format --check .
uv run mypy src/
```
Executa os 725 testes automatizados (100% offline, sem custo de API), validação de lint/formatação e checagem estrita de tipos em `src/`.

---

### B. Executando a Interface Web (Departamento & Financeiro)

Se for a primeira vez no ambiente padrão (`AMBIENTE=sandbox`), garanta que o banco sintético existe e suba o servidor:

```bash
uv run agente sandbox
uv run agente servir --host 0.0.0.0 --port 8000
```
*(Adicione `--com-llm` no `servir` caso queira habilitar o fallback LLM e o botão de rascunho assistido no Financeiro.)*

Acesse no navegador:
- **Hub inicial:** `http://localhost:8000/`
- **Interface do Departamento (solicitante):** `http://localhost:8000/ui/departamento`
- **Painel do Financeiro (analista):** `http://localhost:8000/ui/financeiro`
- **Documentação interativa da API (Swagger):** `http://localhost:8000/docs`
- **Healthcheck:** `http://localhost:8000/saude`

**Dicas práticas de operação:**
- **Base oficial vs. Sandbox:** para testar a interface Web sobre os 143.620 pagamentos reais já carregados, altere `AMBIENTE=producao` no `.env` antes de executar `uv run agente servir`.
- **Acesso em rede local e processo escritor único:** `--host 0.0.0.0` permite abrir o Departamento e o Financeiro em dispositivos distintos na mesma rede (em redes marcadas como *Pública* no Windows, libere a porta `8000` no firewall). Como o DuckDB utiliza **um único processo escritor**, encerre o servidor antes de rodar `uv run agente sandbox` ou `uv run agente carregar`.

---

### C. Como Integrar na Sua Aplicação

O Juca expõe dois caminhos prontos de integração sem duplicar regras de negócio:
1. **API REST + WebSocket (`FastAPI`):** endpoints completos para iniciar pedidos (`POST /pedidos`), responder ambiguidades, operar a fila do Financeiro (`/financeiro/escalados/...`) e receber eventos ao vivo em `WS /ws/eventos`.
2. **Biblioteca Python embarcada:** composição via `montar_grafo_duckdb` (`src/agente_comprovantes/container.py`) e 4 interfaces `Protocol` em `src/agente_comprovantes/dominio/portas.py` (`RepositorioComprovantes`, `ProvedorLLM`, `MemoriaCasos` e `CanalNotificacao`) para trocar DuckDB por PostgreSQL ou plugar canais corporativos.

**Referência técnica completa (payloads, rotas e exemplo Python):** [`docs/integracao.md`](./docs/integracao.md).

---

## 3. O que Foi Implementado, Fora de Escopo e Identidade Visual

### O que Foi Implementado

| Frente | Entrega Real no Repositório |
| :--- | :--- |
| **Ingestão & Qualidade** | Leitores XML, TXT posicional e Excel com recuperação de anomalias, contrato Pydantic, quarentena por motivo e visão canônica `pagamentos` (1 linha por protocolo, priorizando 2ª via mais recente). |
| **Domínio & 6 Regras** | Política determinística em `dominio/politica.py` com permissão avaliada antes da ambiguidade (anti-enumeração), mascaramento de conta na origem e omissão total de código de barras. |
| **Grafo & Fallback LLM** | Grafo próprio de 7 nós (regex + `rapidfuzz` + SQL), fallback LLM opcional via endpoint OpenAI-compatível, `cache_llm.duckdb` isolado, teto rígido de chamadas e proteção contra *prompt injection*. |
| **Operação Financeiro & HITL** | Fila de escalados, consulta segura de pagamentos, copiloto *lazy* (rascunho e sugestão de apelido sob clique) e aprendizado contínuo (`aliases_aprendidos`) gravado somente após confirmação humana. |
| **Interface Web & Sandboxes** | Frontend Web funcional em `web/` (Hub, Departamento, Financeiro e WebSocket em tempo real), sandbox configurável (`pequena`/`media`/`grande`) e `testar-individual` em `:memory:`. |
| **Qualidade & Governança** | 725 testes automatizados, `ruff`, `mypy`, 6 ADRs, relatórios de arquitetura, qualidade de dados, custos em produção e uso transparente de IA. |

### O que Ficou Fora de Escopo (Decisões Técnicas Explícitas)

- **RAG / Busca Vetorial e CAG:** descartados em favor de busca estruturada em SQL sobre a visão `pagamentos` — dados financeiros tabulares exigem precisão exata, não similaridade vetorial ([ADR 004](./docs/adr/004-busca-estruturada-vs-rag-cag.md)).
- **LangGraph e Data Mesh:** evitados por *overengineering*; um grafo Python explícito de 7 nós e monólito modular entregam rastreabilidade total e manutenção trivial ([ADR 003](./docs/adr/003-grafo-proprio-vs-langgraph.md)).
- **Fine-tuning de LLM:** descartado por custo alto, risco de regressão e dificuldade de auditoria; o aprendizado ocorre via memória de apelidos confirmados pelo Financeiro ([ADR 005](./docs/adr/005-cascata-llm-e-aprendizado-sem-retreino.md)).
- **Aplicativo nativo Kotlin/Android:** substituído pela interface Web responsiva servida pelo próprio FastAPI ([ADR 006](./docs/adr/006-templates-e-interface-web.md)).
- **Consultas de lote/faixa de valor (ex.: *"a partir de R$ 1.000"*):** mantidas fora do motor nesta entrega para preservar o núcleo congelado com 98,00% validado; documentadas no roadmap.

### Identidade Visual do Seu Juca (Guia de Design para Adoção Futura)

A identidade visual do **Seu Juca** foi projetada de ponta a ponta — personagem, paleta, tipografia (*DM Serif Display*, *Inter* e *IBM Plex Mono*), estados de documento, layout alvo e especificações de microinteração.

> **Status na entrega atual:** a interface Web entregue em `web/` utiliza o **layout básico funcional** (sem o tema visual completo). Na reta final, a tentativa de aplicar o redesign completo introduziu instabilidade na interface e optei por fazer *rollback* deliberado para preservar 100% da estabilidade operacional e a suíte verde de 725 testes (detalhado em [`docs/uso_ia.md`](./docs/uso_ia.md)). Todo o sistema visual abaixo está pronto para adoção incremental via *design tokens* CSS sem alterar o contrato da API.

**Paleta oficial ("o escritório do Juca")**

<div align="center">
  <img src="./docs/img/juca_paleta.png" width="100%" alt="Paleta oficial de cores do escritório do Juca" />
</div>

<br/>

**Conceito de Interface Alvo (Chat, Cartão de Comprovante e Painel de Documento)**

<div align="center">
  <img src="./docs/img/juca_ui_conceito.png" width="100%" alt="Conceito visual da interface do Agente Juca" />
</div>

<br/>

**Microinterações Planejadas (Busca no Arquivo e Entrega Carimbada)**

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

## 4. Implementações Futuras e Prontidão para Produção

O núcleo atual está validado para demonstração e avaliação completa do case. Para operação corporativa contínua, o plano priorizado está consolidado em **[`docs/evolucao/roadmap_e_producao.md`](./docs/evolucao/roadmap_e_producao.md)** e se divide em duas trilhas:

- **Evolução de Produto & IA:** roteamento por complexidade (*Model Routing*), versionamento conjunto de modelo + prompt + schema (*Model Registry*, *shadow mode* e *rollback*), faixa de valor / múltiplos comprovantes, persistência de aba (`sessionStorage`), aba Web para Teste Individual, exposição via *MCP Tools* e aplicação da identidade visual do Juca por *design tokens*.
- **Prontidão para Produção (Escala & Segurança):** migração do DuckDB local para **PostgreSQL** (múltiplas réplicas escritoras via `RepositorioComprovantes`), autenticação corporativa (**SSO / OAuth 2.0 / OIDC** com RBAC), gestão de segredos em **Vault / KMS**, testes de carga concorrente HTTP/WebSocket e telemetria contínua com avaliação *offline* (*LLM-as-a-Judge* sobre amostra).
