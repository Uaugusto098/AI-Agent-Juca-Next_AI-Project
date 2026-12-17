# Relatório de Tratamento e Qualidade de Dados (`docs/qualidade_de_dados.md`)

## 1. Intuito e Objetivo do Tratamento

No **Agente Juca** (Agente de Comprovantes), estruturei a arquitetura sob o princípio **determinístico primeiro**: a LLM atua apenas no fallback de interpretação quando necessário, mas **nunca funciona como fonte de dados nem decide permissão**.

Como os ~150.000 comprovantes vêm de três sistemas legados distintos (`XML`, `TXT` e `Excel`) sem padronização rígida, alimentar o agente diretamente com os arquivos brutos causaria falhas silenciosas de busca, falsos negativos em duplicidades/vias e erros na checagem de centros de custo. Por isso, estruturei o tratamento em torno de quatro objetivos:

1. **Confiabilidade da busca:** padronizar chaves de negócio (`protocolo`, `documento`/`tipo_documento`, `favorecido_normalizado`, `data`, `valor` e `centro_custo`) no DuckDB independentemente do arquivo de origem.
2. **Compliance (zero envio indevido):** garantir integridade de `centro_custo` (incluindo inferência via `fornecedor_padrao`) e preservar a coluna `restrito` de `centros_de_custo` antes da execução das 6 regras em `dominio/politica.py`.
3. **Isolamento de dados corrompidos (quarentena):** impedir que registros irrecuperáveis derrubem a ingestão ou contaminem o banco principal, isolando-os em `comprovantes_quarentena` com motivo rastreável.
4. **Rastreabilidade completa:** preservar arquivo, aba e linha/elemento de origem de cada registro, mantendo a conta de destino completa no banco (mascarada para máx. 4 dígitos finais na resposta e nos logs `structlog`, com omissão total de `codigo_barras` em boletos).

---

## 2. Arquitetura do Pipeline de Ingestão

Inspirado em **Contratos de Dados** (com validação na entrada e quarentena rastreável), construí o pipeline em 4 etapas executadas em uma única transação idempotente (`uv run agente carregar`):

1. **Leitura tolerante a falhas (`tratamento/comprovantes/`, `tratamento/pedidos/`, `tratamento/cadastros.py`):** parsers específicos por formato detectam layout pelo conteúdo (nunca pelo nome do arquivo) e entregam registros brutos sem interromper o lote.
2. **Normalização determinística (`tratamento/normalizacao.py`):** converte datas para ISO (`date`), valores para `Decimal` (centavos `÷ 100` no posicional), protocolos para `PAG-AAAA-NNNNNN`, nomes para `favorecido_normalizado` (maiúsculas sem acento), formas canônicas (`PIX`, `TED`, `BOLETO`) e documentos para `11` dígitos (`CPF`) ou `14` dígitos (`CNPJ`) sem validar dígitos verificadores (CNPJs da base começam com `99` de propósito).
3. **Validação de contrato e quarentena (`tratamento/qualidade.py`):** aplica o contrato Pydantic `Comprovante`, infere `centro_custo` ausente via `fornecedores.centro_custo_padrao` (`cc_origem = 'fornecedor_padrao'`), normaliza variações de código de CC existentes no cadastro e envia registros irrecuperáveis para `comprovantes_quarentena`.
4. **Carga analítica (`tratamento/carga.py`):** persiste em lote (via `pyarrow`) no arquivo único `dados/processados/agente.duckdb` as tabelas `comprovantes`, `comprovantes_quarentena`, `carga_arquivos`, `centros_custo`, `fornecedores`, `solicitantes`, `pedidos`, `gabarito_treino` e a visão deduplicada `pagamentos`.

---

## 3. Inventário de Inconsistências Encontradas e Tratamento Aplicado

A inspeção programática dos 2.182 arquivos da base (`100 XML`, `50 TXT`, `26 Excel`, `2 CSV`, `1 JSON` e `2.000 .eml`) e a validação agregada na carga identificaram os padrões abaixo:

### 3.1. Comprovantes em TXT (50 arquivos)

| Defeito / Variação Identificada | Ocorrência Observada | Exemplo Real da Base | Tratamento Aplicado |
| :--- | :--- | :--- | :--- |
| **Codificação mista** | 42 arquivos `utf-8-sig` e 8 arquivos `cp1252` | Caracteres acentuados em favorecidos (`Produções`, `Assessoria`) | Leitura com fallback automático (`utf-8-sig` → `utf-8` → `cp1252` → `latin-1`). |
| **Múltiplos layouts na mesma pasta** | Delimitado por `;` (9 cols), `\|` (9 cols) e posicional (103 chars) | `PAG-2026-...;...` vs. `2026-07-02\|...` vs. `20261014000...` | Detecção dinâmica linha a linha pelo conteúdo (nunca pelo nome do arquivo). |
| **Linhas em branco e totalizadores** | 98 linhas vazias e 16 linhas de rodapé/controle (143 ignoradas no TXT) | `TOTAL\|1000\|8687295.26`, `TOTAL;1000;7610109.88`, `99999999TOTAL 000001000` | **Ignorado:** filtrado antes da validação para não gerar falso erro de quarentena. |
| **Separador `;` ausente entre colunas** | 93 linhas com 8 colunas em vez de 9 | `...;R$ 4.101,12Cobalto Materiais S.A.;...` | **Corrigido / Quarentena conservadora:** separação via regex apenas quando há uma única divisão válida; casos ambíguos vão para quarentena (`5` linhas em `colunas_incorretas`). |
| **Coluna extra em layout `\|`** | 68 linhas com 10 colunas em vez de 9 | `2026-07-02\|\|Cedro Produções EPP\|...` | **Corrigido (recuperado):** remoção do campo vazio extra e aceitação se passar no contrato Pydantic `Comprovante`. |
| **Linhas posicionais `!= 103` e cortes reais** | 64 cortes reais no fim da linha + 78 linhas de 103 chars com protocolo em branco | `20261015000000014021199300794000100RIBEIRO & BASOS REPRESENTA` *(grafia `BASOS` literal da linha na base)* | **Corrigido / Quarentena seletiva:** variações legítimas (hífen pós-data) são recuperadas e CNPJ ausente é cruzado por nome em `fornecedores`; quarentena retém apenas cortes reais (`64` em `linha_posicional_truncada`) e linhas sem protocolo (`78` reclassificadas para `sem_protocolo`). |
| **Protocolo sem hífen e valor em centavos** | Layout posicional (14.936 linhas) | `PAG2026139293` e `0000000816588` | **Corrigido:** conversão para `PAG-2026-139293` e divisão de centavos por `100` (`Decimal`). |

### 3.2. Comprovantes em XML (100 arquivos)

| Defeito / Variação Identificada | Ocorrência Observada | Exemplo Real da Base | Tratamento Aplicado |
| :--- | :--- | :--- | :--- |
| **Dois schemas coexistindo (`v1` e `v2`)** | 27.482 tags `<pagamento>` e 22.511 tags `<Registro>` | `<pagamento><protocolo>...` vs. `<Registro protocolo="..." vlr="...">` | Parser seguro (`lxml.iterparse`, `resolve_entities=False`, `no_network=True`) normalizando ambos os schemas para o mesmo contrato. |
| **XMLs parcialmente malformados** | 7 arquivos malformados (`3.131` registros afetados no parse padrão; `9` blocos realmente corrompidos) | Elemento com tag/sintaxe quebrada no meio do arquivo | **Corrigido (recuperação elemento a elemento):** ao encontrar `XMLSyntaxError`, descarta parciais e relê bloco a bloco sem duplicação, recuperando os registros válidos e isolando apenas os `9` trechos `xml_malformado`. |
| **Datas e valores heterogêneos** | Presente em ambos os schemas | `07-jan-2026`, `2026-01-07`, `13/01/26`; `5941.69`, `R$ 7.443,27` | **Corrigido:** parser multilíngue (pt-BR/ISO) → `YYYY-MM-DD` e normalização monetária para `Decimal`. |
| **Campos obrigatórios ausentes** | `<cnpj>` e `<CC>` ausentes | `<pagamento>` sem `<cnpj>`; `<Registro>` sem `<CC>` | **Corrigido / Quarentena seletiva:** `<CC>` ausente infere via `fornecedores.centro_custo_padrao` (`cc_origem = 'fornecedor_padrao'`), quarentenando apenas se nem o fornecedor resolver (`15` no total das 3 origens); `<cnpj>` ausente cruza por nome com `fornecedores`. |
| **Representação distinta de 2ª via** | `<segundaVia>` + atributos `via="2"` | `<segundaVia>` vs. `via="2" emitido="..."` | **Corrigido:** unificado em `via` (`1` ou `2`); a visão `pagamentos` prioriza `via = 2` e desempata por `emitido` mais recente (com fallback determinístico por `arquivo`/`linha_origem`). |

### 3.3. Comprovantes e Cadastros em Excel (26 arquivos)

| Defeito / Variação Identificada | Ocorrência Observada | Exemplo Real da Base | Tratamento Aplicado |
| :--- | :--- | :--- | :--- |
| **Cabeçalho deslocado (títulos no topo)** | Maioria das planilhas de conciliação | Linha 1 com título; cabeçalho real na linha 3 ou 5 | **Corrigido:** varredura das primeiras 15 linhas até localizar ≥ 3 colunas-chave (incluindo protocolo). |
| **Nomes e ordem de colunas variáveis** | 4 esquemas distintos entre abas | `ID / Dt. Pagamento / Valor (R$)` vs. `Conta destino / CNPJ/CPF / Emissão` | **Corrigido:** mapeamento de sinônimos normalizados. **Achado empírico:** a coluna `Emissão` contém a via (`1ª via`/`2ª via`), não timestamp — mapeada para `via`. |
| **Datas como número serial do Excel** | Planilhas como `conciliacao_02.xlsx` | `46035` e `2026-09-14 00:00:00` | **Corrigido:** conversão de serial Excel (`origin="1899-12-30"`) para `YYYY-MM-DD`. |
| **Abas auxiliares e rodapés** | Abas `aux` e linhas `TOTAL` (`296` ignoradas no Excel) | `conciliacao_07.xlsx` com aba `aux` | **Ignorado:** abas sem esquema de comprovante e totalizadores são descartados antes da validação. |
| **Formas de pagamento e variações de CC** | Todas as origens (`953` CCs sem hífen ou sem prefixo `CC-`) | `Transferência PIX`, `Bol.`; `CCMKT01`, `MKT-01`, `RH-02` | **Corrigido:** mapeamento canônico (`PIX`/`TED`/`BOLETO`) e reescrita conservadora de CCs sem hífen/prefixo **somente quando correspondem a um código oficial de `centros_de_custo`**, recuperando `953` registros que antes iam para quarentena (`3,7% → 3,05%`). |

### 3.4. Pedidos (`CSV`, `Slack JSON` e `.eml`) e Cadastros

| Fonte | Volume | Inconsistências / Particularidades | Tratamento Aplicado |
| :--- | :--- | :--- | :--- |
| **`pedidos.csv`** | `3.000` pedidos | Encoding misto, datas relativas/por extenso, valores aproximados e pedidos vagos | Fallback `utf-8-sig` → `cp1252`, `texto` bruto preservado para o nó `extrair` e identificação exclusiva pela coluna oficial `email` (ignorando `area` e texto). |
| **`slack_export.json`** | `3.000` pedidos | `user` (`id_slack`) vs. `user_name`, timestamps Unix, datas relativas (`ontem`) e erros de grafia em fornecedores | Identificação estrita por `user` (`por_id_slack`), ignorando `user_name`; `ts` convertido para `UTC-3` (Brasília) e `texto` mantido bruto. |
| **E-mails (`.eml`)** | `2.000` pedidos | Assinaturas no corpo com risco de *prompt injection*, partes HTML, citações `>` e domínio `.example` | `email.parser.BytesParser(policy=policy.default)` + `get_body(("plain", "html"))`, remoção de linhas iniciadas por `>` e identificação exclusiva por endereço único em `From.addresses`. |
| **`centros_de_custo.xlsx`** | `54` CCs, `1.805` fornecedores, `24` solicitantes | Coluna `restrito` textual (ex.: `"sim (RH e Finanças)"` em `CC-RH-02`) e e-mails `.example` | Leitura dinâmica de `restrito` (generalização defensiva sem hardcode de código), sem validação estrita de TLD e checagem automática de integridade de áreas (`0` faltantes). |

---

## 4. Resumo Quantitativo Final da Carga (`uv run agente carregar`)

Números validados em **duas execuções consecutivas idênticas** (idempotência confirmada por contagens e resumos iguais) em `dados/processados/agente.duckdb`:

### 4.1. Comprovantes por Origem

| Origem | Total Lido | Válidos (`comprovantes`) | Quarentena (`comprovantes_quarentena`) | Ignorados (rodapés/vazios/abas aux.) |
| :--- | ---: | ---: | ---: | ---: |
| **XML** (`100` arquivos) | `49.993` | `48.467` | `1.526` | `0` |
| **TXT** (`50` arquivos) | `50.142` | `48.503` | `1.496` | `143` |
| **Excel** (`25` arquivos) | `50.305` | `48.456` | `1.553` | `296` |
| **Total** | **`150.440`** | **`145.426`** | **`4.575` (`3,05%`)** | **`439`** |

*(Conferência da conta: `150.440` lidos `−` `439` ignorados `=` **`150.001` registros processados**, que correspondem exatamente a `145.426` válidos `+` `4.575` em quarentena — coerente com os `150.000` informados no README da base. A taxa de **`3,05%`** de quarentena é calculada sobre esses `150.001` registros processados: `4.575 / 150.001`.)*

### 4.2. Composição da Quarentena (`4.575` registros irrecuperáveis — `3,05%`)

| Motivo da Quarentena | Registros | Classificação |
| :--- | ---: | :--- |
| Data ausente / data inválida (datas impossíveis) | `1.196` / `571` | Defeito real na origem |
| Valor ausente / valor inválido (zeros e negativos) | `1.122` / `706` | Defeito real na origem |
| Sem protocolo / protocolo inválido | `886` / `1` | Defeito real na origem (inclui `78` posicionais sem protocolo) |
| TXT: linha posicional truncada / colunas incorretas | `64` / `5` | Corte real no fim da linha / ambiguidade irrecuperável |
| Centro de custo ausente (nem fornecedor resolveu) | `15` | Sem referência na base |
| XML malformado (trecho corrompido) | `9` | Sintaxe quebrada isolada bloco a bloco |

### 4.3. Consolidação, Cadastros e Pedidos

| Métrica | Quantidade | Observação |
| :--- | ---: | :--- |
| Protocolos únicos na visão `pagamentos` | **`143.620`** | `500` protocolos com `2ª via` (priorizada); `0` com mais de uma `2ª via` |
| CCs inferidos via `fornecedor_padrao` | **`1.498`** | Regra 2 aplicada na carga (`cc_origem = 'fornecedor_padrao'`) |
| CCs recuperados por normalização de formato | **`953`** | `507` sem hífen + `446` sem prefixo `CC-` validados contra `centros_custo` |
| Documentos em `comprovantes` | **`145.326` CNPJ / `100` sem doc / `0` CPF** | Suporte a CPF (`11` dígitos) preservado no contrato de domínio/normalização |
| Cadastros carregados | **`54` CCs / `1.805` forn. / `24` solic.** | `0` áreas de solicitantes ausentes em `centros_custo` |
| Pedidos carregados (`pedidos`) | **`8.000`** | `3.000` CSV, `3.000` Slack, `2.000` `.eml`; `0` `id_pedido` duplicados; **`100%` solicitantes identificados** |
| Vínculo com `gabarito_treino` | **`200 / 200`** | Todos os IDs do treino vinculados em `pedidos` |

### 4.4. Observações Técnicas Documentadas
- **Centros de custo sintéticos ausentes do cadastro (`1.435` registros / `1.421` protocolos):** existem `80` códigos bem formados com numeração `90–99` (ex.: `CC-PRD-98`) sem cadastro em `centros_de_custo`. Mantive-os carregados em `comprovantes`/`pagamentos` e garanti em `dominio/politica.py` que qualquer CC ausente do cadastro bloqueia o envio (`escalar`), mantendo `0` envios indevidos.
- **Cópias com pequenas divergências de nome (`35` protocolos):** data, valor e centro de custo coincidem entre vias; a visão `pagamentos` escolhe deterministicamente a `2ª via` mais recente.
- **Isolamento físico da base oficial:** `dados/processados/agente.duckdb` nunca é alterado pela demonstração ou por testes manuais. A operação de demo usa `sandbox.duckdb` (`AMBIENTE=sandbox`, padrão, com `7` cenários YAML e porte configurável `pequena`/`media`/`grande` via `pyarrow`), e o modo `uv run agente testar-individual` roda em DuckDB `:memory:` efêmero (com `cenarios/propostos/` no `.gitignore`).
