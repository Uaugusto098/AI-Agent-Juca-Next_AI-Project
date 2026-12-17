# ADR 002 — DuckDB como Banco Local em Arquivo Único

## Contexto
A base contém `150.440` registros distribuídos em 175 arquivos (XML, TXT e Excel), além de `8.000` pedidos, tabelas de quarentena, auditoria, sessões e memória de aliases. Era necessário um banco rápido para carga em lote, consultas SQL analíticas e execução reproduzível em qualquer máquina sem infraestrutura externa.

## Decisão
Adotei **DuckDB** (`agente.duckdb` para a base oficial, `sandbox.duckdb` para a demo isolada — configurável de ~50 a ~150.000 linhas via `--tamanho`/`--seed` —, `cache_llm.duckdb` separado para o cache de extrações e `:memory:` efêmero em `uv run agente testar-individual`), com inserção em lote via `pyarrow` em transação única (`tratamento/carga.py`) e conexão única reutilizada na API FastAPI.

## Alternativas
- **SQLite:** excelente para OLTP leve, mas mais lento para cargas analíticas em lote e agregações sobre 150 mil linhas.
- **PostgreSQL em Docker:** adiciona fricção operacional para avaliação local do repositório; ainda assim, a porta `RepositorioComprovantes` permite migrar para Postgres ou MotherDuck em produção sem alterar `dominio/` nem `agente/`.

## Consequências
- **Positivas:** zero servidores externos para reproduzir o projeto; carga idempotente e rápida; visão `pagamentos` (`143.620` protocolos) resolve consolidação de 2ª via diretamente em SQL.
- **Trade-offs:** DuckDB usa modelo de escrita por conexão única em processo local, exigindo reutilização de uma conexão na API (`api/app.py`) e separação física de `cache_llm.duckdb` para evitar conflitos de lock.
