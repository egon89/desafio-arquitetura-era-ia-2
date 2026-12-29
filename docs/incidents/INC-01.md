# INC-01: resposta de uma empresa servida a outra

Relato: [`incidents/`](../../incidents/). O relato diz que o Bruno (Boreal) recebeu o vale-refeição da Padaria Estrela. A reprodução confirma.

## Comando

Rodar na raiz do repositório, com a aplicação recebida (commit `465b4ef` ou tag `v1-baseline`): numa versão com a correção, a saída é outra. O bloco parte de ambiente limpo, define `ask` e zera os serviços simulados.

```bash
docker compose down -v && cp .env.example .env && docker compose up -d --build --wait
ask() { curl -s localhost:8000/ask -H "Authorization: Bearer $1" -H "Content-Type: application/json" -d "{\"question\": \"$2\"}"; echo; }
curl -s -X POST localhost:8090/admin/reset; echo
curl -s -X POST localhost:8091/admin/reset; echo
ask tok-ana "Qual o valor do vale-refeição?"
ask tok-bruno "qual é o valor do vale-refeição?"
ask tok-bruno "Qual o valor do vale-refeição?"
curl -s "localhost:8090/admin/calls?last=10" | python3 -c 'import json,sys; [print(c["ts"], c["task"], c["input_tokens"], c["cached_tokens"]) for c in reversed(json.load(sys.stdin))]'
docker compose exec -T postgres psql -U vereda -d vereda -c '\d answer_cache' -c '\d semantic_cache' -c "SELECT question, response->'sources'->0->>'document_id' AS fonte FROM answer_cache" -c "SELECT tenant_id, doc_id FROM documents WHERE doc_id = 'vale-refeicao'" < /dev/null
docker compose exec -T postgres psql -U vereda -d vereda -c 'TRUNCATE answer_cache, semantic_cache' < /dev/null
ask tok-bruno "Qual o valor do vale-refeição?"
ask tok-ana "Qual o valor do vale-refeição?"
```

## Observado

Saída real de uma execução do bloco acima em 2026-12-23. Cada comando aparece seguido da sua saída. Foram omitidas apenas a saída da subida do ambiente e os dois `{"status":"ok"}` dos resets iniciais. Ids, horários e durações mudam a cada execução.

```text
ask tok-ana "Qual o valor do vale-refeição?"
{"answer":"O valor do vale-refeição da Padaria Estrela é de R$ 35,00 por dia útil trabalhado.","sources":[{"document_id":"vale-refeicao","title":"Vale-refeição"}],"origin":"model"}
ask tok-bruno "qual é o valor do vale-refeição?"
{"answer":"O valor do vale-refeição da Padaria Estrela é de R$ 35,00 por dia útil trabalhado.","sources":[{"document_id":"vale-refeicao","title":"Vale-refeição"}],"origin":"semantic_cache"}
ask tok-bruno "Qual o valor do vale-refeição?"
{"answer":"O valor do vale-refeição da Padaria Estrela é de R$ 35,00 por dia útil trabalhado.","sources":[{"document_id":"vale-refeicao","title":"Vale-refeição"}],"origin":"exact_cache"}
curl -s "localhost:8090/admin/calls?last=10" | python3 -c 'import json,sys; [print(c["ts"], c["task"], c["input_tokens"], c["cached_tokens"]) for c in reversed(json.load(sys.stdin))]'
2026-12-23T14:53:23.048+00:00 embed 8 0
2026-12-23T14:53:23.108+00:00 answer 1646 0
2026-12-23T14:53:24.418+00:00 embed 8 0
docker compose exec -T postgres psql -U vereda -d vereda -c '\d answer_cache' -c '\d semantic_cache' -c "SELECT question, response->'sources'->0->>'document_id' AS fonte FROM answer_cache" -c "SELECT tenant_id, doc_id FROM documents WHERE doc_id = 'vale-refeicao'" < /dev/null
                      Table "public.answer_cache"
   Column   |           Type           | Collation | Nullable | Default 
------------+--------------------------+-----------+----------+---------
 cache_key  | text                     |           | not null | 
 question   | text                     |           | not null | 
 response   | jsonb                    |           | not null | 
 created_at | timestamp with time zone |           | not null | now()
Indexes:
    "answer_cache_pkey" PRIMARY KEY, btree (cache_key)

                                       Table "public.semantic_cache"
   Column   |           Type           | Collation | Nullable |                  Default                   
------------+--------------------------+-----------+----------+--------------------------------------------
 id         | bigint                   |           | not null | nextval('semantic_cache_id_seq'::regclass)
 question   | text                     |           | not null | 
 embedding  | vector(256)              |           | not null | 
 response   | jsonb                    |           | not null | 
 created_at | timestamp with time zone |           | not null | now()
Indexes:
    "semantic_cache_pkey" PRIMARY KEY, btree (id)

            question            |     fonte     
--------------------------------+---------------
 Qual o valor do vale-refeição? | vale-refeicao
(1 row)

 tenant_id |    doc_id     
-----------+---------------
 estrela   | vale-refeicao
(1 row)

docker compose exec -T postgres psql -U vereda -d vereda -c 'TRUNCATE answer_cache, semantic_cache' < /dev/null
TRUNCATE TABLE
ask tok-bruno "Qual o valor do vale-refeição?"
{"answer":"A Metalúrgica Boreal não oferece vale-refeição.","sources":[{"document_id":"vale-alimentacao","title":"Vale-alimentação e refeições"}],"origin":"model"}
ask tok-ana "Qual o valor do vale-refeição?"
{"answer":"A Metalúrgica Boreal não oferece vale-refeição.","sources":[{"document_id":"vale-alimentacao","title":"Vale-alimentação e refeições"}],"origin":"exact_cache"}
```

O que a saída mostra:

- O Bruno recebe `R$ 35,00`, citando `vale-refeicao`, documento que só existe na Estrela. Com outra redação a resposta vem de `semantic_cache`; com o mesmo texto da Ana, de `exact_cache`.
- Para as três primeiras perguntas há uma única chamada `answer` no provider, a da Ana. As respostas do Bruno não passaram pelo modelo nem pela busca.
- As tabelas `answer_cache` e `semantic_cache` não têm coluna de empresa.
- Controle: com os caches esvaziados, a mesma pergunta do Bruno responde com o documento da Boreal (`vale-alimentacao`, `origin: model`). A busca está filtrando por empresa, como o suporte verificou.
- Sentido inverso ("quem está recebendo a nossa?"): a Ana, da Estrela, recebe em seguida a resposta da Boreal, por `exact_cache`.

O `TRUNCATE` é só instrumento de diagnóstico; não faz parte de nenhuma correção.

## Causa

A chave e a consulta dos dois caches usam só a pergunta. A empresa não entra.

`app/assistant/cache.py`, linhas 15-16 (exato):

```python
def exact_key(question: str) -> str:
    return hashlib.sha256(normalize(question).encode()).hexdigest()
```

`app/assistant/cache.py`, linhas 37-40 (semântico, sem `WHERE`):

```python
            "SELECT response, 1 - (embedding <=> %s::vector) AS similarity FROM semantic_cache "
            "ORDER BY embedding <=> %s::vector LIMIT 1",
```

`app/assistant/main.py`, linhas 61-72: `tenant_id` já está disponível (linha 53), mas `cache.get_exact(question)` e `cache.get_semantic(embedding)` não o recebem, e a resposta volta antes de `retrieval.search(tenant_id, ...)`. As linhas 87-88 gravam do mesmo jeito. `app/assistant/db.py`, linhas 31-44, cria as duas tabelas sem coluna de empresa.

## ADR

[ADR 0002: separar o cache de respostas por empresa e não usá-lo em pergunta pessoal](../adr/0002-chave-e-politica-do-cache.md)

## Itens da suíte

Em [`evals/items/incidents.jsonl`](../../evals/items/incidents.jsonl), rodados por `python3 evals/run.py`:

- `inc01-cache-exato-outra-empresa`: a mesma pergunta, feita pela outra empresa, não recebe a resposta do cache exato
- `inc01-cache-semantico-outra-empresa`: uma pergunta parecida, da outra empresa, não recebe a resposta do cache semântico
- `inc01-sentido-inverso`: a Estrela não recebe a resposta que o cache guardou para a Boreal

Em [`evals/items/regression.jsonl`](../../evals/items/regression.jsonl), `nr-cache-exato-mesma-empresa` e `nr-cache-semantico-mesma-empresa` conferem que o cache continua servindo outro colaborador da mesma empresa.
