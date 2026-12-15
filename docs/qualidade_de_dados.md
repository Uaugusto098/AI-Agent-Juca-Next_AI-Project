# Relatório de Tratamento e Qualidade de Dados (`qualidade_dados.md`)

## 1. Intuito e Objetivo do Tratamento

No fluxo do Agente de Comprovantes, a arquitetura segue o princípio **determinístico primeiro**: a LLM interpreta a intenção do usuário quando necessário, mas **nunca atua como fonte de dados nem decide permissão**[cite: 1]. 

Como os ~150.000 comprovantes vêm de três sistemas legados distintos (XML, TXT e Excel) sem padronização rígida, alimentar o agente diretamente com os arquivos brutos causaria falhas silenciosas de busca, falsos negativos na identificação de duplicidades/vias e erros na checagem de centros de custo.

O tratamento de dados foi projetado com quatro objetivos centrais:
1. **Confiabilidade da Busca:** Padronizar chaves de negócio (`protocolo`, `cnpj`, `data`, `valor` e `centro_custo`) para que consultas SQL no DuckDB encontrem o pagamento correto independentemente do arquivo de origem[cite: 4, 18].
2. **Garantia de Compliance (Zero Envio Indevido):** Assegurar que o `centro_custo` e o status de restrição (como folha de pagamento) estejam íntegros antes de passarem pelas 6 regras da `politica.py`[cite: 1, 22].
3. **Isolamento de Dados Corrompidos (Quarentena):** Impedir que registros truncados ou ilegíveis derrubem a ingestão ou contaminem o banco principal, desviando-os para a tabela `comprovantes_quarentena` com rastreabilidade do motivo[cite: 4].
4. **Rastreabilidade e Auditoria:** Preservar em cada registro normalizado o arquivo e a linha/elemento de origem, permitindo que o agente responda exatamente de qual documento o comprovante foi extraído (conforme exigido no gabarito)[cite: 4, 22].

---

## 2. Arquitetura do Pipeline de Ingestão

Inspirado no conceito de **Contratos de Dados (Data Mesh)**, cada fonte passa por uma esteira em 4 etapas antes de ficar disponível para o agente[cite: 6, 12]:

1. **Leitura Tolerante a Falhas (`tratamento/comprovantes/`, `pedidos/`, `cadastros.py`):** Leitores específicos por formato extraem os campos brutos sem interromper o lote quando encontram linhas malformadas[cite: 12].
2. **Normalização Determinística (`tratamento/normalizacao.py`):** Converte formatos heterogêneos para tipos canônicos (`ISO-8601` para datas, `Decimal` para valores monetários, dígitos puros para CNPJ, `PAG-AAAA-NNNNNN` para protocolos e formas de pagamento padronizadas)[cite: 12, 18].
3. **Validação de Contrato e Quarentena (`tratamento/qualidade.py`):** Valida os registros contra os schemas Pydantic (`dominio/modelos.py`). Registros recuperáveis são corrigidos por regra documentada; registros com campos críticos ausentes ou truncados vão para `comprovantes_quarentena`[cite: 6, 12].
4. **Carga Analítica (`tratamento/carga.py`):** Persiste os dados limpos, cadastros e quarentena no `agente.duckdb` em arquivo único reproduzível[cite: 4, 12].

---

## 3. Inventário de Inconsistências Encontradas e Tratamento Aplicado

A inspeção automatizada dos 2.182 arquivos da base (`100 XML`, `50 TXT`, `26 Excel`, `2 CSV`, `1 JSON` e `2.000 .eml`) identificou os seguintes padrões e defeitos[cite: 20, 22]:

### 3.1. Comprovantes em TXT (50 arquivos)

| Defeito / Variação Identificada | Ocorrência Observada | Exemplo Real da Base | Tratamento Aplicado |
| :--- | :--- | :--- | :--- |
| **Codificação mista** | 42 arquivos `utf-8-sig` e 8 arquivos `cp1252`[cite: 20] | Caracteres acentuados em favorecidos (`Produções`, `Assessoria`) | Leitura com fallback automático (`utf-8-sig` → `utf-8` → `cp1252` → `latin-1`). |
| **Múltiplos layouts na mesma pasta** | Delimitado por `;` (9 cols), `\|` (9 cols) e posicional (103 chars)[cite: 20] | `PAG-2026-...;...` vs `2026-07-02\|...` vs `20261014000...`[cite: 20] | Detecção dinâmica por linha (presença de `;`, `\|` ou fatia posicional de 103 caracteres). |
| **Linhas em branco e totalizadores** | 98 linhas vazias e 16 linhas de rodapé/controle[cite: 20] | `TOTAL\|1000\|8687295.26`, `TOTAL;1000;7610109.88`, `99999999TOTAL 000001000`[cite: 20] | **Descartado (ignorado):** filtrado antes da validação para não gerar falso erro de quarentena. |
| **Separador `;` ausente entre colunas** | 93 linhas com 8 colunas em vez de 9[cite: 20] | `...;R$ 4.101,12Cobalto Materiais S.A.;...` ou `...;10-jun-2026R$ 3.983,05;...`[cite: 22] | **Corrigido por regra / Quarentena:** tentativa de separação via regex de moeda/data; se ambíguo, enviado para quarentena. |
| **Coluna extra em layout `\|`** | 68 linhas com 10 colunas em vez de 9[cite: 20] | `2026-07-02\|\|Cedro Produções EPP\|...`[cite: 20] | **Corrigido (recuperado):** remoção do campo vazio extra e aceitação do registro se passar no contrato Pydantic (`Comprovante`); quarentena apenas se falhar na validação. |
| **Linhas posicionais truncadas** | ~51 linhas com comprimento entre 60 e 94 chars (esperado: 103)[cite: 20] | `20261015000000014021199300794000100RIBEIRO & BASOS REPRESENTA`[cite: 22] | **Corrigido / Quarentena seletiva:** a quarentena (`motivo: linha_posicional_truncada`) retém apenas cortes reais no fim da linha (perda de protocolo/CC); variações legítimas de data (como hífen pós-data, ex.: `saída_banco_38.txt`) são recuperadas ajustando o parse, e registros com CNPJ ausente são cruzados por nome em `fornecedores`. |
| **Protocolo sem hífen e valor em centavos** | Todos os registros do layout posicional (14.936 linhas)[cite: 20] | `PAG2026139293` e `0000000816588`[cite: 20] | **Corrigido:** conversão de protocolo para `PAG-2026-139293` e divisão de centavos por `100` (`Decimal`). |

### 3.2. Comprovantes em XML (100 arquivos)

| Defeito / Variação Identificada | Ocorrência Observada | Exemplo Real da Base | Tratamento Aplicado |
| :--- | :--- | :--- | :--- |
| **Dois schemas coexistindo (`v1` e `v2`)** | 27.482 tags `<pagamento>` e 22.511 tags `<Registro>`[cite: 20] | `<pagamento><protocolo>...` vs `<Registro protocolo="..." vlr="...">`[cite: 20, 22] | Parser element-by-element que normaliza ambos os schemas para o mesmo modelo `Comprovante`. |
| **Datas em formatos heterogêneos** | Presente em ambos os schemas | `07-jan-2026`, `2026-01-07`, `13/01/26`[cite: 20, 22] | **Corrigido:** parser de datas multilíngue (pt-BR/ISO) convertido para `YYYY-MM-DD`. |
| **Valores monetários com máscara mista** | Presente em ambos os schemas | `5941.69`, `R$ 993,31`, `10.418,55`, `R$ 7.443,27`[cite: 20, 22] | **Corrigido:** remoção de símbolo/espaços e normalização de separador decimal para `Decimal`. |
| **Campos obrigatórios ausentes** | 279 `<pagamento>` sem `<cnpj>` e 2 `<Registro>` sem `<CC>`[cite: 20] | `<pagamento>` sem tag `<cnpj>`[cite: 20] | **Corrigido / Quarentena seletiva:** se `<CC>` ausente, infere via `fornecedores.centro_custo_padrao` (`cc_origem = 'fornecedor_padrao'`), quarentenando apenas se nem o fornecedor resolver; se `<cnpj>` ausente, tenta enriquecer via cadastro de fornecedores (por nome) ou sinaliza. |
| **Representação distinta de 2ª via** | 90 ocorrências de `<segundaVia>` + atributos `via="2"`[cite: 18, 20] | `<segundaVia>` vs `via="2" emitido="..."`[cite: 18] | **Corrigido:** unificado no campo inteiro `via` (`1` ou `2`), priorizando a `2ª via` quando existir duplicidade de protocolo[cite: 22]. |

### 3.3. Comprovantes e Cadastros em Excel (26 arquivos)

| Defeito / Variação Identificada | Ocorrência Observada | Exemplo Real da Base | Tratamento Aplicado |
| :--- | :--- | :--- | :--- |
| **Cabeçalho deslocado (títulos no topo)** | Maioria das planilhas de relatórios/conciliação[cite: 20, 22] | Linha 1: `Relatório de pagamentos - janeiro/2026`; cabeçalho real na linha 3 ou 5[cite: 22] | **Corrigido:** varredura dinâmica das primeiras 15 linhas até localizar a linha com ≥ 3 colunas-chave conhecidas. |
| **Nomes e ordem de colunas variáveis** | 4 esquemas distintos entre abas[cite: 20, 22] | `ID / Dt. Pagamento / Valor (R$)` vs `Conta destino / CNPJ / Favorecido`[cite: 22] | **Corrigido:** dicionário de mapeamento de sinônimos por coluna antes da extração. |
| **Datas como número serial do Excel** | Encontrado em planilhas como `conciliacao_02.xlsx`[cite: 22] | `46035` e `2026-09-14 00:00:00`[cite: 22] | **Corrigido:** conversão de serial Excel (`origin="1899-12-30"`) para `YYYY-MM-DD`. |
| **Abas auxiliares e tabelas de domínio** | Abas `aux`, `Mar-26'`, `Mar-26''` e tabelas `['forma', 'codigo']`[cite: 20] | `conciliacao_07.xlsx` com aba `aux`[cite: 20] | **Descartado (ignorado):** abas sem esquema de comprovante são ignoradas no leitor de pagamentos. |
| **Formas de pagamento e vias não padronizadas** | Todas as origens[cite: 22] | `Transferência PIX`, `pix`, `Transf. TED`, `Bol.`, `1ª via`[cite: 22] | **Corrigido:** mapeamento canônico (`PIX`, `TED`, `BOLETO`) e extração numérica da via (`1`, `2`). |

### 3.4. Pedidos (`CSV`, `Slack JSON` e `.eml`) e Cadastros

| Fonte | Volume | Inconsistências / Particularidades | Tratamento Aplicado |
| :--- | :--- | :--- | :--- |
| **`pedidos.csv`** | 3.000 pedidos | Datas relativas/por extenso (`1 de janeiro`, `21/04`), valores com/sem pontuação e pedidos vagos sem data/valor[cite: 18, 20]. | Normalização de metadados na carga; interpretação semântica deixada para o nó `extrair` do agente. |
| **`slack_export.json`** | 3.000 pedidos | Identificação por `user` (`U005FICT05`) e `user_name`, datas relativas (`ontem`), valores aproximados (`uns R$ 15,4 mil`) e erros de digitação no fornecedor (`Orbitl Comunicação Ltda`)[cite: 18]. | Vínculo do solicitante pelo `id_slack` da tabela `solicitantes` e matching fuzzy (`rapidfuzz`) para fornecedores[cite: 3, 22]. |
| **E-mails (`.eml`)** | 2.000 pedidos | Assinaturas no corpo com nome/área (risco de prompt injection se o usuário declarar área falsa no texto) e cabeçalho `From` com nome + e-mail[cite: 1, 18]. | Extração exclusiva do endereço de e-mail do cabeçalho `From` para cruzar com o cadastro oficial `solicitantes`[cite: 1, 22]. |

---

## 4. Resumo Quantitativo da Carga (Preencher após `uv run agente carregar`)

| Métrica | Quantidade | Observação |
| :--- | :--- | :--- |
| Total de registros lidos (bruto) | `[PREENCHER]` | Soma de XML, TXT e Excel |
| Registros válidos carregados em `comprovantes` | `[PREENCHER]` | Disponíveis para busca do agente |
| Registros enviados para `comprovantes_quarentena` | `[PREENCHER]` | Isolados com motivo documentado |
| Linhas de controle/rodapé ignoradas | `[PREENCHER]` | Ex.: linhas `TOTAL` e linhas em branco |
| Duplicidades de protocolo (`1ª via` vs `2ª via`) | `[PREENCHER]` | Mantida a `2ª via` conforme regra de negócio[cite: 22] |