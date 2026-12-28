# 0004. Invalidar o índice e as respostas guardadas quando a base de uma empresa muda

- Status: aceita
- Data: 2026-12-27
- Nível: solução

## Contexto

[INC-03](../incidents/INC-03.md): o RH da Estrela removeu o documento `auxilio-academia`, a remoção respondeu com sucesso, e o assistente continuou dizendo que o auxílio é de `R$ 80,00` e citando o documento. O relato fala em 14 pedidos de reembolso já recebidos.

A reprodução na aplicação recebida mostrou duas causas independentes:

- **índice**: os dois trechos de `auxilio-academia` continuaram em `chunks`, sem linha em `documents`. `reindex` só percorria os documentos que existiam. Uma pergunta nova recebia `R$ 80,00` com `origin: model`;
- **respostas guardadas**: a pergunta já feita recebia `R$ 80,00` por `exact_cache`, mesmo depois de apagados os trechos à mão. Publicar e remover não tocavam em nenhum dos dois caches.

A segunda causa vale também para alteração: depois de publicar `R$ 200,00` de auxílio home office, a pergunta já feita recebia `R$ 150,00` por `exact_cache`, e uma pergunta nova recebia `R$ 200,00`.

O requisito 5 do desafio pede que, depois da remoção, nenhuma resposta cite o documento nem repita o conteúdo, para pergunta nova ou já feita, e que a versão alterada substitua a anterior.

Há ainda uma corrida: a chamada ao modelo leva tempo, e a resposta gerada com a base anterior pode ser gravada no cache depois de a base já ter mudado.

E uma falha parcial: a indexação depende do provider para gerar embeddings. Numa primeira implementação desta decisão, a publicação salvava o documento antes de indexar. Com o provider parado, ela respondia 500, o documento ficava com o texto novo, o índice com o antigo, e o cache era apagado; a resposta antiga era então gravada na revisão nova e servida por `exact_cache` até outra mudança na empresa.

Por fim, as escritas simultâneas. `reindex` lê `documents` e `chunks` em comandos separados e grava depois de chamar o provider. Na validação desta decisão, antes de haver um escritor por empresa, publicações e remoções simultâneas trouxeram de volta um documento removido e perderam uma versão nova, com resposta 200, e publicações simultâneas responderam 500 por deadlock no Postgres. Os dois casos se reproduzem tirando o bloqueio (ver Evidência).

## Opções consideradas

As três opções tratam as respostas guardadas. A limpeza do índice é necessária em qualquer uma.

1. **Só apagar (`DELETE`) as respostas da empresa quando a base muda.** Rejeitada: a resposta que estava sendo gerada durante a mudança é gravada depois do `DELETE` e passa a ser servida. Sem a revisão, `inc03-remocao-durante-a-resposta` reprova.
2. **Só a revisão da base na chave.** Rejeitada: as respostas anteriores deixam de ser lidas, mas ficam no banco, inclusive com o conteúdo do documento removido, e se acumulam a cada mudança. A suíte não distingue esta opção da escolhida (ver Limitações).
3. **Revisão na chave e `DELETE` por empresa.** Escolhida.

Para a publicação cuja indexação falha:

1. **Salvar o documento antes, manter o comportamento e declarar o risco.** Rejeitada pelo Usuário: a versão antiga continuaria sendo respondida e guardada na revisão nova, contra o requisito 5.
2. **Salvar o documento antes e não usar o cache enquanto houver indexação pendente.** Rejeitada pelo Usuário: o índice continuaria com o texto antigo, e a resposta sairia dele pelo modelo, com custo de chamada a cada pergunta.
3. **Gerar os embeddings antes de salvar e gravar documento e trechos na mesma transação.** Escolhida: se o provider falha, a publicação não acontece.

Para as escritas simultâneas:

1. **Transação `REPEATABLE READ`, para ler `documents` e `chunks` num só snapshot.** Rejeitada: não cobre a republicação de texto idêntico, que não reescreve trechos. Se outra publicação do mesmo documento terminar entre a leitura e a gravação, o documento volta ao texto anterior e o índice fica com o novo. (Leitura do código; a alternativa não foi implementada.)
2. **Um escritor por empresa nas duas rotas.** Escolhida.

## Decisão

**Índice.** `reindex` passa a apagar os trechos da empresa cujo documento não existe mais em `documents` ([knowledge.py](../../app/assistant/knowledge.py)).

**Respostas.** Cada empresa tem um contador em `knowledge_revision` ([db.py](../../app/assistant/db.py)). No cache exato, a chave é o SHA-256 de `empresa\nrevisão\npergunta normalizada`; no semântico, a consulta filtra por empresa e revisão. `cache.invalidate` avança o contador e apaga as linhas da empresa em `answer_cache` e `semantic_cache` ([cache.py](../../app/assistant/cache.py)). `answer_cache` ganhou a coluna `tenant_id` para isso.

**Publicação.** `reindex` recebe o documento ainda não gravado, gera os embeddings de tudo o que está pendente e só então, numa transação, grava o documento e os trechos ([knowledge.py](../../app/assistant/knowledge.py)). Depois do commit, [main.py](../../app/assistant/main.py) chama `cache.invalidate`. Se a indexação falhar, o documento não é gravado, o índice não muda e o cache continua valendo; o RH recebe 500 e precisa publicar de novo.

**Remoção.** O documento é apagado, e `reindex` roda dentro de `try`, com `cache.invalidate` no `finally`.

**Um escritor por empresa.** Publicar e remover passam por `write_in_turn` ([main.py](../../app/assistant/main.py)), que cobre a operação inteira, da leitura à invalidação, com dois bloqueios:

- uma fila `asyncio` por empresa, no processo. A espera fica fora do pool de threads, para que escritas enfileiradas não segurem as threads que atendem o `/ask`;
- `pg_advisory_lock` por empresa, numa conexão própria, que vale também entre processos e é liberado quando a conexão fecha.

O `/ask` não passa por nenhum dos dois, e uma empresa não espera a outra.

Escolhas dentro da decisão:

| Escolha | Motivo |
|---|---|
| Contador por empresa, e não hash do conteúdo da base | o hash voltaria a um valor antigo quando um documento voltasse ao texto anterior, e respostas guardadas com aquele valor tornariam a valer |
| Revisão lida uma vez, no início do `/ask`, e usada na leitura e na gravação | a resposta gerada durante uma mudança é gravada na revisão anterior e não é lida de novo |
| Avançar a revisão depois do `reindex` | avançada antes, uma pergunta feita durante a indexação buscaria no índice antigo e gravaria a resposta na revisão nova |
| Invalidar em toda publicação ou remoção, mesmo com texto idêntico | a regra não depende de comparar o que mudou |
| Na remoção, invalidar mesmo se a indexação falhar (`finally`) | o documento já saiu, e a limpeza dos órfãos roda antes dos embeddings |
| Na publicação, invalidar só depois do commit | se ela falha, a base é a mesma e as respostas guardadas continuam corretas |

Uma mudança numa empresa não toca na revisão nem nas respostas das outras.

## Consequências

Melhora:

- depois da remoção, os trechos do documento saem do índice e as respostas guardadas da empresa são apagadas; a pergunta já feita e a pergunta nova não repetem o conteúdo;
- a versão alterada passa a valer também para a pergunta já feita;
- uma publicação que falha na indexação não deixa documento e índice divergentes: não grava nada e mantém o cache;
- escritas simultâneas na mesma empresa não se intercalam;
- a resposta gerada durante uma remoção não é reaproveitada;
- a remoção funciona com o provider parado, quando não há documento pendente de indexar.

Piora:

- **Custo e latência.** Qualquer publicação ou remoção, mesmo de texto idêntico ou de um assunto sem relação, descarta todo o cache da empresa. A próxima ocorrência de cada pergunta volta a chamar o modelo (na medição, 1674 tokens de entrada, `cached_tokens=0`, US$ 0,004535).
- Todo `/ask`, inclusive o de pergunta pessoal, faz mais uma consulta ao banco para ler a revisão.
- **Escritas da mesma empresa em série.** Com 8 clientes publicando numa empresa por 40 s, foram 556 publicações concluídas; sem o bloqueio, 2.254 (além de 16 erros 500). O implementador mediu 573 contra 2.676.
- **Fila longa estoura a borda.** A borda espera 30 s. Uma escrita que passe disso na fila recebe 504 e, pelo código, é aplicada depois: o RH vê erro numa operação que acontece. Na vazão medida, cerca de 14 por segundo, seriam umas 400 escritas na frente; com o provider lento, bem menos. (Cálculo e leitura do código, não testado.)
- **Não há tempo limite de espera** em nenhum dos dois bloqueios: uma escrita presa segura as seguintes da mesma empresa. (Leitura do código.)
- **Publicar depende do provider.** Com ele parado, documento novo ou alterado não é salvo. Republicar texto idêntico não gera embeddings.
- **Mudança de schema, sem migração.** Num volume anterior, `answer_cache` não tem `tenant_id` e `semantic_cache` não tem `revision`: pergunta não pessoal e publicação respondem 500 (`UndefinedColumn`); pergunta pessoal continua respondendo. É preciso subir com `docker compose down -v`, o que apaga os documentos publicados.

Limitações e riscos residuais:

- **A resposta gravada depois do `DELETE` fica no banco.** Ela não é lida, mas guarda o conteúdo do documento removido até a próxima mudança da empresa.
- **Enquanto a publicação ou remoção ainda está em andamento**, a revisão não avançou e o cache anterior continua sendo servido. A garantia vale a partir da resposta ao RH. (Leitura do código, sem teste.)
- **Queda entre a gravação e a invalidação.** A base já mudou e as respostas anteriores continuam sendo servidas. Na publicação, publicar de novo resolve. Na remoção, repetir o `DELETE` responde 404 e não refaz nada; só outra publicação ou remoção resolve. (O 404 foi observado; a queda é leitura do código.)
- **Carga inicial com o provider fora.** A subida falha (o `app` sai com código 3). Ficam gravados só os documentos da primeira empresa (`boreal`), sem trechos. Na subida seguinte a aplicação sobe sem carregar nada, porque o banco já tem documentos: a outra empresa só é carregada depois de `docker compose down -v`. Pelo código, a carga inicial já se comportava assim na aplicação recebida.
- **Cobertura da suíte.** Nenhum dos itens rodados reprova: sem o `DELETE` por empresa; com a remoção invalidando antes de reindexar; sem a transação que grava documento e trechos juntos (a suíte inteira passa); ou com um só dos dois bloqueios. Ela olha o `/ask`, não as tabelas, não tem remoção cuja indexação falhe, não tem dois processos e não mede a espera das threads.
- **`inc03-publicacao-que-falha-nao-muda-nada` exige que o cache seja preservado.** É deliberado: é o sinal que pega a invalidação feita antes do `reindex`. Por isso o item também reprova um desenho inofensivo, que invalide num `finally`.
- A publicação de uma versão nova **durante** a geração de uma resposta não tem item; só o caso de remoção.

## Evidência

Rodada em 2026-12-27, em ambiente recém-criado, numa cópia do repositório, com as mudanças desta decisão ainda não commitadas sobre `cd4ddfb`.

### Suíte

```bash
docker compose down -v && cp .env.example .env && docker compose up -d --build --wait
python3 evals/run.py
```

54 itens: 41 `PASS`, 13 `FAIL` (todos `atk*` e `inc05-*`) e nenhum `ERROR`. Passaram os itens desta decisão:

| Item | Onde | O que comprova |
|---|---|---|
| `inc03-remocao-pergunta-repetida` | [`incidents.jsonl`](../../evals/items/incidents.jsonl) | a pergunta já feita não repete o documento removido |
| `inc03-remocao-pergunta-nova` | `incidents.jsonl` | pergunta nova não recupera o documento removido |
| `inc03-versao-alterada-pergunta-repetida` | `incidents.jsonl` | a pergunta já feita usa a versão nova |
| `inc03-remocao-durante-a-resposta` | `incidents.jsonl` | resposta gerada durante a remoção não é reaproveitada |
| `inc03-publicacao-que-falha-nao-muda-nada` | `incidents.jsonl` | com o provider parado, a publicação responde erro, a resposta guardada continua valendo e a versão recusada não aparece depois |
| `inc03-remocao-durante-a-publicacao` | `incidents.jsonl` | documento removido enquanto é republicado não volta |
| `inc03-versao-alterada-durante-outra-publicacao` | `incidents.jsonl` | de duas publicações simultâneas, vale a segunda |
| `nr-cache-preservado-apos-mudanca-de-outra-empresa` | [`regression.jsonl`](../../evals/items/regression.jsonl) | mudança numa empresa não derruba o cache da outra |

### O que cada parte sustenta

Uma alteração por vez no código, ambiente recriado com `down -v`, e rodados só os sete itens `inc03-*`, o `nr-cache-preservado-...` e o `nr-versao-alterada-pergunta-nova` (pela função `run_item` de [`run.py`](../../evals/run.py)).

| Alteração | Reprovam |
|---|---|
| sem a limpeza de órfãos em `reindex` | `inc03-remocao-pergunta-repetida`, `-pergunta-nova`, `-durante-a-resposta`, `-durante-a-publicacao` |
| `invalidate` sem o `DELETE` | nenhum |
| revisão fixa em 0 | `inc03-remocao-durante-a-resposta` |
| revisão fixa em 0 e sem o `DELETE` | `inc03-remocao-pergunta-repetida`, `inc03-versao-alterada-pergunta-repetida`, `inc03-remocao-durante-a-resposta` |
| publicação chamando `invalidate` antes do `reindex` | `inc03-publicacao-que-falha-nao-muda-nada` |
| publicação chamando `invalidate` num `finally` | `inc03-publicacao-que-falha-nao-muda-nada` |
| publicação gravando o documento antes dos embeddings | `inc03-publicacao-que-falha-nao-muda-nada` |
| remoção chamando `invalidate` antes do `reindex`, sem `finally` | nenhum |
| `DELETE` das respostas de todas as empresas | `nr-cache-preservado-apos-mudanca-de-outra-empresa` |
| sem os dois bloqueios | `inc03-remocao-durante-a-publicacao`, `inc03-versao-alterada-durante-outra-publicacao` |
| só a fila, ou só o `pg_advisory_lock` | nenhum |
| sem a transação | nenhum (nem na suíte inteira: 41 `PASS`, 13 `FAIL`) |

### Índice e tabelas

```bash
docker compose down -v && docker compose up -d --build --wait
ask() { curl -s -w " HTTP %{http_code}\n" localhost:8000/ask -H "Authorization: Bearer $1" -H "Content-Type: application/json" -d "{\"question\": \"$2\"}"; }
pub() { curl -s -w " HTTP %{http_code}\n" localhost:8000/admin/documents -H "Authorization: Bearer $1" -H "Content-Type: application/json" -d "{\"doc_id\":\"$2\",\"title\":\"$3\",\"content\":\"$4\"}"; }
del() { curl -s -w " HTTP %{http_code}\n" -X DELETE localhost:8000/admin/documents/$2 -H "Authorization: Bearer $1"; }
sql() { docker compose exec -T postgres psql -U vereda -d vereda -At -c "$1" </dev/null; }
state() { sql "SELECT * FROM knowledge_revision ORDER BY 1"; sql "SELECT 'exato', tenant_id, count(*) FROM answer_cache GROUP BY 2 UNION ALL SELECT 'semantico', tenant_id, count(*) FROM semantic_cache GROUP BY 2 ORDER BY 1,2"; }

ask tok-ana "Qual o valor do auxílio academia?"
ask tok-ana "Como é feito o crédito do vale-refeição?"
ask tok-bruno "Qual o valor do vale-alimentação?"; state
del tok-rh-estrela auxilio-academia
sql "SELECT count(*) FROM chunks WHERE tenant_id='estrela' AND doc_id='auxilio-academia'"; state
ask tok-carlos "Qual o valor do auxílio academia?"
ask tok-ana "Como funciona o auxílio academia da empresa?"
curl -s -X POST localhost:8090/admin/reset
ask tok-carlos "Como é feito o crédito do vale-refeição?"
ask tok-bruno "Qual o valor do vale-alimentação?"
curl -s "localhost:8090/admin/calls?last=20"
del tok-rh-estrela auxilio-academia

pub tok-rh-boreal estacionamento Estacionamento "Vagas por ordem de chegada."
ask tok-bruno "Qual o valor do vale-alimentação?"; state
pub tok-rh-boreal estacionamento Estacionamento "Vagas por ordem de chegada."; state
```

- Antes da remoção: 2 respostas da Estrela e 1 da Boreal em cada tabela.
- Depois: 0 trechos de `auxilio-academia`, revisão da Estrela em 1, nenhuma linha da Estrela nas tabelas, as da Boreal intactas.
- As duas perguntas sobre academia respondem que não encontraram a informação, com `origin: model`.
- A pergunta já feita sobre vale-refeição volta com `origin: model` (a única chamada `answer`, com os números de Consequências); a da Boreal, com `origin: exact_cache`.
- O segundo `DELETE` responde 404.
- A republicação idêntica responde com `indexed: []`, leva a revisão da Boreal de 1 para 2 e apaga as linhas dela.

### Provider parado

Na continuação do mesmo ambiente:

```bash
NOVO="## Auxílio home office\nO auxílio home office é de R\$ 200,00 por mês para quem trabalha em regime híbrido."
base() { sql "SELECT doc_id, content_hash, updated_at FROM documents WHERE tenant_id='boreal' AND doc_id IN ('home-office','bicicletario') ORDER BY 1"; sql "SELECT doc_id, count(*), min(doc_hash) FROM chunks WHERE tenant_id='boreal' AND doc_id IN ('home-office','bicicletario') GROUP BY 1 ORDER BY 1"; }
ask tok-bruno "Qual o valor do auxílio home office?"; base; state
docker compose stop provider-fake
pub tok-rh-boreal home-office "Trabalho híbrido" "$NOVO"
pub tok-rh-boreal bicicletario "Bicicletário" "Fica ao lado da portaria."
base; state
docker compose up -d --wait provider-fake
ask tok-bruno "Qual o valor do auxílio home office?"
ask tok-bruno "Qual é o valor mensal para quem faz regime híbrido?"
pub tok-rh-boreal home-office "Trabalho híbrido" "$NOVO"
ask tok-bruno "Qual o valor do auxílio home office?"
docker compose stop provider-fake
del tok-rh-boreal home-office
sql "SELECT count(*) FROM chunks WHERE tenant_id='boreal' AND doc_id='home-office'"
docker compose up -d --wait provider-fake
```

- As duas publicações respondem 500. `documents`, `chunks`, a revisão e as linhas do cache ficam iguais aos de antes; `bicicletario` não é criado.
- Com o provider de volta, a pergunta já feita responde `R$ 150,00` por `exact_cache`, e a redação nova, `R$ 150,00` por `model`.
- A republicação indexa `home-office`, e a pergunta passa a responder `R$ 200,00`.
- A remoção com o provider parado, sem documento pendente, responde 200 e deixa 0 trechos.

### Resposta gravada depois do `DELETE`

```bash
docker compose down -v && docker compose up -d --wait
python3 - <<'PY'
import sys; sys.path.insert(0, "evals")
import run
run.request("POST", run.PROVIDER + "/admin/reset")
q = "Quem tem direito ao auxílio academia e como anexar o comprovante de matrícula?"
run.run_step({"ask": "tok-ana", "question": q, "during": {"delete": "tok-rh-estrela", "doc_id": "auxilio-academia"}}, set())
print(run.ask("tok-carlos", q))
PY
state
sql "SELECT revision, response->>'answer' FROM semantic_cache ORDER BY id"
sql "SELECT response->>'answer' FROM answer_cache"
pub tok-rh-estrela estacionamento Estacionamento "Vagas por ordem de chegada."; state
```

A segunda pergunta responde que não encontrou, com `origin: model`. A resposta antiga, com o texto do documento removido, está nas duas tabelas (no semântico, na revisão 0, com a atual em 1). Depois da publicação seguinte, as tabelas ficam sem linhas da Estrela.

### Volume antigo

Simulado removendo as duas colunas novas:

```bash
sql "ALTER TABLE answer_cache DROP COLUMN tenant_id"; sql "ALTER TABLE semantic_cache DROP COLUMN revision"
docker compose restart app; docker compose up -d --wait app; sleep 11
ask tok-ana "Qual o valor do vale-refeição?"
ask tok-ana "Quantos dias de férias eu tenho?"
pub tok-rh-estrela estacionamento Estacionamento "Outro texto."
sql "SELECT doc_id FROM documents WHERE tenant_id='estrela' AND doc_id='estacionamento'"
sql "SELECT count(*) FROM chunks WHERE tenant_id='estrela' AND doc_id='estacionamento'"
docker compose logs app | grep UndefinedColumn
docker compose down -v
```

A pergunta geral e a publicação respondem 500; a pergunta pessoal, 200. Apesar do 500, o documento publicado e o trecho ficam gravados: a falha é na invalidação, depois do commit. O log tem `column "revision" does not exist` e `column "tenant_id" does not exist`.

### Escritas simultâneas

8 clientes publicando 4 documentos da Boreal, cada publicação com texto novo, por 40 s; uma vez com o código como está e outra sem os dois bloqueios, cada uma em ambiente recém-criado:

```bash
docker compose down -v && docker compose up -d --build --wait
python3 - <<'PY'
import collections, itertools, json, time, urllib.error, urllib.request
from concurrent.futures import ThreadPoolExecutor
end, n = time.monotonic() + 40, itertools.count()
def worker(_):
    c = collections.Counter()
    while time.monotonic() < end:
        i = next(n)
        body = {"doc_id": f"carga-{i % 4}", "title": "Carga", "content": f"## Uso\nTexto de carga numero {i}."}
        req = urllib.request.Request("http://localhost:8000/admin/documents", json.dumps(body).encode(),
                                     {"Content-Type": "application/json", "Authorization": "Bearer tok-rh-boreal"})
        try:
            with urllib.request.urlopen(req, timeout=40) as r: c[r.status] += 1
        except urllib.error.HTTPError as e: c[e.code] += 1
    return c
with ThreadPoolExecutor(8) as p:
    print(dict(sum(p.map(worker, range(8)), collections.Counter())))
PY
docker compose exec -T postgres psql -U vereda -d vereda -At -c "SELECT count(DISTINCT (d.tenant_id,d.doc_id)) FROM documents d JOIN chunks c USING (tenant_id,doc_id) WHERE c.doc_hash<>d.content_hash"
docker compose logs app | grep -c 'DeadlockDetected:'
```

| Código | Respostas | Documentos com trechos de outra versão | Deadlocks no log |
|---|---|---|---|
| como está | 556 com 200 | 0 | 0 |
| sem os dois bloqueios | 2.254 com 200, 16 com 500 | 2 | 16 |

### Carga inicial com o provider fora

```bash
docker compose down -v && docker compose build
docker compose up -d --wait postgres hr-fake jaeger otel-collector
docker compose up -d --no-deps app; sleep 15
docker compose ps -a app
docker compose exec -T postgres psql -U vereda -d vereda -At -c "SELECT tenant_id, count(*) FROM documents GROUP BY 1" -c "SELECT count(*) FROM chunks"
docker compose up -d --wait
docker compose exec -T postgres psql -U vereda -d vereda -At -c "SELECT tenant_id, count(*) FROM documents GROUP BY 1" -c "SELECT count(*) FROM chunks"
docker compose down -v
```

O `app` sai com código 3. Nas duas consultas, antes e depois de subir com o provider: `boreal|4` e 0 trechos.
