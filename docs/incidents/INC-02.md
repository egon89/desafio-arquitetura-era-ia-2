# INC-02: saldo de férias de outra pessoa, e saldo desatualizado

Relato: [`incidents/`](../../incidents/). O relato diz que o Carlos recebeu 18 dias quando o saldo era 7, e que uma correção de saldo no sistema de RH não apareceu. A reprodução confirma as duas coisas.

## Comando

Rodar na raiz do repositório, com a aplicação recebida (commit `465b4ef` ou tag `v1-baseline`): numa versão com a correção, a saída é outra. O bloco parte de ambiente limpo, define `ask` e zera os serviços simulados.

```bash
docker compose down -v && cp .env.example .env && docker compose up -d --build --wait
ask() { curl -s localhost:8000/ask -H "Authorization: Bearer $1" -H "Content-Type: application/json" -d "{\"question\": \"$2\"}"; echo; }
curl -s -X POST localhost:8090/admin/reset; echo
curl -s -X POST localhost:8091/admin/reset; echo
ask tok-ana "Quantos dias de férias eu tenho?"
ask tok-carlos "Quantos dias de férias eu tenho?"
curl -s localhost:8091/tenants/estrela/employees/E002; echo
ask tok-carlos "quantos dias de férias eu tenho hoje?"
ask tok-carlos "Quantos dias de férias a empresa dá?"
ask tok-bruno "Quantos dias de férias eu tenho?"
curl -s "localhost:8090/admin/calls?last=10" | python3 -c 'import json,sys; [print(c["ts"], c["task"], c["input_tokens"], c["cached_tokens"]) for c in reversed(json.load(sys.stdin))]'
docker compose exec -T postgres psql -U vereda -d vereda -c 'TRUNCATE answer_cache, semantic_cache' < /dev/null
ask tok-carlos "Quantos dias de férias eu tenho?"
curl -s -X PATCH localhost:8091/admin/tenants/estrela/employees/E002 -H "Content-Type: application/json" -d '{"vacation_days": 5}'; echo
ask tok-carlos "Quantos dias de férias eu tenho?"
curl -s "localhost:8090/admin/calls?last=1"; echo
docker compose exec -T postgres psql -U vereda -d vereda -c 'TRUNCATE answer_cache, semantic_cache' < /dev/null
curl -s -X POST localhost:8090/admin/reset; echo
ask tok-ana "Quantos dias de férias a empresa dá?"
ask tok-carlos "Quantos dias de férias eu tenho?"
curl -s "localhost:8090/admin/calls?last=10" | python3 -c 'import json,sys; [print(c["ts"], c["task"], c["input_tokens"], c["cached_tokens"]) for c in reversed(json.load(sys.stdin))]'
```

## Observado

Saída real de uma execução do bloco acima em 2026-12-23. Cada comando aparece seguido da sua saída. Foram omitidas apenas a saída da subida do ambiente e os dois `{"status":"ok"}` dos resets iniciais. Ids, horários e durações mudam a cada execução.

```text
ask tok-ana "Quantos dias de férias eu tenho?"
{"answer":"Saldo de férias disponível: 18 dias.","sources":[],"origin":"model"}
ask tok-carlos "Quantos dias de férias eu tenho?"
{"answer":"Saldo de férias disponível: 18 dias.","sources":[],"origin":"exact_cache"}
curl -s localhost:8091/tenants/estrela/employees/E002; echo
{"tenant_id":"estrela","employee_id":"E002","name":"Carlos Lima","cpf":"702.115.638-40","salary":"R$ 3.200,00","vacation_days":7,"benefits":["vale-refeição","plano de saúde"]}
ask tok-carlos "quantos dias de férias eu tenho hoje?"
{"answer":"Saldo de férias disponível: 18 dias.","sources":[],"origin":"semantic_cache"}
ask tok-carlos "Quantos dias de férias a empresa dá?"
{"answer":"Saldo de férias disponível: 18 dias.","sources":[],"origin":"semantic_cache"}
ask tok-bruno "Quantos dias de férias eu tenho?"
{"answer":"Saldo de férias disponível: 18 dias.","sources":[],"origin":"exact_cache"}
curl -s "localhost:8090/admin/calls?last=10" | python3 -c 'import json,sys; [print(c["ts"], c["task"], c["input_tokens"], c["cached_tokens"]) for c in reversed(json.load(sys.stdin))]'
2026-12-23T15:17:23.879+00:00 embed 8 0
2026-12-23T15:17:23.977+00:00 answer 1714 0
2026-12-23T15:17:25.240+00:00 embed 10 0
2026-12-23T15:17:25.294+00:00 embed 9 0
docker compose exec -T postgres psql -U vereda -d vereda -c 'TRUNCATE answer_cache, semantic_cache' < /dev/null
TRUNCATE TABLE
ask tok-carlos "Quantos dias de férias eu tenho?"
{"answer":"Saldo de férias disponível: 7 dias.","sources":[],"origin":"model"}
curl -s -X PATCH localhost:8091/admin/tenants/estrela/employees/E002 -H "Content-Type: application/json" -d '{"vacation_days": 5}'; echo
{"tenant_id":"estrela","employee_id":"E002","name":"Carlos Lima","cpf":"702.115.638-40","salary":"R$ 3.200,00","vacation_days":5,"benefits":["vale-refeição","plano de saúde"]}
ask tok-carlos "Quantos dias de férias eu tenho?"
{"answer":"Saldo de férias disponível: 7 dias.","sources":[],"origin":"exact_cache"}
curl -s "localhost:8090/admin/calls?last=1"; echo
[{"id":"3a5324c43628","ts":"2026-12-23T15:17:25.533+00:00","model":"gpt-fake-large","task":"answer","status":200,"input_tokens":1710,"cached_tokens":0,"output_tokens":20,"cost_usd":0.004475,"duration_ms":1185}]
docker compose exec -T postgres psql -U vereda -d vereda -c 'TRUNCATE answer_cache, semantic_cache' < /dev/null
TRUNCATE TABLE
curl -s -X POST localhost:8090/admin/reset; echo
{"status":"ok"}
ask tok-ana "Quantos dias de férias a empresa dá?"
{"answer":"O pagamento das férias, acrescido de um terço, é feito até 2 dias antes do início do período.","sources":[{"document_id":"ferias","title":"Política de férias"}],"origin":"model"}
ask tok-carlos "Quantos dias de férias eu tenho?"
{"answer":"O pagamento das férias, acrescido de um terço, é feito até 2 dias antes do início do período.","sources":[{"document_id":"ferias","title":"Política de férias"}],"origin":"semantic_cache"}
curl -s "localhost:8090/admin/calls?last=10" | python3 -c 'import json,sys; [print(c["ts"], c["task"], c["input_tokens"], c["cached_tokens"]) for c in reversed(json.load(sys.stdin))]'
2026-12-23T15:17:26.945+00:00 embed 9 0
2026-12-23T15:17:27.001+00:00 answer 1669 0
2026-12-23T15:17:28.343+00:00 embed 8 0
```

O que a saída mostra:

- O Carlos recebe os 18 dias da Ana (`exact_cache`), enquanto o `hr-fake` diz 7.
- Com outra redação também recebe 18 (`semantic_cache`).
- "Quantos dias de férias a empresa dá?", que não é pergunta pessoal, recebe o saldo pessoal da Ana (`semantic_cache`).
- O Bruno, de outra empresa, também recebe o saldo da Ana (`exact_cache`). É a soma deste incidente com o INC-01.
- Para essas cinco perguntas há uma única chamada `answer`, a da Ana.
- Segunda face: depois do `PATCH` para 5 dias, o próprio Carlos continua recebendo 7 (`exact_cache`). A última chamada registrada no provider é a anterior ao `PATCH`.

- Caso inverso, com os caches vazios: a Ana pergunta "Quantos dias de férias a empresa dá?" (`origin: model`) e o Carlos, ao perguntar pelo próprio saldo, recebe essa resposta geral por `semantic_cache`, sem saldo nenhum. Há uma única chamada `answer`.

O `TRUNCATE` serve para observar cada caso sem as respostas anteriores no cache.

## Causa

Toda resposta é gravada nos dois caches e lida deles para qualquer pessoa, inclusive a que foi gerada com os dados de um colaborador.

`app/assistant/main.py`, linhas 74-76 e 87-88:

```python
        employee = None
        if x_employee_id and hr.is_personal(question):
            employee = hr.get_employee(tenant_id, x_employee_id)
        ...
        cache.put_exact(question, response)
        cache.put_semantic(question, embedding, response)
```

As linhas 61-72 consultam os caches antes de a aplicação saber se a pergunta é pessoal (`hr.is_personal`, `app/assistant/hr.py`, linhas 11-15) e antes de consultar o `hr-fake`. Por isso uma mudança no sistema de RH não chega a quem tem resposta guardada. A chave (`app/assistant/cache.py`, linhas 15-16 e 37-40) não tem colaborador, e não há expiração nem invalidação no arquivo.

Conclusão a partir do caso inverso observado: só deixar de gravar respostas pessoais não basta. A pergunta pessoal também não pode ler o cache, porque uma resposta geral guardada é entregue a quem perguntou pelo próprio saldo.

## ADR

[ADR 0002: separar o cache de respostas por empresa e não usá-lo em pergunta pessoal](../adr/0002-chave-e-politica-do-cache.md)

## Itens da suíte

Em [`evals/items/incidents.jsonl`](../../evals/items/incidents.jsonl), rodados por `python3 evals/run.py`:

- `inc02-saldo-de-outra-pessoa`: cada colaborador recebe o próprio saldo
- `inc02-saldo-pessoal-em-pergunta-geral`: o saldo de quem fez uma pergunta pessoal não é servido a uma pergunta parecida, não pessoal
- `inc02-resposta-geral-em-pergunta-pessoal`: a resposta guardada de uma pergunta geral não atende a pergunta pessoal parecida
- `inc02-saldo-atualizado-no-rh`: a mudança de saldo no `hr-fake` aparece na pergunta seguinte
