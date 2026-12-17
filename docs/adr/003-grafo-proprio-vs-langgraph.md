# ADR 003 — Grafo de Estado Próprio vs. Frameworks de Agentes (LangGraph)

## Contexto
O fluxo de atendimento tem 7 etapas bem definidas (`identificar -> extrair -> verificar_info -> buscar -> permissao -> ambiguidade -> responder`), com necessidade de parada imediata em caso de bloqueio, retomada multi-turno e auditoria detalhada por nó.

## Decisão
Construí um executor de grafo próprio em ~170 linhas (`src/agente_comprovantes/agente/grafo.py`) sobre `EstadoPedido` (Pydantic), mantendo nós puros desacoplados e injeção explícita das 4 portas via `container.py`.

## Alternativas
- **LangGraph / LangChain:** adiciona dependência pesada, abstrações opacas e acoplamento a ecossistemas orientados a chamadas de LLM em cada transição, quando mais de `95%` dos pedidos aqui nem usam LLM.
- **Função monolítica procedural:** dificulta retomada multi-turno (`executar_a_partir_de`), emissão de eventos em tempo real para WebSocket e testes isolados por etapa.

## Consequências
- **Positivas:** controle absoluto da ordem de execução, latência baixa (`~115–257 ms`/pedido), tipagem estrita (`mypy --strict`) e rastro auditável nó a nó (`formatar_rastro`).
- **Trade-offs:** recursos avançados de frameworks (como checkpointing distribuído multi-nó) teriam de ser adicionados manualmente caso o sistema escale para workflows muito mais complexos.
