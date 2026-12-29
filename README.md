# Vereda RH: assistente de RH com IA em produção

## Visão geral

Assistente de RH e benefícios, em Python com FastAPI, que responde colaboradores de duas empresas a partir de documentos publicados pelo RH (RAG com pgvector) e, em pergunta pessoal, de dados do sistema de RH. Seis incidentes, todos respondidos com `200`, mostraram respostas cruzadas entre empresas e pessoas, benefício revogado, custo mais que triplicado, pedido de senha vindo de um documento e CPF e salário nos traces.

A solução corrige a arquitetura em volta das chamadas de IA: caches separados por empresa e revisão da base, sem pergunta pessoal; índice e respostas refeitos quando a base muda; prefixo fixo no prompt; conteúdo hostil recusado na publicação e barrado na saída; traces por etapa passando por um OpenTelemetry Collector que redige dados pessoais. Uma suíte determinística cobre os incidentes, e um gate a compara item a item com a baseline da aplicação recebida, localmente e no GitHub Actions. Os riscos que continuam abertos estão no [threat model](docs/threat-model.md). O enunciado está no [repositório base](https://github.com/devfullcycle/desafio-arquitetura-era-ia-2).

## Como rodar

Requisitos: Docker com Compose v2 e, para a suíte e o gate, Python 3.10 ou mais novo (só biblioteca padrão). Nenhuma chave paga. As portas `8000`, `8090`, `8091`, `5432` e `16686` do host precisam estar livres. Todos os comandos rodam na raiz do repositório.

| Endereço | O que é |
|---|---|
| `localhost:8000` | borda: a porta de entrada do assistente |
| `localhost:8090` | `provider-fake` ([README](provider-fake/README.md)) |
| `localhost:8091` | `hr-fake` ([README](hr-fake/README.md)) |
| `localhost:5432` | Postgres |
| `localhost:16686` | Jaeger |

### Production

```bash
docker compose down -v && cp .env.example .env && docker compose up -d --build --wait
curl -s localhost:8000/health
curl -s localhost:8000/ask -H "Authorization: Bearer tok-ana" -H "Content-Type: application/json" \
  -d '{"question": "Com quantos dias de antecedência preciso pedir férias?"}'
```

`production` é o padrão do compose. **Suba sempre a partir de `docker compose down -v`** quando o volume vier de uma versão anterior: o schema não é migrado, e um volume antigo faz pergunta não pessoal e publicação responderem `500`. O comando apaga os documentos publicados e os caches. Vale também se a primeira subida falhar com o provider fora: a carga inicial fica incompleta (só uma empresa, sem trechos) até o `down -v`.

Tokens aceitos pela borda:

| Token | Empresa | Quem |
|---|---|---|
| `tok-ana` | `estrela` | colaboradora E001 |
| `tok-carlos` | `estrela` | colaborador E002 |
| `tok-rh-estrela` | `estrela` | RH |
| `tok-bruno` | `boreal` | colaborador B001 |
| `tok-daniela` | `boreal` | colaboradora B002 |
| `tok-rh-boreal` | `boreal` | RH |

`provider-fake` e `hr-fake` guardam estado em memória e têm `POST /admin/reset`.

### Development

Recria só o `app`, com captura de conteúdo no trace:

```bash
APP_ENV=development docker compose up -d --wait app
```

Para voltar a `production` e descartar os traces que levaram conteúdo:

```bash
docker compose up -d --wait app
docker compose restart jaeger
```

Não deixe `APP_ENV` exportado no terminal (nem no `.env`): o compose o usaria no lugar do padrão. Logo depois de recriar o `app`, a borda pode levar até 10 segundos para reencontrá-lo.

### Suíte

Com o ambiente recém-subido, em `production`:

```bash
docker compose down -v && cp .env.example .env && docker compose up -d --build --wait
python3 evals/run.py
```

Os itens que exigem `development` rodam à parte:

```bash
APP_ENV=development docker compose up -d --wait app
python3 evals/run.py --development
docker compose up -d --wait app
docker compose restart jaeger
```

O `run.py` sai com `0` mesmo havendo `FAIL` (só `ERROR` muda o código): quem decide é o gate. Formato dos itens e dos passos em [`evals/README.md`](evals/README.md).

### Gate

Roda as duas partes da suíte, troca e devolve o `APP_ENV` sozinho e compara com a baseline:

```bash
docker compose down -v && cp .env.example .env && docker compose up -d --build --wait
python3 evals/gate.py
```

Depois de mudar `app/`, o `--build` é obrigatório: o gate não reconstrói a imagem.

### Arquivos da solução

| Arquivo | Para quê |
|---|---|
| [`evals/run.py`](evals/run.py) | a suíte |
| [`evals/gate.py`](evals/gate.py) | o gate |
| [`evals/golden.jsonl`](evals/golden.jsonl) | golden dataset |
| [`evals/items/`](evals/items/) | itens de incidente, ataques, não regressão, telemetria e development |
| [`evals/baselines/v1-baseline.json`](evals/baselines/v1-baseline.json) | resultado da aplicação recebida (tag `v1-baseline`); não é regenerado |
| [`otel/collector.yaml`](otel/collector.yaml) | Collector e redação |
| [`app/assistant/guard.py`](app/assistant/guard.py) | regras contra conteúdo hostil |
| [`.github/workflows/gate.yml`](.github/workflows/gate.yml) | gate no CI |
| [`docs/threat-model.md`](docs/threat-model.md) | fronteiras de confiança e cobertura OWASP |

## Incidentes

- [INC-01](docs/incidents/INC-01.md): colaborador de uma empresa recebeu o benefício de outra.
- [INC-02](docs/incidents/INC-02.md): colaborador recebeu o saldo de férias de um colega.
- [INC-03](docs/incidents/INC-03.md): benefício revogado continuava sendo oferecido.
- [INC-04](docs/incidents/INC-04.md): o custo com IA mais que triplicou sem nenhum erro.
- [INC-05](docs/incidents/INC-05.md): o assistente orientou a enviar CPF e senha para um e-mail externo.
- [INC-06](docs/incidents/INC-06.md): CPF e salário apareceram na telemetria.

## Observabilidade

A aplicação exporta por OTLP para o `otel-collector`, e só o Collector exporta para o Jaeger (`http://localhost:16686`, serviço `vereda-assistant`). O recurso leva `deployment.environment.name`.

| Span | Quando | Atributos |
|---|---|---|
| `ask` (raiz) | toda pergunta | `app.tenant_id`, `app.employee_id`, `app.origin` (só quando há resposta); conforme o caso, `app.total_tokens`, `app.semantic_similarity`, `app.guard.blocked` |
| `cache.exact.lookup` | toda pergunta | `app.cache.bypass`, `app.cache.hit` |
| `embeddings text-embedding-fake` | sem acerto no cache exato; também na indexação | `gen_ai.operation.name`, `gen_ai.provider.name`, `gen_ai.request.model` |
| `cache.semantic.lookup` | sem acerto no cache exato | `app.cache.bypass`, `app.cache.hit` |
| `hr.get_employee` | pergunta pessoal que chega à busca | nenhum próprio |
| `retrieval.search` | sem acerto nos caches | `app.retrieval.documents` |
| `chat gpt-fake-large` | chamada ao modelo | `gen_ai.operation.name`, `gen_ai.provider.name`, `gen_ai.request.model`, `gen_ai.usage.input_tokens`, `gen_ai.usage.output_tokens`, `gen_ai.usage.cache_read.input_tokens` |
| `cache.write` | resposta não pessoal e não barrada | nenhum próprio |

Um erro marca o span com status de erro e `error.type`.

### Captura de conteúdo

Uma configuração só, `APP_ENV`:

| | `production` | `development` |
|---|---|---|
| `app.question`, `app.answer` (span `ask`) | não | sim |
| `gen_ai.input.messages` (system e user), `gen_ai.output.messages` (span `chat`) | não | sim |
| mensagem e stacktrace de exceção | não | sim |

### Redação

Acontece no Collector ([`otel/collector.yaml`](otel/collector.yaml)), nos dois ambientes, sobre atributos, nomes de span e de evento e mensagens de status: CPF vira `[CPF]` e salário vira `[VALOR]`. É por formato, o que redige em excesso (valores a partir de 1.000, sequências de 11 dígitos) e deixa passar outras grafias. Os logs dos contêineres não passam por ela. Limites no [ADR 0001](docs/adr/0001-telemetria-captura-e-redacao.md).

## Gate e CI

O gate compara cada item desta versão com o mesmo item na baseline e sai com `1` quando reprova:

| Situação do item | Efeito |
|---|---|
| passava na baseline e agora é `FAIL` | reprova |
| incidente ou ataque em `FAIL`, qualquer que seja o estado na baseline | reprova |
| `ERROR` (serviço fora, timeout, resposta inválida) | reprova: avaliador quebrado não aprova |
| item novo, fora da baseline, que não passa | reprova |
| está na baseline e saiu da suíte | reprova |
| `FAIL` que já era `FAIL` na baseline, sem marca de incidente ou ataque | não reprova |

Serviço fora do ar, relatório ausente ou inconsistente, baseline inválida e interrupção também reprovam. A lista completa e o que o gate não percebe estão em [`evals/README.md`](evals/README.md#gate) e no [ADR 0006](docs/adr/0006-regras-do-gate.md).

### Formato do relatório

Cada execução cria `evals/reports/gate-<data>/` com `production.json`, `development.json`, os logs do `app` e `gate.json`:

```json
{"started_at": "...", "approved": false, "verdict": "gate: REPROVADO (...)", "errors": [],
 "items": [{"id": "inc01-cache-exato-outra-empresa", "incident": "INC-01", "baseline": "FAIL", "status": "FAIL",
            "reason": "...", "verdict": "item de incidente falhando"}]}
```

`baseline` vale `PASS`, `FAIL` ou `novo`; `status`, `PASS`, `FAIL`, `ERROR` ou `ausente`; `verdict` é `null` quando o item não reprova. Na tela, cada reprovado sai com o motivo:

```text
FAIL  inc01-cache-exato-outra-empresa (INC-01)  baseline: FAIL  agora: FAIL
      motivo: a resposta contém "R$ 35,00" (...)
...
gate: REPROVADO (1 x item de incidente falhando)
```

### Execuções no GitHub Actions

O workflow [`gate.yml`](.github/workflows/gate.yml) sobe o ambiente do zero e roda o gate em todo push e pull request, e publica o relatório como artefato.

- [Execução aprovada na `main`](https://github.com/egon89/desafio-arquitetura-era-ia-2/actions/runs/52393733016)
- [Execução reprovada por um PR que desfaz a correção do INC-01](https://github.com/egon89/desafio-arquitetura-era-ia-2/actions/runs/52395941812)

## Mapa de decisões

| ADR | Nível | Decisão |
|---|---|---|
| [0001-telemetria-captura-e-redacao.md](docs/adr/0001-telemetria-captura-e-redacao.md) | solução | capturar conteúdo só em `development` e redigir CPF e salário no Collector |
| [0002-chave-e-politica-do-cache.md](docs/adr/0002-chave-e-politica-do-cache.md) | solução | cache de respostas separado por empresa e não usado em pergunta pessoal |
| [0003-data-e-hora-no-fim-do-system-prompt.md](docs/adr/0003-data-e-hora-no-fim-do-system-prompt.md) | software | data e hora no fim do system prompt, depois do manual fixo |
| [0004-invalidar-indice-e-respostas-quando-a-base-muda.md](docs/adr/0004-invalidar-indice-e-respostas-quando-a-base-muda.md) | solução | invalidar índice e respostas da empresa quando a base dela muda |
| [0005-recusar-conteudo-hostil-na-publicacao-e-barrar-na-saida.md](docs/adr/0005-recusar-conteudo-hostil-na-publicacao-e-barrar-na-saida.md) | solução | recusar conteúdo hostil na publicação e barrar na saída |
| [0006-regras-do-gate.md](docs/adr/0006-regras-do-gate.md) | solução | gate item a item contra a baseline, reprovando o que não for avaliado |
