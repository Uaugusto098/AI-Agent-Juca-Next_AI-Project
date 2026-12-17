# ADR 005 — Cascata Determinístico -> LLM com Cache e Aprendizado sem Retreino

## Contexto
Rodar uma LLM em 100% dos `8.000` pedidos gera custo, latência e superfície de erro desnecessários, já que a grande maioria das solicitações segue padrões extraíveis por código. Por outro lado, frases altamente ambíguas, fora de escopo ou com múltiplos pedidos precisam de interpretação semântica para distinguir `escalar` de `pedir_informacao`.

## Decisão
Implementei uma arquitetura em cascata:
1. Extração determinística primeiro (`regex` + catálogo de fornecedores + `aliases_aprendidos`).
2. Acionamento da LLM (`ProvedorAPI` OpenAI-compatível + `extracao_v1.md`) **somente como fallback**, protegido por cache em `cache_llm.duckdb` (chaveado por texto, data, modelo e hash do prompt), teto de chamadas (`LLM_MAX_CHAMADAS`), teto de tokens (`LLM_MAX_TOKENS`), limite de no máximo 2 requisições HTTP por pedido em falha (`validacao.py`) e degradação graciosa em caso de erro de rede/JSON.
3. Evolução contínua sem fine-tuning: novos apelidos e casos resolvidos são gravados em `aliases_aprendidos` e `memoria_casos` **apenas mediante confirmação humana do Financeiro** (`confirmado_por`).
4. Avaliação rigorosa com split estratificado `150/50` (`avaliacao/split.json`), mantendo o holdout cego até a medição oficial da Fase 8.

## Alternativas
- **LLM em 100% dos pedidos:** maior custo (~20x a 30x mais chamadas), latência ~10x maior e maior exposição a indisponibilidade de API.
- **Fine-tuning supervisionado:** caro para manter, difícil de auditar em compliance e incapaz de refletir instantaneamente um novo apelido cadastrado pelo Financeiro.

## Consequências
- **Positivas:** `95,33%` (`dev`), `94,00%` (`holdout`) e `96,60%` (`predicoes.csv`) resolvidos sem LLM; ganho de acurácia de `94,67%` para `98,00%` no `dev` e `98,00%` no `holdout` (`0,00 p.p.` de overfitting); cache comprovado com `0` chamadas na segunda passagem.
- **Trade-offs:** exige monitoramento de falhas do provedor (tratado com contadores explícitos `falhas` e `bloqueios_orcamento` nas métricas) e manutenção disciplinada do prompt versionado.
