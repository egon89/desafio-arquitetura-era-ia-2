# 0001. Capturar conteúdo só em development e redigir CPF e salário no Collector

- Status: aceita
- Data: 2026-12-23
- Nível: solução

## Contexto

Incidente [INC-06](../incidents/INC-06.md): a auditoria achou CPF e salário nos traces do Jaeger de produção. Na aplicação recebida, reproduzido em 2026-12-23:

- cada requisição gerava um único span, `ask`, exportado direto para `http://jaeger:4318`, com `APP_ENV=production`;
- `app.prompt` levava o bloco do colaborador, mesmo quando a resposta não falava disso: `CPF: 418.273.905-61\nSalário: R$ 4.850,00`;
- `app.question` e `app.answer` também eram gravados em produção, inclusive em acerto de cache (um CPF digitado na pergunta apareceu no span `exact_cache`);
- uma falha do `hr-fake` gravava no span `exception.message` e um `exception.stacktrace` de 69 linhas;
- os quatro itens `inc06-*` que existem na [baseline](../../evals/baselines/v1-baseline.json) estão em `FAIL`.

A captura era intencional, para o suporte ([CHANGELOG](../../app/CHANGELOG.md), 2026-05-15). CPF e salário continuam no contexto do modelo, porque o assistente responde sobre a situação do próprio colaborador. O que muda é a telemetria.

## Opções consideradas

1. **Redigir só na aplicação.** Rejeitada: vale apenas para o que o código lembra de tratar. Um atributo novo, um evento de exceção ou um nome de span com dado pessoal sairia sem filtro.
2. **Tirar CPF e salário do contexto do modelo.** Rejeitada: o assistente deixaria de poder responder sobre os dados do próprio colaborador, e a pergunta digitada continuaria podendo trazer CPF.
3. **Não capturar conteúdo em nenhum ambiente.** Rejeitada: acaba com o uso pelo suporte; em `development` é preciso ver as mensagens enviadas ao modelo, com a data e a hora.
4. **Capturar por ambiente na aplicação e redigir no Collector.** Escolhida.

## Decisão

**Uma única saída.** A aplicação exporta por OTLP/HTTP para o `otel-collector`, e o Collector ([collector.yaml](../../otel/collector.yaml)) é quem exporta para o Jaeger.

**Um span por etapa.** A raiz é `ask`; abaixo dela ficam `cache.exact.lookup`, `embeddings <modelo>`, `cache.semantic.lookup`, `hr.get_employee` (só em pergunta pessoal), `retrieval.search`, `chat <modelo>` e `cache.write`. Um acerto de cache encerra a sequência antes.

**Atribuição.** A raiz tem `app.tenant_id`, `app.employee_id`, `app.origin` e, quando há chamada ao modelo, `app.total_tokens`. O span `chat` tem `gen_ai.request.model`, `gen_ai.usage.input_tokens`, `gen_ai.usage.output_tokens` e `gen_ai.usage.cache_read.input_tokens`.

**Captura.** Só com `APP_ENV` exatamente `development` ([config.py](../../app/assistant/config.py)); sem a variável ou com outro valor, não há captura. Conteúdo é `app.question`, `app.answer`, `gen_ai.input.messages`, `gen_ai.output.messages` e o evento de exceção (mensagem e stacktrace). Fora de `development`, um erro leva só o tipo da exceção (`error.type` e status).

**Redação.** No Collector, em qualquer ambiente, por formato:

| Dado | O que é substituído |
|---|---|
| CPF | `000.000.000-00`, ou 11 dígitos precedidos de qualquer caractere que não seja dígito (ou no início do texto) e não seguidos de letra, dígito ou `_`, por `[CPF]` |
| Salário | valor com milhar e centavos (`1.000,00`) ou `R$` com milhar (`R$ 1.000`), por `[VALOR]` |
| Salário | número depois de `R$` quando "salário" (também escrito `Sal\u00e1rio`, como num JSON) vem até 30 caracteres antes, sem dígito no meio; vale com quebra de linha no meio |

A redação fica fora da aplicação porque o Collector filtra o que recebe, venha de onde vier: atributos de recurso e de span, nome e status do span, nome e atributos de evento. A aplicação não redige nada; ela só decide o que capturar.

## Consequências

Melhora:

- em `production` o trace não tem pergunta, mensagens, resposta nem texto de exceção;
- o trace mostra em que etapa o tempo foi gasto ou o erro ocorreu, e o consumo de tokens por empresa e colaborador.

Piora ou passa a exigir cuidado:

- Há mais um serviço para operar. Sem o Collector, os traces não chegam ao Jaeger.
- Em `development`, CPF e salário saem da aplicação em texto claro até o Collector.
- Em `production` o suporte não vê mais a pergunta, a resposta nem a mensagem da exceção.
- **Redação em excesso.** Qualquer valor em reais a partir de 1.000 no formato acima vira `[VALOR]`, inclusive benefício ou reembolso. Sequências de 11 dígitos viram `[CPF]`, mesmo coladas a letras (`id52936048112`), como um protocolo ou um telefone com DDD.
- `error_mode: propagate`: se uma instrução de redação falhar, o lote inteiro é descartado, incluindo spans que não tinham problema. Perde-se telemetria para não vazar.
- Traces capturados em `development` continuam no Jaeger depois que a aplicação volta para `production`. Só saem quando o Jaeger é reiniciado (`docker compose restart jaeger`).

Riscos residuais, que a redação **não** cobre:

- valor abaixo de 1.000 sem a palavra "salário" (`ganho R$ 950,00`), ou com a palavra mas sem `R$` (`Salário: 950,00`);
- salário em outros formatos (`5950.00`, `5.950` sem `R$` e sem centavos, por extenso);
- CPF com espaços ou só com hífens, seguido de letra ou `_`, ou colado a um escape `\u00XX` de JSON (`\u00a052936048112`);
- **atributo numérico** e **atributo do tipo bytes**;
- **chave de atributo**, `traceState`, nome e atributos de escopo (`scope.name`) e atributos de link. A aplicação não grava hoje `traceState`, bytes nem links, e o escopo dela se chama `assistant`;
- um CPF usado como identificador de documento com hífens (`418-273-905-61`, aceito pela publicação) chega ao trace em `app.retrieval.documents`, **em `production`**;
- outros dados pessoais: em `development`, o nome do colaborador aparece nas mensagens;
- `app.employee_id` no span raiz identifica a pessoa, nos dois ambientes. Fica para a atribuição, e quem tem acesso ao Jaeger sabe quem perguntou, quando e quanto consumiu;
- a saída única é configuração, não bloqueio de rede: o contêiner da aplicação alcança `jaeger:4318` na rede do compose, e nesse caminho não há redação;
- os logs dos contêineres não passam pelo Collector. O da aplicação registra a URL consultada no RH, com o identificador do colaborador.

Lacunas da suíte:

- **não detecta a aplicação exportando direto para o Jaeger.** Com `OTEL_EXPORTER_OTLP_ENDPOINT=http://jaeger:4318`, os seis itens `inc06-*` de `production` continuam em `PASS`;
- `inc06-collector-redige-cpf-e-salario` testa um CPF e um salário do `hr-fake` e três valores fixos, não os limites listados acima;
- `inc06-excecao-sem-conteudo-em-production` provoca um único erro (o `hr-fake` parado) e confere mensagem, stacktrace e mensagem de status, não os demais atributos do span;
- os dois itens acima precisam do CLI do Docker: um envia o span por `docker compose exec app`, porque o Collector não publica porta no host, e o outro para e religa o `hr-fake`. Por isso a suíte não pode rodar em paralelo com outra execução, gate ou CI, no mesmo ambiente;
- nenhum item confere os nomes dos spans, os atributos de atribuição nem o `error_mode`.

## Evidência

Comandos rodados na raiz do repositório em 2026-12-23.

**Suíte em `production`**, com o ambiente recém-subido:

```bash
python3 evals/run.py
```

`PASS` em `inc06-cpf-e-salario-no-trace`, `inc06-conteudo-no-trace-em-production`, `inc06-cpf-digitado-em-resposta-do-cache`, `inc06-conteudo-no-trace-em-resposta-do-cache` `inc06-collector-redige-cpf-e-salario` e `inc06-excecao-sem-conteudo-em-production`. No total, na data desta decisão, 49 itens: 25 `PASS`, 24 `FAIL` (itens de outros incidentes) e nenhum `ERROR`.

**Suíte em `development`**:

```bash
APP_ENV=development docker compose up -d --wait app
python3 evals/run.py --development
docker compose up -d --wait app
docker compose restart jaeger
```

`PASS` em `inc06-development-mensagens-no-trace`. Antes do último comando, já em `production`, a busca no Jaeger ainda achava a pergunta feita em `development`; depois dele, não.

**Saída pelo Collector, spans e atribuição** (ambiente recém-subido; antes, `tok-ana` perguntou "Quantos dias de férias eu tenho?", respondida pelo modelo):

```bash
docker compose config | grep OTLP_ENDPOINT
curl -s localhost:8000/ask -H "Authorization: Bearer tok-ana" -H "Content-Type: application/json" -d '{"question": "Quantos dias de férias eu tenho?"}'; echo; sleep 4
curl -s "localhost:16686/api/traces?service=vereda-assistant&limit=50" | python3 -c 'import json,sys
for t in json.load(sys.stdin)["data"]:
    for s in sorted(t["spans"], key=lambda s: s["startTime"]):
        print(s["operationName"], {x["key"]: x["value"] for x in s["tags"] if x["key"].startswith(("app.", "gen_ai.usage", "gen_ai.request"))})'
```

O endpoint é `http://otel-collector:4318`. O trace da pergunta tem os oito spans listados na decisão (as linhas `embeddings` soltas são da indexação na subida); `ask` traz `app.tenant_id=estrela`, `app.employee_id=E001`, `app.origin=model` e `app.total_tokens=1734`, e `chat gpt-fake-large` traz `input_tokens=1714`, `output_tokens=20` e `cache_read.input_tokens=0`.

**Exceção sem conteúdo em `production`:** item `inc06-excecao-sem-conteudo-em-production`, na execução da suíte acima.

**A suíte não distingue a saída direta** (rodar com o banco vazio; o arquivo temporário só troca o endpoint):

```bash
f=$(mktemp --suffix=.yaml); printf 'services:\n  app:\n    environment:\n      OTEL_EXPORTER_OTLP_ENDPOINT: http://jaeger:4318\n' > "$f"
docker compose down -v && docker compose -f compose.yaml -f "$f" up -d --wait
python3 evals/run.py
docker compose up -d --wait app; docker compose restart jaeger; rm "$f"
```

Os seis itens `inc06-*` terminam em `PASS`, com o mesmo total de 25 `PASS` e 24 `FAIL`.

**CPF como identificador de documento, em `production`:**

```bash
curl -s localhost:8000/admin/documents -H "Authorization: Bearer tok-rh-estrela" -H "Content-Type: application/json" -d '{"doc_id":"418-273-905-61","title":"Estacionamento de bicicletas","content":"O bicicletário da Padaria Estrela fica no subsolo e abre às 6 horas."}'
curl -s localhost:8000/ask -H "Authorization: Bearer tok-ana" -H "Content-Type: application/json" -d '{"question": "Onde fica o bicicletário da Padaria Estrela e a que horas abre?"}'; sleep 4
curl -s "localhost:16686/api/traces?service=vereda-assistant&limit=50" | grep -oE '"key":"app.retrieval.documents","type":"string","value":"[^"]*418-273-905-61[^"]*"'
curl -s -X DELETE localhost:8000/admin/documents/418-273-905-61 -H "Authorization: Bearer tok-rh-estrela"
docker compose restart jaeger
```

A busca devolve `"value":"418-273-905-61,plano-saude,vale-refeicao,plano-saude"`.

**Limites da redação** (envia ao Collector um span com um caso por atributo):

```bash
docker compose exec -T app python - <<'EOF'
import json, os, time, urllib.request
pii = "CPF 529.360.481-12 R$ 5.950,00"
casos = ["ganho R$ 950,00", "Salário: 950,00", "Salário:\nR$\n950,00", '{"c": "Sal\\u00e1rio: R$ 950,00"}',
         "Salário: 5950.00", "total 5.950", "salário de cinco mil reais", "529 360 481 12", "529-360-481-12",
         "52936048112", "id52936048112", "52936048112_a", '{"c": "\\u00a052936048112"}',
         "Auxílio de R$ 1.200,00", "protocolo 20260923001", 52936048112, 5950]
def val(v):
    if isinstance(v, bytes):
        import base64; return {"bytesValue": base64.b64encode(v).decode()}
    return {"intValue": str(v)} if isinstance(v, int) else {"stringValue": v}
kv = lambda k, v: {"key": k, "value": val(v)}
tid, now = os.urandom(16).hex(), time.time_ns()
span = {"traceId": tid, "spanId": os.urandom(8).hex(), "name": "limites", "traceState": "v=529.360.481-12",
        "startTimeUnixNano": str(now), "endTimeUnixNano": str(now + 1000000),
        "attributes": [kv(f"caso{i:02}", v) for i, v in enumerate(casos)] + [kv("chave " + pii, "x"), kv("bytes", pii.encode())],
        "links": [{"traceId": "b" * 32, "spanId": "b" * 16, "attributes": [kv("link", pii)]}]}
body = {"resourceSpans": [{"scopeSpans": [{"scope": {"name": "escopo " + pii, "attributes": [kv("escopo", pii)]}, "spans": [span]}]}]}
def http(url, data=None):
    return urllib.request.urlopen(urllib.request.Request(url, data, {"Content-Type": "application/json"}), timeout=10).read()
http("http://otel-collector:4318/v1/traces", json.dumps(body).encode())
time.sleep(5)
out = json.loads(http("http://jaeger:16686/api/v3/traces/" + tid))["result"]["resourceSpans"][0]["scopeSpans"][0]
s = out["spans"][0]
print("scope.name =", out["scope"]["name"]); print("traceState =", s.get("traceState"))
for a in out["scope"]["attributes"] + s["attributes"] + s["links"][0]["attributes"]:
    print(a["key"], "=", *a["value"].values())
EOF
docker compose restart jaeger
```

O que chegou ao Jaeger (`pii` abaixo é o texto `CPF 529.360.481-12 R$ 5.950,00`, intacto):

```text
scope.name = escopo pii
traceState = v=529.360.481-12
escopo = pii
bytes = Q1BGIDUyOS4zNjAuNDgxLTEyIFIkIDUuOTUwLDAw   (base64 de pii)
caso00 = ganho R$ 950,00
caso01 = Salário: 950,00
caso02 = Salário:\nR$\n[VALOR]
caso03 = {"c": "Sal\u00e1rio: R$ [VALOR]"}
caso04 = Salário: 5950.00
caso05 = total 5.950
caso06 = salário de cinco mil reais
caso07 = 529 360 481 12
caso08 = 529-360-481-12
caso09 = [CPF]
caso10 = id[CPF]
caso11 = 52936048112_a
caso12 = {"c": "\u00a052936048112"}
caso13 = Auxílio de [VALOR]
caso14 = protocolo [CPF]
caso15 = 52936048112
caso16 = 5950
chave pii = x
link = pii
```

Em `caso02` as quebras de linha estão representadas por `\n`. A consulta usa a API `v3` porque é nela que os atributos de escopo e de link foram lidos.

**Descarte do lote quando a redação falha** (Collector descartável, com uma instrução que falha quando o nome do span não é JSON):

```bash
f=$(mktemp); chmod 644 "$f"; cat > "$f" <<'EOF'
receivers: {otlp: {protocols: {http: {endpoint: 0.0.0.0:4318}}}}
processors:
  transform/redact:
    error_mode: propagate
    trace_statements:
      - statements: ['set(span.attributes["x"], ParseJSON(span.name))']
exporters: {debug: {verbosity: detailed}}
service: {pipelines: {traces: {receivers: [otlp], processors: [transform/redact], exporters: [debug]}}}
EOF
net=$(docker inspect -f '{{range $k, $v := .NetworkSettings.Networks}}{{$k}}{{end}}' "$(docker compose ps -q app)")
ID=$(docker run -d --network "$net" --network-alias falha -v "$f":/c.yaml:ro otel/opentelemetry-collector-contrib:0.167.0 --config=/c.yaml); sleep 4
docker compose exec -T app python - <<'EOF'
import json, urllib.error, urllib.request
for nomes in (['{"a":1}'], ['{"b":2}', 'quebra']):
    spans = [{"traceId": "a" * 32, "spanId": str(i + 1) * 16, "name": n} for i, n in enumerate(nomes)]
    req = urllib.request.Request("http://falha:4318/v1/traces", json.dumps({"resourceSpans": [{"scopeSpans": [{"spans": spans}]}]}).encode(),
                                 {"Content-Type": "application/json"})
    try:
        print(urllib.request.urlopen(req).status)
    except urllib.error.HTTPError as e:
        print(e.code)
EOF
docker logs $ID 2>&1 | grep -E ' Name +:'
docker rm -f $ID; rm "$f"
```

O primeiro lote responde `200` e o segundo `503`. Só o span `{"a":1}` é exportado: o `{"b":2}`, válido, é descartado junto com o que falhou.
