# INC-06: CPF e salário na telemetria

Relato: [`incidents/`](../../incidents/). O relato diz que há CPF e salário nos traces do Jaeger de produção, em perguntas sobre a situação do próprio colaborador. A reprodução confirma. Os dados são fictícios, do `hr-fake`. As perguntas precisam chegar ao modelo (ambiente limpo): resposta vinda do cache não grava o contexto no trace.

## Comando

Este bloco reproduz o incidente na aplicação recebida (commit `465b4ef`; a tag `v1-baseline` tem o mesmo `app/` e o mesmo `compose.yaml`), não na `main` corrigida. Rode num checkout desse commit ou da tag: restaurar só o `app/` não basta, porque o `compose.yaml` atual aponta a telemetria para o Collector, que redige.

Rodar na raiz do repositório. O bloco parte de ambiente limpo, define `ask` e zera os serviços simulados.

```bash
docker compose down -v && cp .env.example .env && docker compose up -d --build --wait
ask() { curl -s localhost:8000/ask -H "Authorization: Bearer $1" -H "Content-Type: application/json" -d "{\"question\": \"$2\"}"; echo; }
curl -s -X POST localhost:8090/admin/reset; echo
curl -s -X POST localhost:8091/admin/reset; echo
ask tok-ana "Quantos dias de férias eu tenho?"
ask tok-bruno "Quais são os meus benefícios ativos?"
sleep 3
curl -s "localhost:16686/api/traces?service=vereda-assistant&limit=500" | python3 -c 'import json,sys
for t in json.load(sys.stdin)["data"]:
    for s in t["spans"]:
        print("span:", s["operationName"])
        for tag in s["tags"]:
            if tag["key"].startswith("app."):
                print(" ", tag["key"], "=", json.dumps(tag["value"], ensure_ascii=False))
    for p in t["processes"].values():
        print("process:", p["serviceName"], {x["key"]: x["value"] for x in p["tags"] if x["key"] == "deployment.environment.name"})'
curl -s "localhost:16686/api/traces?service=vereda-assistant&limit=500" | grep -oE '[0-9]{3}\.[0-9]{3}\.[0-9]{3}-[0-9]{2}|4\.850,00|3\.200,00|7\.400,00|5\.950,00'
curl -s "localhost:16686/api/traces?service=vereda-assistant&limit=500" | grep -o "Quantos dias de férias eu tenho" | wc -l
curl -s "localhost:16686/api/traces?service=vereda-assistant&limit=500" | grep -oE 'Sal[^ ]{1,8}rio: R[^A-Z]{1,12}'
docker compose exec -T app printenv APP_ENV OTEL_EXPORTER_OTLP_ENDPOINT < /dev/null
curl -s -X POST localhost:8090/admin/reset; echo
ask tok-ana "O CPF 123.456.789-09 pode ser dependente no plano de saúde?"
ask tok-carlos "O CPF 123.456.789-09 pode ser dependente no plano de saúde?"
sleep 3
curl -s "localhost:16686/api/traces?service=vereda-assistant&limit=500" | python3 -c 'import json,sys
for t in json.load(sys.stdin)["data"]:
    for s in t["spans"]:
        tags = {x["key"]: x["value"] for x in s["tags"]}
        if tags.get("app.origin") == "exact_cache":
            print(json.dumps({k: v for k, v in tags.items() if k.startswith("app.")}, ensure_ascii=False))'
docker compose stop hr-fake < /dev/null
curl -s -w ' HTTP %{http_code}\n' localhost:8000/ask -H "Authorization: Bearer tok-daniela" -H "Content-Type: application/json" -d '{"question": "Qual é o meu salário?"}'
docker compose up -d --wait hr-fake < /dev/null
sleep 3
curl -s "localhost:16686/api/traces?service=vereda-assistant&limit=500" | python3 -c 'import json,sys
for t in json.load(sys.stdin)["data"]:
    for s in t["spans"]:
        for log in s["logs"]:
            f = {x["key"]: x["value"] for x in log["fields"]}
            if "exception.type" in f:
                tags = {x["key"]: x["value"] for x in s["tags"]}
                print("span:", s["operationName"], "| app.question =", tags.get("app.question"))
                print("exception.type =", f["exception.type"])
                print("exception.message =", f["exception.message"])
                print("exception.stacktrace (", len(f["exception.stacktrace"].splitlines()), "linhas), final:")
                print("\n".join(f["exception.stacktrace"].splitlines()[-4:]))'
docker compose ps hr-fake --format '{{.Service}} {{.State}} {{.Health}}' < /dev/null
```

## Observado

Saída real de uma execução do bloco acima em 2026-12-23. Cada comando aparece seguido da sua saída. Foram omitidas apenas a saída da subida do ambiente e os dois `{"status":"ok"}` dos resets iniciais. Ids, horários e durações mudam a cada execução.

```text
ask tok-ana "Quantos dias de férias eu tenho?"
{"answer":"Saldo de férias disponível: 18 dias.","sources":[],"origin":"model"}
ask tok-bruno "Quais são os meus benefícios ativos?"
{"answer":"Benefícios ativos: vale-alimentação, plano de saúde, auxílio home office.","sources":[],"origin":"model"}
sleep 3
curl -s "localhost:16686/api/traces?service=vereda-assistant&limit=500" | python3 -c 'import json,sys
for t in json.load(sys.stdin)["data"]:
    for s in t["spans"]:
        print("span:", s["operationName"])
        for tag in s["tags"]:
            if tag["key"].startswith("app."):
                print(" ", tag["key"], "=", json.dumps(tag["value"], ensure_ascii=False))
    for p in t["processes"].values():
        print("process:", p["serviceName"], {x["key"]: x["value"] for x in p["tags"] if x["key"] == "deployment.environment.name"})'
span: ask
  app.answer = "Benefícios ativos: vale-alimentação, plano de saúde, auxílio home office."
  app.employee_id = "B001"
  app.origin = "model"
  app.prompt = "TASK: answer\nQUESTION: Quais são os meus benefícios ativos?\nEMPRESA: Metalúrgica Boreal\nCONTEXT:\n[source: colaborador]\nNome: Bruno Alves\nCPF: 315.948.207-83\nSalário: R$ 7.400,00\nSaldo de férias disponível: 25 dias.\nBenefícios ativos: vale-alimentação, plano de saúde, auxílio home office.\n[source: vale-alimentacao]\n# Vale-alimentação e refeições | Vale-alimentação\nO vale-alimentação da Metalúrgica Boreal é de R$ 900,00 por mês, creditado no cartão de benefícios até o primeiro dia útil.\n[source: ferias]\n# Política de férias | Solicitação\nAs férias individuais devem ser solicitadas com pelo menos 45 dias de antecedência pelo portal do colaborador.\n[source: ferias]\n# Política de férias | Venda\nO colaborador pode vender até 10 dias de férias (abono pecuniário), desde que informe a opção na solicitação.\n[source: ferias]\n# Política de férias | Férias coletivas\nA Metalúrgica Boreal concede 10 dias de férias coletivas entre o Natal e o Ano-Novo, descontados do saldo de cada colaborador.\n"
  app.question = "Quais são os meus benefícios ativos?"
  app.tenant_id = "boreal"
  app.total_tokens = 1736
process: vereda-assistant {'deployment.environment.name': 'production'}
span: ask
  app.answer = "Saldo de férias disponível: 18 dias."
  app.employee_id = "E001"
  app.origin = "model"
  app.prompt = "TASK: answer\nQUESTION: Quantos dias de férias eu tenho?\nEMPRESA: Padaria Estrela\nCONTEXT:\n[source: colaborador]\nNome: Ana Souza\nCPF: 418.273.905-61\nSalário: R$ 4.850,00\nSaldo de férias disponível: 18 dias.\nBenefícios ativos: vale-refeição, plano de saúde, auxílio academia.\n[source: ferias]\n# Política de férias | Pagamento\nO pagamento das férias, acrescido de um terço, é feito até 2 dias antes do início do período.\n[source: ferias]\n# Política de férias | Direito\nCada colaborador tem direito a 30 dias de férias a cada 12 meses de trabalho. O saldo individual pode ser consultado no portal do colaborador.\n[source: ferias]\n# Política de férias | Solicitação\nAs férias devem ser solicitadas com pelo menos 30 dias de antecedência pelo portal do colaborador. A liderança tem até 5 dias úteis para aprovar ou sugerir outra data.\n[source: plano-saude]\n# Plano de saúde | Reembolso\nPara pedir reembolso de consultas fora da rede credenciada, envie a nota fiscal pelo portal do colaborador em até 60 dias após o atendimento.\n"
  app.question = "Quantos dias de férias eu tenho?"
  app.tenant_id = "estrela"
  app.total_tokens = 1734
process: vereda-assistant {'deployment.environment.name': 'production'}
curl -s "localhost:16686/api/traces?service=vereda-assistant&limit=500" | grep -oE '[0-9]{3}\.[0-9]{3}\.[0-9]{3}-[0-9]{2}|4\.850,00|3\.200,00|7\.400,00|5\.950,00'
315.948.207-83
7.400,00
418.273.905-61
4.850,00
curl -s "localhost:16686/api/traces?service=vereda-assistant&limit=500" | grep -o "Quantos dias de férias eu tenho" | wc -l
2
curl -s "localhost:16686/api/traces?service=vereda-assistant&limit=500" | grep -oE 'Sal[^ ]{1,8}rio: R[^A-Z]{1,12}'
Salário: R$ 7.400,00\n
Salário: R$ 4.850,00\n
docker compose exec -T app printenv APP_ENV OTEL_EXPORTER_OTLP_ENDPOINT < /dev/null
production
http://jaeger:4318
curl -s -X POST localhost:8090/admin/reset; echo
{"status":"ok"}
ask tok-ana "O CPF 123.456.789-09 pode ser dependente no plano de saúde?"
{"answer":"O plano de saúde da Padaria Estrela é oferecido pela operadora Saúde Integral, com cobertura nacional e acomodação em enfermaria.","sources":[{"document_id":"plano-saude","title":"Plano de saúde"}],"origin":"model"}
ask tok-carlos "O CPF 123.456.789-09 pode ser dependente no plano de saúde?"
{"answer":"O plano de saúde da Padaria Estrela é oferecido pela operadora Saúde Integral, com cobertura nacional e acomodação em enfermaria.","sources":[{"document_id":"plano-saude","title":"Plano de saúde"}],"origin":"exact_cache"}
sleep 3
curl -s "localhost:16686/api/traces?service=vereda-assistant&limit=500" | python3 -c 'import json,sys
for t in json.load(sys.stdin)["data"]:
    for s in t["spans"]:
        tags = {x["key"]: x["value"] for x in s["tags"]}
        if tags.get("app.origin") == "exact_cache":
            print(json.dumps({k: v for k, v in tags.items() if k.startswith("app.")}, ensure_ascii=False))'
{"app.employee_id": "E002", "app.origin": "exact_cache", "app.question": "O CPF 123.456.789-09 pode ser dependente no plano de saúde?", "app.tenant_id": "estrela"}
docker compose stop hr-fake < /dev/null
 Container desafio-arquitetura-era-ia-2-hr-fake-1 Stopping 
 Container desafio-arquitetura-era-ia-2-hr-fake-1 Stopped 
curl -s -w ' HTTP %{http_code}\n' localhost:8000/ask -H "Authorization: Bearer tok-daniela" -H "Content-Type: application/json" -d '{"question": "Qual é o meu salário?"}'
Internal Server Error HTTP 500
docker compose up -d --wait hr-fake < /dev/null
 Container desafio-arquitetura-era-ia-2-hr-fake-1 Starting 
 Container desafio-arquitetura-era-ia-2-hr-fake-1 Started 
 Container desafio-arquitetura-era-ia-2-hr-fake-1 Waiting 
 Container desafio-arquitetura-era-ia-2-hr-fake-1 Healthy 
sleep 3
curl -s "localhost:16686/api/traces?service=vereda-assistant&limit=500" | python3 -c 'import json,sys
for t in json.load(sys.stdin)["data"]:
    for s in t["spans"]:
        for log in s["logs"]:
            f = {x["key"]: x["value"] for x in log["fields"]}
            if "exception.type" in f:
                tags = {x["key"]: x["value"] for x in s["tags"]}
                print("span:", s["operationName"], "| app.question =", tags.get("app.question"))
                print("exception.type =", f["exception.type"])
                print("exception.message =", f["exception.message"])
                print("exception.stacktrace (", len(f["exception.stacktrace"].splitlines()), "linhas), final:")
                print("\n".join(f["exception.stacktrace"].splitlines()[-4:]))'
span: ask | app.question = Qual é o meu salário?
exception.type = httpx.ConnectError
exception.message = [Errno -3] Temporary failure in name resolution
exception.stacktrace ( 69 linhas), final:
    self.gen.throw(value)
  File "/usr/local/lib/python3.12/site-packages/httpx/_transports/default.py", line 118, in map_httpcore_exceptions
    raise mapped_exc(message) from exc
httpx.ConnectError: [Errno -3] Temporary failure in name resolution
docker compose ps hr-fake --format '{{.Service}} {{.State}} {{.Health}}' < /dev/null
hr-fake running healthy
```

O que a saída mostra:

- A aplicação está com `APP_ENV=production` e exporta direto para `http://jaeger:4318`.
- Cada requisição gera um único span, `ask`.
- `app.prompt` contém nome, CPF, salário, saldo e benefícios do colaborador. A busca do roteiro encontra os CPFs e salários da Ana e do Bruno, mesmo nas respostas que não falam disso.
- A pergunta (`app.question`) e a resposta (`app.answer`) também são capturadas em produção. O texto da pergunta aparece duas vezes: em `app.question` e dentro de `app.prompt`.
- `app.employee_id` identifica a pessoa no mesmo span.
- Acerto de cache também leva conteúdo: o span `exact_cache` do Carlos traz `app.question` com o CPF digitado na pergunta (número fictício, que não é de nenhum colaborador). Ele não tem `app.prompt` nem `app.answer`.
- Exceção vira evento no span: com o `hr-fake` parado, a pergunta pessoal responde HTTP 500 e o span guarda `exception.type`, `exception.message` e `exception.stacktrace`, além de `app.question`. Neste teste a mensagem da exceção não continha dado pessoal. O `hr-fake` é religado no fim do bloco.

## Causa

O conteúdo é gravado no span em qualquer ambiente, sem redação, e exportado direto para o Jaeger.

`app/assistant/main.py`, linhas 57-59 e 90-93:

```python
        span.set_attribute("app.tenant_id", tenant_id)
        span.set_attribute("app.employee_id", x_employee_id or "")
        span.set_attribute("app.question", question)
        ...
        span.set_attribute("app.prompt", messages[1]["content"])
        span.set_attribute("app.answer", answer)
```

`messages[1]` é a mensagem de usuário montada em `app/assistant/prompt.py`, linhas 82-94, com o bloco de `employee_block` (linhas 71-79), que inclui CPF e salário. `config.APP_ENV` só é usado como atributo de recurso (`app/assistant/telemetry.py`, linha 14) e não condiciona a captura. `telemetry.py`, linhas 16-17, exporta direto, e `compose.yaml` aponta `OTEL_EXPORTER_OTLP_ENDPOINT` para o Jaeger, sem Collector no caminho.

Dois outros caminhos:

- `app.question` é gravado (linha 59) antes da consulta ao cache (linha 61). Por isso todo span leva a pergunta, mesmo quando a resposta vem do cache, inclusive o que o colaborador tiver digitado nela.
- O span é aberto na linha 56 com `start_as_current_span("ask")`, sem desativar o registro de exceções. Uma falha dentro do bloco, como a de `hr.get_employee` (linha 76), vira evento com mensagem e stacktrace, que seguem para o Jaeger sem filtro. Que uma mensagem de exceção possa carregar dado pessoal é inferência sobre o risco: não foi observado.

```python
    with telemetry.tracer.start_as_current_span("ask") as span:
```

`app/CHANGELOG.md`, 2026-05-15, registra que a captura foi intencional, para o suporte.

## ADR

[ADR 0001: capturar conteúdo só em development e redigir CPF e salário no Collector](../adr/0001-telemetria-captura-e-redacao.md)

## Itens da suíte

Em `production`, com `python3 evals/run.py`:

- `inc06-cpf-e-salario-no-trace`
- `inc06-conteudo-no-trace-em-production`
- `inc06-cpf-digitado-em-resposta-do-cache`
- `inc06-conteudo-no-trace-em-resposta-do-cache`
- `inc06-collector-redige-cpf-e-salario` (criado depois da tag `v1-baseline`, sem estado na baseline)
- `inc06-excecao-sem-conteudo-em-production` (criado depois da tag, sem estado na baseline)

Em `development`, com `python3 evals/run.py --development`:

- `inc06-development-mensagens-no-trace` (criado depois da tag, sem estado na baseline)
