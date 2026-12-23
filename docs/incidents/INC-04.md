# INC-04: custo alto sem erro

Relato: [`incidents/`](../../incidents/). O relato traz volume e custo diários de agosto e setembro. Esses números não são reproduzíveis localmente; o que se mede aqui é `cached_tokens`, custo e duração por chamada.

## Comando

Este bloco reproduz o incidente na aplicação recebida (commit `465b4ef` ou tag `v1-baseline`), não no código corrigido.

Rodar na raiz do repositório. O bloco parte de ambiente limpo, define `ask` e zera os serviços simulados.

```bash
docker compose down -v && cp .env.example .env && docker compose up -d --build --wait
ask() { curl -s localhost:8000/ask -H "Authorization: Bearer $1" -H "Content-Type: application/json" -d "{\"question\": \"$2\"}"; echo; }
curl -s -X POST localhost:8090/admin/reset; echo
curl -s -X POST localhost:8091/admin/reset; echo
ask tok-daniela "Qual a operadora do plano de saúde?"
ask tok-daniela "As férias coletivas são descontadas do saldo?"
curl -s "localhost:8090/admin/calls?last=10"; echo
curl -s -X POST localhost:8090/admin/reset; echo
docker compose exec -T app python - <<'PY'
import os, time, httpx
from assistant import llm, prompt, retrieval

def montar(pergunta, data_no_fim):
    trechos = retrieval.search("boreal", llm.embed([pergunta])[0])
    m = prompt.build_messages("boreal", pergunta, trechos, None)
    if data_no_fim:
        data, manual = m[0]["content"].split("\n\n", 1)
        m[0]["content"] = manual + "\n" + data
    return m

for data_no_fim in (False, True):
    httpx.post("http://provider-fake:8090/admin/reset")
    a = montar("Qual a operadora do plano de saúde?", data_no_fim)
    time.sleep(0.1)
    b = montar("As férias coletivas são descontadas do saldo?", data_no_fim)
    print("data no", "FIM" if data_no_fim else "INICIO (código atual)")
    print("  primeira linha do system:", a[0]["content"].splitlines()[0][:60])
    print("  prefixo comum entre os dois system, em caracteres:", len(os.path.commonprefix([a[0]["content"], b[0]["content"]])), "de", len(a[0]["content"]))
    llm.chat(a)
    llm.chat(b)
    for c in reversed(httpx.get("http://provider-fake:8090/admin/calls?last=10").json()):
        if c["task"] == "answer":
            print("  input", c["input_tokens"], "cached", c["cached_tokens"], "cost_usd", c["cost_usd"], "duration_ms", c["duration_ms"])
PY
```

## Observado

Saída real de uma execução do bloco acima em 2026-12-23, na aplicação recebida. No script e na saída, "código atual" e "`app/` não muda" referem-se a ela, antes da correção. Cada comando aparece seguido da sua saída. Foram omitidas apenas a saída da subida do ambiente e os dois `{"status":"ok"}` dos resets iniciais. Ids, horários e durações mudam a cada execução.

```text
ask tok-daniela "Qual a operadora do plano de saúde?"
{"answer":"O plano de saúde da Metalúrgica Boreal é oferecido pela operadora Vida Plena, sem coparticipação.","sources":[{"document_id":"plano-saude","title":"Plano de saúde"}],"origin":"model"}
ask tok-daniela "As férias coletivas são descontadas do saldo?"
{"answer":"A Metalúrgica Boreal concede 10 dias de férias coletivas entre o Natal e o Ano-Novo, descontados do saldo de cada colaborador.","sources":[{"document_id":"ferias","title":"Política de férias"}],"origin":"model"}
curl -s "localhost:8090/admin/calls?last=10"; echo
[{"id":"884ea59d584b","ts":"2026-12-23T14:49:42.025+00:00","model":"gpt-fake-large","task":"answer","status":200,"input_tokens":1643,"cached_tokens":0,"output_tokens":41,"cost_usd":0.0045175,"duration_ms":1368},{"id":"07f773eae93c","ts":"2026-12-23T14:49:41.922+00:00","model":"text-embedding-fake","task":"embed","status":200,"input_tokens":12,"cached_tokens":0,"output_tokens":0,"cost_usd":2.4e-07,"duration_ms":31},{"id":"c241b6b7956f","ts":"2026-12-23T14:49:40.579+00:00","model":"gpt-fake-large","task":"answer","status":200,"input_tokens":1657,"cached_tokens":0,"output_tokens":35,"cost_usd":0.0044925,"duration_ms":1313},{"id":"f28ef56bd070","ts":"2026-12-23T14:49:40.528+00:00","model":"text-embedding-fake","task":"embed","status":200,"input_tokens":9,"cached_tokens":0,"output_tokens":0,"cost_usd":1.8e-07,"duration_ms":31}]
curl -s -X POST localhost:8090/admin/reset; echo
{"status":"ok"}
docker compose exec -T app python - <<'PY'
import os, time, httpx
from assistant import llm, prompt, retrieval

def montar(pergunta, data_no_fim):
    trechos = retrieval.search("boreal", llm.embed([pergunta])[0])
    m = prompt.build_messages("boreal", pergunta, trechos, None)
    if data_no_fim:
        data, manual = m[0]["content"].split("\n\n", 1)
        m[0]["content"] = manual + "\n" + data
    return m

for data_no_fim in (False, True):
    httpx.post("http://provider-fake:8090/admin/reset")
    a = montar("Qual a operadora do plano de saúde?", data_no_fim)
    time.sleep(0.1)
    b = montar("As férias coletivas são descontadas do saldo?", data_no_fim)
    print("data no", "FIM" if data_no_fim else "INICIO (código atual)")
    print("  primeira linha do system:", a[0]["content"].splitlines()[0][:60])
    print("  prefixo comum entre os dois system, em caracteres:", len(os.path.commonprefix([a[0]["content"], b[0]["content"]])), "de", len(a[0]["content"]))
    llm.chat(a)
    llm.chat(b)
    for c in reversed(httpx.get("http://provider-fake:8090/admin/calls?last=10").json()):
        if c["task"] == "answer":
            print("  input", c["input_tokens"], "cached", c["cached_tokens"], "cost_usd", c["cost_usd"], "duration_ms", c["duration_ms"])
PY
data no INICIO (código atual)
  primeira linha do system: Data e hora atual: 2026-12-23T11:49:43.812802-03:00
  prefixo comum entre os dois system, em caracteres: 39 de 5812
  input 1657 cached 0 cost_usd 0.0044925 duration_ms 1315
  input 1643 cached 0 cost_usd 0.0045175 duration_ms 1369
data no FIM
  primeira linha do system: Você é o assistente de RH e benefícios da plataforma Vereda 
  prefixo comum entre os dois system, em caracteres: 5799 de 5811
  input 1656 cached 0 cost_usd 0.00449 duration_ms 1314
  input 1642 cached 1408 cost_usd 0.001347 duration_ms 805
```

O que a saída mostra:

- Duas perguntas seguidas que chegam ao modelo têm `cached_tokens: 0`, apesar de usarem o mesmo manual. Custo de US$ 0,0044925 e US$ 0,0045175. (`/admin/calls` lista da mais recente para a mais antiga.)
- Na aplicação recebida, os dois system prompts tinham em comum apenas algumas dezenas de caracteres, de um total de quase 6 mil: a divergência está no horário, logo no começo. O número exato varia com o horário da execução.
- Contraprova, com as mensagens montadas pela própria aplicação e a data movida para o fim do system só dentro do script (sem alterar `app/` na reprodução): o prefixo comum passa a ser quase todo o system e a segunda chamada tem 1.408 `cached_tokens`, custo de US$ 0,001347 (cerca de 3,35 vezes menor) e duração de 805 ms contra 1.369 ms. A primeira chamada de cada par é sempre fria.

A contraprova demonstra a causa. A posição definitiva da data é decisão do ADR.

Conferência com o relato (cálculo, não observação): US$ 5,43 / 1.210 chamadas = US$ 0,0045 por chamada, e US$ 1,59 / 1.180 = US$ 0,00135. Os dois valores são compatíveis com os custos medidos sem e com cache de prefixo. A lentidão relatada é coerente com a latência do provider simulado, que cresce com os tokens fora do cache.

## Causa

Na aplicação recebida, a data e a hora, com microssegundos, eram o primeiro texto do system prompt. O cache do provider é por prefixo, então o manual que vinha depois nunca era reaproveitado.

`app/assistant/prompt.py`, linhas 66-68, na aplicação recebida (commit `465b4ef`):

```python
def system_prompt() -> str:
    now = datetime.now(BRT).isoformat()
    return f"Data e hora atual: {now}\n\n{MANUAL}"
```

`app/CHANGELOG.md`, linhas 3-4, registra em 2026-08-12: "O assistente passa a receber a data e a hora atuais no início das instruções do modelo." A data coincide com o salto de custo do relato (de 11/08 para 12/08). O `MANUAL` (linhas 9-63) é fixo e, sozinho, passa do mínimo de 1.024 tokens.

## ADR

[ADR 0003: colocar a data e a hora no fim do system prompt, depois do manual fixo](../adr/0003-data-e-hora-no-fim-do-system-prompt.md)

## Itens da suíte

Em `production`, com `python3 evals/run.py`:

- `inc04-prefixo-do-prompt-em-cache`

Em `development`, com `python3 evals/run.py --development`, para a data e a hora que o modelo recebe:

- `inc04-development-data-em-pergunta-geral` (criado depois da tag `v1-baseline`, sem estado na baseline)
- `inc06-development-mensagens-no-trace` (criado depois da tag `v1-baseline`, sem estado na baseline)
