# Análise de Custos e Escala — Agente Juca

> **Escopo (*run* vs. *build*):** este documento trata exclusivamente do **custo operacional do agente** (inferência em produção e execução oficial). Os custos das assinaturas/ferramentas de desenvolvimento (*build*, ~R$ 120,00) e os prints reais de cota constam em [`docs/uso_ia.md`](./uso_ia.md#25-assinaturas-e-custos-no-desenvolvimento).

Estruturei o **Agente Juca** para resolver a ampla maioria dos pedidos de forma **100% determinística** (custo zero de inferência), reservando a LLM apenas para o fallback de extração de casos ambíguos ou inéditos. Os números abaixo refletem exclusivamente os consumos reais medidos nas execuções oficiais registradas em `resultados/*.json`.

---

## 1. Consumo Real Medido no Projeto

Todas as execuções oficiais com LLM utilizaram o modelo `gemini-3.5-flash-lite` (via endpoint OpenAI-compatível) e o prompt versionado `extracao_v1` (~`806–808` tokens de entrada e `~40` tokens de saída por chamada):

| Execução Oficial | Pedidos | % sem LLM | Chamadas LLM | Cache Hits | Falhas | Tokens Entrada | Tokens Saída | Tempo Total | Latência Média |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **Dev — Fase 6 (`--sem-llm`)** | 150 | 100,00% | 0 | 0 | 0 | 0 | 0 | 17,2 s | 115 ms |
| **Dev — Fase 7C (Rodada 1, cache frio)** | 150 | 95,33% | 7 | 0 | 0 | 5.642 | 281 | 38,6 s | 257 ms |
| **Dev — Fase 7C (Rodada 2, cache quente)** | 150 | 95,33% | 0 | 7 | 0 | 0 | 0 | 18,7 s | 125 ms |
| **Holdout — Fase 8A (oficial)** | 50 | 94,00% | 3 | 0 | 0 | 2.442 | 122 | 12,2 s | 245 ms |
| **Previsão — Fase 8B (`predicoes.csv`)** | 7.800 | 96,60% | 265 | 0 | 1* | 214.185 | 10.673 | 1.487,8 s | 191 ms |
| **Total do exercício (excluindo 1 teste sintético)** | **8.000** | **96,56%** | **275** | **7** | **1** | **222.269** | **11.076** | — | — |

*\*Na Fase 8B houve 1 falha pontual em 265 chamadas; o pedido degradou com segurança para o caminho determinístico sem interromper o lote. Além dos 275 pedidos reais acima, foi feita 1 chamada sintética de diagnóstico (`818` tokens de entrada e `54` de saída) para validar o endpoint após a correção da URL.*

### Médias Empíricas Observadas (Base para Projeção)
- **Taxa real de acionamento do fallback (`p_LLM`):** `3,40%` no lote completo de `7.800` pedidos (`265 / 7.800`) e `4,67%` no conjunto `dev` (`7 / 150`). Para projeções conservadoras de produção, considero a faixa de **`3,5%` a `5,0%`**.
- **Consumo médio por chamada:** **`808` tokens de entrada** e **`40` tokens de saída** (proporção 20:1, porque o prompt fixa schema JSON curto e o código limita `LLM_MAX_TOKENS=200`).

---

## 2. Fórmula de Custo Mensal em Produção

Para qualquer provedor OpenAI-compatível, o custo mensal de inferência é governado por:

$$\text{Custo}_{\text{mensal}} = N_{\text{pedidos}} \times p_{\text{LLM}} \times (1 - r_{\text{cache}}) \times \left(\frac{t_{\text{entrada}}}{10^6} \cdot P_{\text{entrada}} + \frac{t_{\text{saida}}}{10^6} \cdot P_{\text{saida}}\right)$$

Onde:
- $N_{\text{pedidos}}$: volume mensal de solicitações;
- $p_{\text{LLM}}$: fração de pedidos que aciona o fallback (medida em `0,034` no lote de `7.800`; conservadoramente `0,05`);
- $r_{\text{cache}}$: taxa de acerto em `cache_llm.duckdb` (mensagens repetidas/reabertas com mesmo texto e contexto);
- $t_{\text{entrada}} \approx 808$ e $t_{\text{saida}} \approx 40$ tokens por chamada;
- $P_{\text{entrada}}$ e $P_{\text{saida}}$: preço contratado por 1 milhão de tokens de entrada e saída no plano do provedor.

---

## 3. Cenários de Custo (Local vs. Nuvem)

Como o valor faturado depende da tabela vigente do plano contratado para o modelo, apresento o volume exato de tokens projetados (usando `p_LLM = 3,40%`, medido nos `7.800` pedidos reais) junto a **dois cenários de referência claramente ilustrativos**:
- **Opção A — Modelo local (Ollama, padrão do `.env.example`):** custo variável de API igual a **USD 0,00** (custo apenas de infraestrutura local já existente).
- **Opção B — API em nuvem (cenário ilustrativo de referência):** exemplo de tarifa para modelos da classe *flash-lite* em USD `0,10` / 1M tokens de entrada e USD `0,40` / 1M tokens de saída *(substituir pelos preços exatos do plano contratado na fórmula da Seção 2)*.

| Volume Mensal (`N_pedidos`) | Chamadas LLM (`p_LLM = 3,40%`) | Tokens Entrada | Tokens Saída | Custo Local (Ollama) | Custo API — Sem Cache *(ilustrativo)* | Custo API — Com 30% Cache *(ilustrativo)* |
|---:|---:|---:|---:|---:|---:|---:|
| **1.000 pedidos** | ~34 | ~27,5 mil | ~1,4 mil | USD 0,00 | ~USD 0,003 | ~USD 0,002 |
| **7.800 pedidos** *(lote oficial `predicoes.csv`)* | 265 | 214,2 mil | 10,7 mil | USD 0,00 | ~USD 0,026 | ~USD 0,018 |
| **10.000 pedidos** | ~340 | ~274,7 mil | ~13,6 mil | USD 0,00 | ~USD 0,033 | ~USD 0,023 |
| **50.000 pedidos** | ~1.700 | ~1,37 milhão | ~68,0 mil | USD 0,00 | ~USD 0,165 | ~USD 0,115 |

> **Comparação com arquitetura "LLM em 100% dos pedidos":** rodar a mesma extração em 100% de `50.000` pedidos exigiria ~`40,4` milhões de tokens de entrada e `2,0` milhões de saída (~**29 vezes mais chamadas e tokens**), além de elevar a latência média e a exposição a limites de taxa da API.

---

## 4. Alavancas que Reduzem o Custo ao Longo do Tempo

1. **Aprendizado operacional sem fine-tuning (`aliases_aprendidos`):** à medida que o Financeiro confirma apelidos internos das áreas (ex.: nome popular de um fornecedor recorrente), a busca determinística resolve esses pedidos no nó `extrair` antes do fallback, reduzindo `p_LLM` mês a mês.
2. **Cache persistente (`cache_llm.duckdb`):** comprovado na Fase 7C (`0` chamadas novas e `7/7` `cache_hits` na segunda execução), com chave que inclui o hash do texto do prompt (`extracao_v1:<hash>`) para evitar reaproveitamento de extrações obsoletas.
3. **Prompt Caching no provedor:** como o prefixo de sistema em `extracao_v1.md` é estático em todas as chamadas (~`700+` dos `808` tokens de entrada), provedores com cache de prefixo reduzem ainda mais o custo efetivo de entrada em lotes maiores.
4. **Travas de orçamento e proteção contra abuso:**
   - `LLM_MAX_TOKENS=200` impede respostas verbosas ou loops de geração;
   - `LLM_MAX_CHAMADAS` aplica teto rígido por execução (registrado em `bloqueios_orcamento`);
   - `LLM_TIMEOUT_S=20.0`, degradação automática após falha de rede/JSON (tratada em `validacao.py` para limitar a no máximo **2 requisições HTTP por pedido**, em vez de até 4) e encerramento determinístico de cortesias (`eh_cortesia` em `sessao.py`, **0 tokens** para *"obrigado"* / *"valeu"*).
5. **Apoio ao Financeiro sob demanda (*lazy*) e avaliação offline isolada:** a geração opcional de rascunhos no painel (`POST /financeiro/escalados/{id}/sugerir-rascunho`, `rascunho_financeiro_v1.md`) roda apenas sob clique explícito do analista com orçamento próprio (`OrcamentoRascunho`) e fallback para template determinístico; qualquer uso futuro de `LLM-as-a-Judge` atua estritamente **offline** sobre amostras de auditoria, nunca no fluxo de decisão nem no custo por pedido em produção.
6. **Testes e demonstração com custo zero por padrão:** o sandbox (`AMBIENTE=sandbox`, portes `pequena`/`media`/`grande`), o modo interativo (`uv run agente testar-individual`) e a suíte automatizada (`725` testes em `27` arquivos) executam **sem LLM por padrão** (`USD 0,00`), usando provedores falsos offline nos testes.

---

## 5. Evidência do Painel da API Gemini (Auditoria de Uso)

Para comprovar a integridade dos números reportados neste documento, as capturas abaixo registram o consumo real acumulado no painel oficial da API Gemini (projeto `JucaAgent` / chave `JucaKey`, **Nível gratuito**, janela de 28 dias, modelo `Gemini 3.5 Flash Lite`):

- **Total de solicitações na API:** `298` (`275` das rodadas oficiais dos 8.000 pedidos + chamadas pontuais de diagnóstico de endpoint e testes).
- **Total de tokens de entrada:** `233.373` (contra `222.269` contabilizados nas 3 rodadas oficiais; diferença composta pelas chamadas de diagnóstico/testes).
- **Total de tokens de saída:** `11.638` (contra `11.076` nas 3 rodadas oficiais).
- **Erros registrados na API:** `404 NotFound` (tentativas iniciais antes da correção do modelo/URL do endpoint) e `503 ServiceUnavailable` (a única falha transitória durante o lote de 7.800 predições, degradada com segurança para o fluxo determinístico).

<table>
  <tr>
    <td width="33%" align="center">
      <img src="./img/gemini_api_totais.png" width="100%" alt="Painel Gemini API — totais de tokens de entrada, saída e solicitações" />
    </td>
    <td width="33%" align="center">
      <img src="./img/gemini_api_erros_sucesso.png" width="100%" alt="Painel Gemini API — solicitações, taxa de sucesso e erros 404/503" />
    </td>
    <td width="33%" align="center">
      <img src="./img/gemini_api_por_modelo.png" width="100%" alt="Painel Gemini API — consumo por modelo Gemini 3.5 Flash Lite" />
    </td>
  </tr>
</table>
