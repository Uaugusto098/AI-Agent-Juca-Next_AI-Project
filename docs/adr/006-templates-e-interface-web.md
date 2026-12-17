# ADR 006 — Templates Determinísticos e Interface Web Responsiva no FastAPI

## Contexto
As respostas do agente precisam respeitar limite rígido de até 5 linhas, mascaramento de conta bancária (máximo 4 dígitos finais) e omissão total de códigos de barras em boletos. Além disso, para demonstrar o fluxo operacional completo em dois dispositivos (Departamento no tablet e Financeiro no notebook), era necessário escolher o formato de frontend.

## Decisão
1. **Templates determinísticos (`resposta/templates.py`):** toda resposta final enviada ao solicitante é gerada por templates em código validados por `mascaramento.py` e `houve_vazamento()`, eliminando risco de a LLM vazar dados bancários ou descumprir o formato.
2. **Interface Web responsiva (`web/`) servida pelo FastAPI:** substituí a proposta inicial de dois apps móveis nativos por páginas HTML/CSS/JS leves servidas diretamente pela própria API (`StaticFiles` em `/static`; páginas `/`, `/ui/departamento` e `/ui/financeiro` via `FileResponse`, com WebSocket dinâmico sobre `window.location.host`).

## Alternativas
- **Redação livre via LLM:** rejeitada pelo risco de quebra do teto de 5 linhas, vazamento acidental de conta/boleto e custo adicional por resposta.
- **Dois apps móveis nativos (compilação dedicada):** rejeitada pelo alto custo de empacotamento, configuração de rede/build e duplicação de manutenção frente ao prazo do projeto, sem ganho funcional sobre o navegador do tablet.

## Consequências
- **Positivas:** `0` violações de integridade de saída em `8.000` execuções; demonstração imediata em qualquer tablet e notebook na mesma rede/hotspot sem instalar binários; regra de negócio 100% concentrada no backend.
- **Trade-offs:** respostas mais personalizadas ficam restritas ao apoio assistivo *lazy* sob clique no painel do Financeiro (`POST /financeiro/escalados/{id}/sugerir-rascunho`, com `mensagem_solicitante` sempre sanitizada e ≤ 5 linhas); evoluções visuais mais elaboradas (redesign) e extensões conversacionais seguem em [`docs/evolucao/`](../evolucao/).
