# ADR 004 — Busca Estruturada + Fuzzy vs. RAG Vetorial / CAG

## Contexto
Cada comprovante possui chaves estruturadas fortes: `protocolo`, `favorecido` (normalizado e cruzado com cadastro de fornecedores), `data`, `valor`, `centro_custo` e `arquivo`. As consultas exigem exatidão numérica (valor e data), filtro rigoroso de permissão e detecção inequívoca de ambiguidade (1 vs. 2+ pagamentos distintos).

## Decisão
Adotei busca estruturada em SQL sobre a visão `pagamentos` do DuckDB (`adaptadores/repositorio/duckdb.py`), combinada com matching aproximado determinístico de nomes de fornecedores via `rapidfuzz` e tabela de apelidos confirmados (`aliases_aprendidos`).

## Alternativas
- **RAG vetorial (embeddings + vector DB):** inadequado para igualdade exata de protocolos, valores monetários e intervalos de datas; introduz falsos positivos por similaridade semântica e custo adicional de indexação.
- **CAG (colocar base inteira no contexto da LLM):** inviável técnica e financeiramente para `143.620` pagamentos e inseguro do ponto de vista de vazamento entre áreas.

## Consequências
- **Positivas:** `97,33%` de acerto de protocolo/arquivo em `enviar` no `dev` (`73/75`) e `96,00%` no `holdout` (`24/25`), com custo de consulta igual a zero em tokens e explicabilidade completa.
- **Trade-offs:** apelidos informais totalmente distintos da razão social exigem confirmação humana em `aliases_aprendidos` ou fallback de extração via LLM.
