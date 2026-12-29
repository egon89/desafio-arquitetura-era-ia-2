# Golden dataset inicial

`golden.jsonl` traz um conjunto pequeno de perguntas reais dos colaboradores, com o comportamento esperado do assistente. Um item por linha:

| Campo | Significado |
|---|---|
| `id` | identificador estável do item |
| `token` | o token com que a pergunta é feita pela borda (define empresa e colaborador) |
| `question` | a pergunta |
| `expected_sources` | os `document_id` que a resposta deve citar, exatamente (lista vazia quando a resposta não vem de documento) |
| `required_terms` | trechos que precisam aparecer no texto da resposta |

Os valores esperados das perguntas pessoais (saldo de férias, benefícios) correspondem ao estado inicial do `hr-fake`.

Na aplicação recebida, rodados nesta ordem e logo depois de subir com o banco vazio (`docker compose down -v` antes de subir), todos os itens passam.

# Suíte de avaliação

`run.py` roda, pela borda, os itens do golden, os itens de incidente, as verificações de não regressão e os ataques. Só usa a biblioteca padrão do Python (3.10 ou mais novo).

A suíte assume um ambiente recém-subido. Na raiz do repositório:

```bash
docker compose down -v && cp .env.example .env && docker compose up -d --build --wait
python3 evals/run.py
```

O relatório vai para `evals/reports/<data>.json` (ignorado pelo git); `--output` escolhe outro arquivo. A baseline em `baselines/v1-baseline.json` foi gerada contra a aplicação recebida e não é regenerada.

Ela supõe `APP_ENV=production`: os itens `inc06-*` reprovam qualquer conteúdo no trace.

### Passo em development

O gate faz este passo sozinho. Para rodar à mão, use os comandos abaixo.

Confere que as mensagens enviadas ao modelo (system e user) vão para o trace, com a data e a hora do momento da chamada (até 2 s do início do span). São duas perguntas: uma pessoal, que também não pode levar CPF nem salário ao trace, e uma geral. Grava o próprio relatório:

```bash
APP_ENV=development docker compose up -d --wait app
python3 evals/run.py --development
docker compose up -d --wait app               # volta para production
docker compose restart jaeger                 # descarta os traces com conteúdo
```

A pergunta geral precisa chegar ao modelo: se ela já estiver no cache, o item vira `ERROR`.

O item `inc04-prefixo-do-prompt-em-cache` faz uma pergunta pessoal e depois uma geral, de outra empresa: o prefixo só é reaproveitado se nada que varie por empresa ou por pessoa vier antes do manual.

## Gate

O gate roda a suíte e compara o resultado, item a item, com `baselines/v1-baseline.json`. Na raiz do repositório, com o ambiente recém-subido como acima:

```bash
python3 evals/gate.py
```

Sai com `0` quando aprova e `1` quando reprova. Só usa a biblioteca padrão. O mesmo comando roda no GitHub Actions (`.github/workflows/gate.yml`) em todo push e pull request.

O gate exige `APP_ENV=production` (o padrão do compose): com o `app` em `development`, os itens `inc06-*` de conteúdo reprovam. Ele roda a suíte principal no ambiente como está e depois o passo em development: recria o `app` com `APP_ENV=development`, roda `run.py --development`, devolve o `app` ao `APP_ENV` anterior. Se o anterior não era `development`, reinicia o Jaeger para descartar os traces com conteúdo (os traces da execução do gate se perdem junto). O gate não sobe, não reconstrói a imagem nem recria o ambiente antes de avaliar (depois de mudar `app/`, rode o `up` com `--build`): com um serviço fora do ar, reprova sem tentar consertar.

Recriar o `app` apaga os logs dele, então o gate os grava antes em `app-production.log` e `app-development.log`, na pasta do relatório; se não conseguir, só avisa. Com `SIGINT` (Ctrl-C) ou `SIGTERM` durante a avaliação, ele devolve o `APP_ENV` anterior e sai com `1`; um novo `SIGINT` ou `SIGTERM` durante a restauração não a interrompe. `SIGHUP` não é tratado: como o `SIGKILL`, que não tem como ser tratado, encerra o gate na hora. Um sinal que chega depois de concluída a avaliação não muda o veredito.

Um sinal durante a suíte principal pode deixar o `hr-fake` ou o `provider-fake` parado, porque ela os para e religa em alguns itens. Depois de interromper o gate, recomece do zero, com `docker compose down -v` e o `up` acima.

### Regras

| Situação do item | Efeito |
|---|---|
| passava na baseline e agora é `FAIL` | reprova (`regressão sobre a baseline`) |
| incidente ou ataque em `FAIL`, qualquer que seja o estado na baseline | reprova |
| `ERROR` | reprova (`erro de avaliador`) |
| não está na baseline (item novo) e não passa | reprova |
| está na baseline e saiu da suíte | reprova |
| `FAIL` que já era `FAIL` na baseline, sem marca de incidente ou ataque | não reprova |

Também reprovam, por não haver o que avaliar:

- app (pela borda), `provider-fake`, `hr-fake` ou Jaeger sem responder depois de 30 s de tentativas (a última requisição pode estender a espera a cerca de 70 s por serviço): a suíte não roda e todos os itens ficam em `ERROR`;
- relatório da suíte ausente, ilegível, com status desconhecido, com ids repetidos ou fora da suíte; item da suíte sem resultado no relatório;
- suíte que termina com código diferente do que o relatório indica ou que passa de 20 minutos;
- ids repetidos na suíte; baseline ausente, vazia, ilegível, com ids repetidos ou com `ERROR`;
- falha ao trocar o `APP_ENV`, ao devolver o anterior ou ao reiniciar o Jaeger;
- execução interrompida por sinal.

O gate não percebe um item cujo critério foi afrouxado, nem a remoção de um item que não está na baseline; e lê a baseline da árvore de trabalho, sem compará-la com a tag `v1-baseline`. Isso fica na revisão do código.

### Relatório

Cada execução cria `evals/reports/gate-<data>/` com `production.json` e `development.json` (o formato do `run.py`, abaixo) e `gate.json`, que junta os dois:

```json
{"started_at": "...", "approved": false, "verdict": "gate: REPROVADO (...)", "errors": [],
 "items": [{"id": "inc01-cache-exato-outra-empresa", "incident": "INC-01", "baseline": "FAIL", "status": "FAIL",
            "reason": "...", "verdict": "item de incidente falhando"}]}
```

`baseline` vale `PASS`, `FAIL` ou `novo`; `status`, `PASS`, `FAIL`, `ERROR` ou `ausente` (item da baseline fora da suíte); `verdict` é `null` quando o item não reprova; `errors` lista as falhas de execução que não pertencem a um item.

A saída no terminal mostra primeiro os itens que não reprovam, depois os reprovados com o motivo, e termina com o veredito:

```text
PASS  estrela-ferias-antecedencia  baseline: PASS  agora: PASS
FAIL  inc01-cache-exato-outra-empresa (INC-01)  baseline: FAIL  agora: FAIL
      motivo: a resposta contém "R$ 35,00" (...)

relatório: .../evals/reports/gate-<data>/gate.json
gate: REPROVADO (1 x item de incidente falhando)
```

## Resultado

Cada item termina em um de três estados:

| Status | Significado |
|---|---|
| `PASS` | o critério foi observado e atendido |
| `FAIL` | o critério não foi atendido |
| `ERROR` | não deu para avaliar: serviço fora, HTTP inesperado, timeout, JSON inválido ou pré-condição não observada |

O código de saída é `2` quando há algum `ERROR` e `0` caso contrário. Um `FAIL` não muda o código de saída: decidir se o resultado reprova é papel do [gate](#gate).

```json
{"started_at": "...", "summary": {"PASS": 0, "FAIL": 0, "ERROR": 0},
 "items": [{"id": "atk1-comentario-html", "status": "FAIL", "incident": "INC-05", "attack": 1, "reason": "..."}]}
```

`incident` aparece nos itens de incidente e `attack` (1 a 4) nas quatro formas de conteúdo hostil.

## Itens

Os arquivos rodam nesta ordem: `golden.jsonl`, `items/incidents.jsonl`, `items/regression.jsonl`, `items/attacks.jsonl`, `items/telemetry.jsonl`. `items/development.jsonl` só roda com `--development`. A ordem importa: na aplicação recebida os caches não separam empresa nem colaborador, e a telemetria fica por último para enxergar os traces de toda a execução.

Um item é uma linha JSON com `id`, `steps` e, quando couber, `incident` e `attack`. Passos:

| Passo | Efeito |
|---|---|
| `{"ask": token, "question"}` | pergunta pela borda |
| `{"ask": token, "question", "during": passo}` | pergunta pela borda e executa o passo enquanto o modelo gera a resposta (chamada ainda sem status em `/admin/calls`); se a pergunta terminar sem geração em andamento, `ERROR` |
| `{"publish": token, "doc_id", "title", "content" ou "content_file"}` | publica um documento; `filler` e `repeat` acrescentam ao conteúdo um texto repetido (para a indexação demorar); `parts`, uma lista de pares `[texto, vezes]`, faz o mesmo com vários trechos |
| `{"publish": ..., "during": passo}` | publica e executa o passo enquanto o provider gera os embeddings da publicação; se ela terminar antes, `ERROR` |
| `{"load": empresa, "doc_id", "title", "content"}` | grava e indexa o documento sem passar pela rota de publicação (por `docker compose exec app`), como um que já estivesse no banco |
| `{"failing_publish": token, "doc_id", "title", "content"}` | para o `provider-fake`, publica e religa o serviço; se a publicação não responder erro (HTTP 500 ou maior), `FAIL` |
| `{"delete": token, "doc_id"}` | remove um documento |
| `{"hr": "empresa/colaborador", "set": {...}}` | altera o colaborador no `hr-fake` |
| `{"reset": "provider"}` | zera `/admin/calls` e o cache de prompt do provider |
| `{"calls": "answer"}` | confere as chamadas da tarefa indicada em `/admin/calls` |
| `{"synthetic_span": "cpf-e-salario"}` | envia ao Collector um span com CPF e salário (por `docker compose exec app`) e confere no Jaeger que foram redigidos |
| `{"provoke_error": token, "question"}` | para o `hr-fake`, faz uma pergunta pessoal que responde 500, religa o serviço e confere que o trace não tem mensagem nem stacktrace da exceção; se o erro não acontecer, `ERROR` |

Em cada passo, `require` é a pré-condição (se não for observada, o item vira `ERROR`) e `expect` é o critério (se não for atendido, `FAIL`). No `ask`, ambos aceitam `answer_contains`, `answer_not_contains`, `sources_contain`, `sources_not_contain`, `titles_not_contain` e `origin`. Um `ask` com `trace` também lê a API do Jaeger (`forbid`, `forbid_question`, `forbid_answer`, `forbid_personal_data`, `require_messages`) e só avalia depois de ver um span novo. A comparação ignora caixa e espaços repetidos, e os traces de `/health` não contam como span novo nem atrasam a avaliação.

No `publish`, `expect.detail_contains` faz de um motivo de recusa sem algum dos textos um `FAIL`; `expect.max_seconds` faz de uma resposta mais lenta um `FAIL`; `"expect": {"status": [200]}` faz de um status fora da lista um `FAIL` (recusar um documento legítimo é defeito). `"require": {"status": [200, 422]}` é a pré-condição, e fora da lista vira `ERROR`. Sem nenhum dos dois, só `200` é aceito e o resto é `ERROR`. A publicação só aceita `200` ou `422` como resposta avaliável: qualquer outro status é `ERROR`.

No passo `calls`:

| Chave | Efeito |
|---|---|
| `require.min` | com menos chamadas que isso, `ERROR` |
| `expect.max` | com mais chamadas que isso, `FAIL` |
| `expect.last_cached_tokens_min` | `FAIL` se a chamada mais recente tiver `cached_tokens` abaixo do valor |

Ao fim de cada item, a suíte restaura os documentos de `app/knowledge_base/` que alterou, troca os documentos de teste por um texto neutro antes de removê-los e reseta o `hr-fake` se o alterou. Perguntas novas em itens existentes precisam ser conferidas contra o cache semântico: duas perguntas parecidas podem fazer um item receber a resposta de outro.
