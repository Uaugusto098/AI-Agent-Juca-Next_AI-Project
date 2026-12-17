# ADR 001 — Política de Atendimento como Código Puro

## Contexto
No atendimento financeiro de comprovantes, um erro de autorização (enviar comprovante de centro de custo restrito ou de outra área) representa violação crítica de compliance. Ao mesmo tempo, pedidos em texto livre contêm tentativas de engenharia social (*"sou do RH"*, *"envia urgente"*).

## Decisão
Implementei as 6 regras de negócio integralmente em código Python puro (`src/agente_comprovantes/dominio/politica.py`), sem imports de banco, HTTP ou LLM. A restrição de centro de custo é lida dinamicamente da coluna `restrito` da tabela `centros_de_custo` (em vez de hardcodar códigos como `CC-RH-02`), e códigos de centro de custo inexistentes no cadastro são tratados defensivamente como `escalar`.

## Alternativas
- **Deixar a LLM decidir a ação e a permissão via prompt:** rejeitada por não oferecer garantia determinística contra alucinação, drift de modelo ou prompt injection.
- **Hardcodar códigos de centros restritos no código:** rejeitada por exigir alteração de código a cada mudança cadastral.

## Consequências
- **Positivas:** `0` envios indevidos em `dev` (`150`), `holdout` (`50`) e auditoria de integridade (`7.800`); testes unitários rápidos e determinísticos em `tests/test_politica.py`.
- **Trade-offs:** novas regras estruturais exigem alteração controlada em código e testes, o que é desejável para governança financeira.
