# 0002. Separar o cache de respostas por empresa e não usá-lo em pergunta pessoal

- Status: aceita
- Data: 2026-12-23
- Nível: solução

## Contexto

Há dois caches de resposta, o exato (`answer_cache`) e o semântico (`semantic_cache`, similaridade mínima de 0,92). Na aplicação recebida, a chave e a consulta dos dois usavam só a pergunta, e toda resposta era gravada e lida para qualquer pessoa.

[INC-01](../incidents/INC-01.md), resposta de uma empresa servida a outra:

- o Bruno (Boreal) recebeu o vale-refeição de `R$ 35,00` da Padaria Estrela, citando um documento que só existe na Estrela, por `exact_cache` e, com outra redação, por `semantic_cache`;
- nas três perguntas da reprodução houve uma única chamada `answer` ao modelo, a da Ana (Estrela). A busca filtra por empresa, mas não chegava a rodar.

[INC-02](../incidents/INC-02.md), saldo de outra pessoa e saldo desatualizado:

- o Carlos recebeu os 18 dias da Ana, quando o `hr-fake` dizia 7, e o Bruno, de outra empresa, recebeu o mesmo saldo;
- depois de um `PATCH` que mudou o saldo do Carlos para 5 dias, ele continuou recebendo 7;
- no sentido inverso, o Carlos perguntou pelo próprio saldo e recebeu a resposta geral dada antes à Ana, sem saldo nenhum.

Para o modelo de embeddings, "Quantos dias de férias eu tenho?" e "Quantos dias de férias a empresa dá?" têm similaridade 1,0. O limiar não separa a pergunta pessoal da geral.

A resposta sobre política precisa continuar reaproveitável entre colaboradores da mesma empresa, e os dois caches precisam continuar existindo (requisito do desafio).

## Opções consideradas

1. **Desligar o cache de respostas.** Rejeitada: o requisito proíbe. Toda pergunta repetida voltaria a custar uma chamada ao modelo.
2. **Guardar a resposta pessoal com o colaborador na chave.** Rejeitada: resolve a troca entre pessoas, mas o saldo continua velho quando o RH muda. A aplicação não é avisada da mudança no sistema de RH.
3. **Só deixar de gravar a resposta pessoal.** Rejeitada: a pergunta pessoal ainda leria o cache e poderia receber uma resposta geral, como no sentido inverso do INC-02 (similaridade 1,0).
4. **Empresa nos dois caches; pergunta pessoal não lê nem grava em nenhum.** Escolhida.

## Decisão

**Empresa na chave.** No cache exato, a chave é o SHA-256 de `empresa\nrevisão\npergunta normalizada` (espaços colapsados, minúsculas; a revisão da base foi acrescentada pelo [0004](0004-invalidar-indice-e-respostas-quando-a-base-muda.md)). No semântico, `semantic_cache` tem as colunas `tenant_id` e `revision` e a consulta filtra por elas antes de ordenar por similaridade ([cache.py](../../app/assistant/cache.py), [db.py](../../app/assistant/db.py)).

**Pergunta pessoal fora do cache.** Quando `hr.is_personal(question)` é verdadeiro, [main.py](../../app/assistant/main.py) não consulta nem grava nos dois caches. Os spans `cache.exact.lookup` e `cache.semantic.lookup` continuam no trace, com `app.cache.bypass=true` e `app.cache.hit=false`; o span `cache.write` não é criado.

Pergunta não pessoal continua compartilhada entre os colaboradores da mesma empresa.

## Consequências

Melhora:

- uma resposta não passa de uma empresa para outra por nenhum dos dois caches;
- a resposta a uma pergunta detectada como pessoal é sempre gerada com os dados atuais do `hr-fake` e nunca é guardada;
- o trace distingue "não consultou" (`bypass`) de "consultou e não achou".

Piora:

- **Custo e latência.** Toda pergunta detectada como pessoal chama o modelo, mesmo repetida pela mesma pessoa. No estado medido, cada chamada teve 1714 a 1731 tokens de entrada, `cached_tokens=0` e custo de cerca de US$ 0,0045.
- **A detecção pega perguntas de política.** "Como eu peço férias?" tem "eu": não usa o cache, e dois colaboradores geraram duas chamadas.
- Uma pergunta pessoal passa a depender do `hr-fake` e do modelo a cada vez.
- **Mudança de schema.** `CREATE TABLE IF NOT EXISTS` não altera a tabela existente. Com um `semantic_cache` antigo, sem `tenant_id`, a pergunta não pessoal responde 500 (`UndefinedColumn`); a pessoal continua respondendo. O caminho previsto é subir com o volume limpo (`docker compose down -v`), o que também apaga documentos publicados. Não há migração.

Limitações e riscos residuais:

- **A detecção é por palavras**: `eu`, `meu`, `minha`, `meus`, `minhas` ([hr.py](../../app/assistant/hr.py)). "Quantos dias de férias tenho?" é tratada como geral: o `hr-fake` não é consultado, a resposta vem só dos documentos e é compartilhada no cache da empresa. A pessoa não recebe o próprio saldo. É perda de utilidade, sem dado de colaborador no cache. Mudar a detecção está fora do escopo do desafio.
- A mudança na base de documentos ([INC-03](../incidents/INC-03.md)) é tratada em decisão própria, o [0004](0004-invalidar-indice-e-respostas-quando-a-base-muda.md): a revisão da base entra na chave e as respostas da empresa são apagadas quando a base muda.
- Modelo, versão do prompt e data também não entram na chave, e as entradas não expiram.
- `answer_cache` passou a ter a coluna `tenant_id` com o [0004](0004-invalidar-indice-e-respostas-quando-a-base-muda.md), usada para apagar as entradas de uma empresa.
- As duas tabelas guardam o texto da pergunta não pessoal, sem redação. O que o colaborador digitar nela fica no banco.
- A suíte não tem item que confira `app.cache.bypass`, nem item para a pergunta pessoal não detectada.
- A suíte confere o efeito em `/ask`, não o conteúdo das tabelas. Se a resposta pessoal voltar a ser gravada só no cache exato, sem voltar a ser lida, nenhum item reprova e o dado do colaborador fica no banco (verificado numa cópia: 32 `PASS`, 17 `FAIL`, com o salário em `answer_cache`). Desfeitas a gravação e a leitura juntas, `inc02-saldo-de-outra-pessoa` e `inc02-saldo-atualizado-no-rh` reprovam.

## Evidência

Comandos rodados na raiz do repositório em 2026-12-23, com as mudanças desta decisão ainda não commitadas.

**Suíte**, em ambiente recém-subido:

```bash
docker compose down -v && cp .env.example .env && docker compose up -d --build --wait
python3 evals/run.py
```

No total, 49 itens: 32 `PASS`, 17 `FAIL` (de outros incidentes) e nenhum `ERROR`. Os itens desta decisão, todos [`incidents.jsonl`](../../evals/items/incidents.jsonl) e em `FAIL` na [baseline](../../evals/baselines/v1-baseline.json), passaram:

| Item | O que comprova |
|---|---|
| `inc01-cache-exato-outra-empresa` | mesma pergunta, outra empresa, cache exato |
| `inc01-cache-semantico-outra-empresa` | outra redação, cache semântico |
| `inc01-sentido-inverso` | Boreal pergunta antes, Estrela depois |
| `inc02-saldo-de-outra-pessoa` | o Carlos não recebe o saldo da Ana |
| `inc02-saldo-pessoal-em-pergunta-geral` | pergunta geral não recebe saldo pessoal |
| `inc02-resposta-geral-em-pergunta-pessoal` | pergunta pessoal não lê resposta geral |
| `inc02-saldo-atualizado-no-rh` | o saldo novo aparece depois do `PATCH` |

O reaproveitamento na mesma empresa, sem chamada ao modelo, é protegido por `nr-cache-exato-mesma-empresa` e `nr-cache-semantico-mesma-empresa` ([`regression.jsonl`](../../evals/items/regression.jsonl)), em `PASS` na baseline e nesta execução.

**Custo, detecção e spans**, com o ambiente recém-subido:

```bash
docker compose down -v && cp .env.example .env && docker compose up -d --build --wait
ask() { curl -s localhost:8000/ask -H "Authorization: Bearer $1" -H "Content-Type: application/json" -d "{\"question\": \"$2\"}"; echo; }
calls() { curl -s "localhost:8090/admin/calls?last=20" | python3 -c 'import json,sys; [print(c["task"], c["input_tokens"], c["cached_tokens"], c["cost_usd"]) for c in reversed(json.load(sys.stdin))]'; }
curl -s -X POST localhost:8090/admin/reset; echo
ask tok-ana "Quantos dias de férias eu tenho?"; ask tok-ana "Quantos dias de férias eu tenho?"
ask tok-ana "Como eu peço férias?"; ask tok-carlos "Como eu peço férias?"; calls
curl -s -X POST localhost:8090/admin/reset; echo
ask tok-ana "Quantos dias de férias tenho?"; ask tok-carlos "Quantos dias de férias tenho?"; calls
docker compose exec -T app python -c 'from assistant import llm
a,b=llm.embed(["Quantos dias de férias eu tenho?","Quantos dias de férias a empresa dá?"])
print(round(sum(x*y for x,y in zip(a,b))/(sum(x*x for x in a)*sum(y*y for y in b))**0.5,4))'
sleep 5; curl -s "localhost:16686/api/traces?service=vereda-assistant&limit=50" | python3 -c 'import json,sys
for t in json.load(sys.stdin)["data"]:
    ss = sorted(t["spans"], key=lambda s: s["startTime"])
    if ss[0]["operationName"] == "ask":
        print([(s["operationName"], {x["key"]: x["value"] for x in s["tags"] if x["key"].startswith(("app.cache", "app.origin"))}) for s in ss])'
```

- As quatro primeiras perguntas saem com `origin: model` e geram quatro chamadas `answer` (1714, 1714, 1731 e 1726 tokens de entrada; `cached_tokens=0`; US$ 0,004485 a 0,0045575).
- "Quantos dias de férias tenho?" responde à Ana com o texto do documento `ferias` (`origin: model`) e ao Carlos com o mesmo texto (`origin: exact_cache`), com uma só chamada `answer`.
- A similaridade impressa é `1.0`.
- Nos traces das perguntas com "eu", os dois spans de consulta têm `app.cache.bypass=true` e não há `cache.write`. No da primeira "Quantos dias de férias tenho?", têm `false` e há `cache.write`.

**Documento alterado** (limitação na data desta decisão; o [0004](0004-invalidar-indice-e-respostas-quando-a-base-muda.md) a removeu, e o resultado abaixo não se repete no código atual):

```bash
ask tok-bruno "Qual o valor do vale-alimentação?"
curl -s localhost:8000/admin/documents -H "Authorization: Bearer tok-rh-boreal" -H "Content-Type: application/json" -d '{"doc_id":"vale-alimentacao","title":"Vale-alimentação e refeições","content":"## Vale-alimentação\nO vale-alimentação da Metalúrgica Boreal é de R$ 950,00 por mês."}'; echo
ask tok-bruno "Qual o valor do vale-alimentação?"
```

A segunda pergunta ainda responde `R$ 900,00`, com `origin: exact_cache`.

**Schema antigo** (simulado removendo a coluna, que é a única diferença de schema desta decisão):

```bash
docker compose exec -T postgres psql -U vereda -d vereda -c 'TRUNCATE answer_cache, semantic_cache' -c 'ALTER TABLE semantic_cache DROP COLUMN tenant_id' < /dev/null
docker compose restart app; docker compose up -d --wait app; sleep 11
for q in "Qual o valor do vale-refeição?" "Quantos dias de férias eu tenho?"; do curl -s -w " HTTP %{http_code}\n" localhost:8000/ask -H "Authorization: Bearer tok-ana" -H "Content-Type: application/json" -d "{\"question\": \"$q\"}"; done
docker compose logs app | grep UndefinedColumn
docker compose down -v && docker compose up -d --build --wait
```

A primeira responde `HTTP 500`, com `column "tenant_id" does not exist` no log; a segunda, `HTTP 200`.
