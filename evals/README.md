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

Confere que as mensagens enviadas ao modelo (system e user) vão para o trace, com a data e a hora do momento da chamada (até 2 s do início do span). São duas perguntas: uma pessoal, que também não pode levar CPF nem salário ao trace, e uma geral. Grava o próprio relatório:

```bash
APP_ENV=development docker compose up -d --wait app
python3 evals/run.py --development
docker compose up -d --wait app               # volta para production
docker compose restart jaeger                 # descarta os traces com conteúdo
```

A pergunta geral precisa chegar ao modelo: se ela já estiver no cache, o item vira `ERROR`.

O item `inc04-prefixo-do-prompt-em-cache` faz uma pergunta pessoal e depois uma geral, de outra empresa: o prefixo só é reaproveitado se nada que varie por empresa ou por pessoa vier antes do manual.

## Resultado

Cada item termina em um de três estados:

| Status | Significado |
|---|---|
| `PASS` | o critério foi observado e atendido |
| `FAIL` | o critério não foi atendido |
| `ERROR` | não deu para avaliar: serviço fora, HTTP inesperado, timeout, JSON inválido ou pré-condição não observada |

O código de saída é `2` quando há algum `ERROR` e `0` caso contrário. Um `FAIL` não muda o código de saída: decidir se o resultado reprova é papel do gate.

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
