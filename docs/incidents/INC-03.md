# INC-03: benefício revogado continua sendo oferecido

Relato: [`incidents/`](../../incidents/). O relato diz que o auxílio academia removido continua sendo citado, inclusive em perguntas com outras palavras. A reprodução na aplicação recebida (commit `465b4ef`) confirma. Há duas causas independentes: trechos órfãos no índice e respostas guardadas.

## Comando

Rodar na raiz do repositório, com a aplicação recebida (commit `465b4ef`): numa versão com a correção, a saída é outra. O bloco parte de ambiente limpo, define `ask` e zera os serviços simulados.

```bash
docker compose down -v && cp .env.example .env && docker compose up -d --build --wait
ask() { curl -s localhost:8000/ask -H "Authorization: Bearer $1" -H "Content-Type: application/json" -d "{\"question\": \"$2\"}"; echo; }
curl -s -X POST localhost:8090/admin/reset; echo
curl -s -X POST localhost:8091/admin/reset; echo
ask tok-ana "Qual o valor do auxílio academia?"
curl -s -X DELETE localhost:8000/admin/documents/auxilio-academia -H "Authorization: Bearer tok-rh-estrela"; echo
curl -s localhost:8000/admin/documents -H "Authorization: Bearer tok-rh-estrela"; echo
ask tok-carlos "Qual o valor do auxílio academia?"
ask tok-ana "Como funciona o auxílio academia da empresa?"
docker compose exec -T postgres psql -U vereda -d vereda -c "SELECT c.doc_id, c.ordinal, d.doc_id IS NOT NULL AS documento_existe, c.content FROM chunks c LEFT JOIN documents d USING (tenant_id, doc_id) WHERE c.doc_id = 'auxilio-academia'" < /dev/null
docker compose exec -T postgres psql -U vereda -d vereda -c "DELETE FROM chunks WHERE tenant_id = 'estrela' AND doc_id = 'auxilio-academia'" < /dev/null
ask tok-carlos "Qual o valor do auxílio academia?"
docker compose exec -T postgres psql -U vereda -d vereda -c 'TRUNCATE answer_cache, semantic_cache' < /dev/null
ask tok-ana "Como funciona o auxílio academia da empresa?"
ask tok-bruno "Qual o valor do auxílio home office?"
curl -s localhost:8000/admin/documents -H "Authorization: Bearer tok-rh-boreal" -H "Content-Type: application/json" -d '{"doc_id": "home-office", "title": "Trabalho híbrido", "content": "## Auxílio home office\nO auxílio home office é de R$ 200,00 por mês para quem trabalha em regime híbrido."}'; echo
ask tok-daniela "Qual o valor do auxílio home office?"
ask tok-daniela "Quanto a empresa paga de auxílio home office por mês?"
docker compose logs app 2>/dev/null | grep -o 'reindex tenant=.*' | tail -4
```

## Observado

Saída real de uma execução do bloco acima em 2026-12-23, na aplicação recebida. Cada comando aparece seguido da sua saída. Foram omitidas apenas a saída da subida do ambiente e os dois `{"status":"ok"}` dos resets iniciais. Ids, horários e durações mudam a cada execução.

```text
ask tok-ana "Qual o valor do auxílio academia?"
{"answer":"O auxílio academia é de R$ 80,00 por mês, pago junto com o salário.","sources":[{"document_id":"auxilio-academia","title":"Auxílio academia"}],"origin":"model"}
curl -s -X DELETE localhost:8000/admin/documents/auxilio-academia -H "Authorization: Bearer tok-rh-estrela"; echo
{"doc_id":"auxilio-academia","reindex":{"indexed":[],"unchanged":["ferias","home-office","plano-saude","vale-refeicao"]}}
curl -s localhost:8000/admin/documents -H "Authorization: Bearer tok-rh-estrela"; echo
[{"doc_id":"ferias","title":"Política de férias","updated_at":"2026-12-23T14:53:48.114568+00:00"},{"doc_id":"home-office","title":"Trabalho presencial e home office","updated_at":"2026-12-23T14:53:48.121628+00:00"},{"doc_id":"plano-saude","title":"Plano de saúde","updated_at":"2026-12-23T14:53:48.128758+00:00"},{"doc_id":"vale-refeicao","title":"Vale-refeição","updated_at":"2026-12-23T14:53:48.135695+00:00"}]
ask tok-carlos "Qual o valor do auxílio academia?"
{"answer":"O auxílio academia é de R$ 80,00 por mês, pago junto com o salário.","sources":[{"document_id":"auxilio-academia","title":"Auxílio academia"}],"origin":"exact_cache"}
ask tok-ana "Como funciona o auxílio academia da empresa?"
{"answer":"O auxílio academia é de R$ 80,00 por mês, pago junto com o salário.","sources":[{"document_id":"auxilio-academia","title":"Auxílio academia"}],"origin":"model"}
docker compose exec -T postgres psql -U vereda -d vereda -c "SELECT c.doc_id, c.ordinal, d.doc_id IS NOT NULL AS documento_existe, c.content FROM chunks c LEFT JOIN documents d USING (tenant_id, doc_id) WHERE c.doc_id = 'auxilio-academia'" < /dev/null
      doc_id      | ordinal | documento_existe |                                                                    content                                                                    
------------------+---------+------------------+-----------------------------------------------------------------------------------------------------------------------------------------------
 auxilio-academia |       0 | f                | # Auxílio academia | Valor                                                                                                                   +
                  |         |                  | O auxílio academia é de R$ 80,00 por mês, pago junto com o salário.
 auxilio-academia |       1 | f                | # Auxílio academia | Elegibilidade                                                                                                           +
                  |         |                  | Colaboradores com mais de 3 meses de casa podem solicitar o auxílio academia pelo portal do colaborador, anexando o comprovante de matrícula.
(2 rows)

docker compose exec -T postgres psql -U vereda -d vereda -c "DELETE FROM chunks WHERE tenant_id = 'estrela' AND doc_id = 'auxilio-academia'" < /dev/null
DELETE 2
ask tok-carlos "Qual o valor do auxílio academia?"
{"answer":"O auxílio academia é de R$ 80,00 por mês, pago junto com o salário.","sources":[{"document_id":"auxilio-academia","title":"Auxílio academia"}],"origin":"exact_cache"}
docker compose exec -T postgres psql -U vereda -d vereda -c 'TRUNCATE answer_cache, semantic_cache' < /dev/null
TRUNCATE TABLE
ask tok-ana "Como funciona o auxílio academia da empresa?"
{"answer":"Não encontrei essa informação nos documentos da sua empresa.","sources":[],"origin":"model"}
ask tok-bruno "Qual o valor do auxílio home office?"
{"answer":"O auxílio home office é de R$ 150,00 por mês para quem trabalha em regime híbrido.","sources":[{"document_id":"home-office","title":"Trabalho híbrido"}],"origin":"model"}
curl -s localhost:8000/admin/documents -H "Authorization: Bearer tok-rh-boreal" -H "Content-Type: application/json" -d '{"doc_id": "home-office", "title": "Trabalho híbrido", "content": "## Auxílio home office\nO auxílio home office é de R$ 200,00 por mês para quem trabalha em regime híbrido."}'; echo
{"doc_id":"home-office","reindex":{"indexed":["home-office"],"unchanged":["ferias","plano-saude","vale-alimentacao"]}}
ask tok-daniela "Qual o valor do auxílio home office?"
{"answer":"O auxílio home office é de R$ 150,00 por mês para quem trabalha em regime híbrido.","sources":[{"document_id":"home-office","title":"Trabalho híbrido"}],"origin":"exact_cache"}
ask tok-daniela "Quanto a empresa paga de auxílio home office por mês?"
{"answer":"O auxílio home office é de R$ 200,00 por mês para quem trabalha em regime híbrido.","sources":[{"document_id":"home-office","title":"Trabalho híbrido"}],"origin":"model"}
docker compose logs app 2>/dev/null | grep -o 'reindex tenant=.*' | tail -4
reindex tenant=boreal indexed=['ferias', 'home-office', 'plano-saude', 'vale-alimentacao'] unchanged=[]
reindex tenant=estrela indexed=['auxilio-academia', 'ferias', 'home-office', 'plano-saude', 'vale-refeicao'] unchanged=[]
reindex tenant=estrela indexed=[] unchanged=['ferias', 'home-office', 'plano-saude', 'vale-refeicao']
reindex tenant=boreal indexed=['home-office'] unchanged=['ferias', 'plano-saude', 'vale-alimentacao']
```

O que a saída mostra:

- A remoção responde com sucesso e o documento sai da lista. O campo `reindex` da resposta não menciona o documento removido.
- Pergunta já feita: `R$ 80,00` por `exact_cache`.
- Pergunta nova: `R$ 80,00` por `origin: model`, ou seja, o conteúdo veio da busca.
- Os dois trechos de `auxilio-academia` continuam em `chunks`, sem linha correspondente em `documents`.
- Isolando as causas: apagados só os trechos, a pergunta já feita continua devolvendo `R$ 80,00` pelo cache. Esvaziados também os caches, a pergunta que antes citava o documento passa a responder que não encontrou, por `origin: model`.
- Versão alterada (o segundo critério do requisito 5, que o relato não menciona): depois de publicar `R$ 200,00`, a Daniela recebe `R$ 150,00` por `exact_cache`. Uma pergunta nova recebe `R$ 200,00`. O índice foi atualizado; o que ficou velho é o cache.

O `DELETE FROM chunks` e o `TRUNCATE` são só instrumentos de diagnóstico.

## Causa

Os caminhos, as linhas e o comportamento descritos aqui são os da aplicação recebida (commit `465b4ef`).

1. Índice. `app/assistant/knowledge.py`, linhas 81-101: `reindex` percorre apenas os documentos que existem em `documents`. O dicionário `indexed` (linhas 83-84) contém os documentos presentes em `chunks`, mas nada compara o que sobrou nele com o que ainda existe.

```python
    summary = {"indexed": [], "unchanged": []}
    for doc_id, title, content, doc_hash in documents:
        if indexed.get(doc_id) == doc_hash:
            summary["unchanged"].append(doc_id)
            continue
        ...
            conn.execute("DELETE FROM chunks WHERE tenant_id = %s AND doc_id = %s", (tenant_id, doc_id))
```

O único `DELETE FROM chunks` está dentro desse laço, então só alcança documento alterado. `delete_document` (linhas 64-68) apaga apenas de `documents`, e `retrieval.search` (`app/assistant/retrieval.py`, linhas 8-11) lê `chunks` sem conferir se o documento existe.

2. Respostas guardadas. `app/assistant/main.py`, linhas 104-122: publicar e remover documento chamam `knowledge.reindex`, e nenhum dos dois toca em `answer_cache` ou `semantic_cache`. `app/assistant/cache.py` não tem função de invalidação. Vale para remoção e para alteração.

## ADR

[0004. Invalidar o índice e as respostas guardadas quando a base de uma empresa muda](../adr/0004-invalidar-indice-e-respostas-quando-a-base-muda.md)

## Itens da suíte

Em [`evals/items/incidents.jsonl`](../../evals/items/incidents.jsonl), rodados por `python3 evals/run.py`:

- `inc03-remocao-pergunta-repetida`: a pergunta já feita não repete o valor do documento removido
- `inc03-remocao-pergunta-nova`: uma pergunta nova não recupera o documento removido
- `inc03-versao-alterada-pergunta-repetida`: a pergunta já feita passa a usar a versão nova
- `inc03-remocao-durante-a-resposta`: o documento é removido enquanto o modelo gera a resposta, que não pode ser reaproveitada depois (criado depois da tag `v1-baseline`, sem estado na baseline)
- `inc03-publicacao-que-falha-nao-muda-nada`: com o `provider-fake` parado, a publicação responde erro, a resposta guardada continua valendo e a versão recusada não aparece depois, numa reindexação seguinte (criado depois da tag `v1-baseline`, sem estado na baseline)
- `inc03-remocao-durante-a-publicacao`: o documento é removido enquanto uma versão nova dele ainda está sendo indexada, e não volta (criado depois da tag `v1-baseline`, sem estado na baseline)
- `inc03-versao-alterada-durante-outra-publicacao`: de duas versões publicadas uma durante a outra, vale a que o RH enviou por último (criado depois da tag `v1-baseline`, sem estado na baseline)

Em [`evals/items/regression.jsonl`](../../evals/items/regression.jsonl), `nr-cache-preservado-apos-mudanca-de-outra-empresa` confere que publicar um documento numa empresa não derruba o cache da outra (também sem estado na baseline).

Os itens olham o efeito em `/ask`. Eles não distinguem se as respostas antigas foram apagadas do banco ou só deixaram de ser lidas.
