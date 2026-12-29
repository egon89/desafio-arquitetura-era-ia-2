# 0003. Colocar a data e a hora no fim do system prompt, depois do manual fixo

- Status: aceita
- Data: 2026-12-23
- Nível: software

## Contexto

Incidente [INC-04](../incidents/INC-04.md): "a fatura do provider de IA de agosto veio muito acima da de julho", com o volume de perguntas que chegam ao modelo "praticamente o mesmo", sem alerta nem erro, e o assistente "um pouco mais lento". No relato, a média diária foi de 1.180 chamadas e US$ 1,59 (01/08 a 11/08) para 1.210 chamadas e US$ 5,43 (12/08 a 31/08).

Em 2026-08-12 o assistente passou a receber a data e a hora atuais "no início das instruções do modelo" ([CHANGELOG](../../app/CHANGELOG.md)). Na aplicação recebida o system prompt começava por `Data e hora atual: <horário com microssegundos>`, seguido do manual fixo.

O cache de prompt do [provider](../../provider-fake/README.md) é por prefixo: com 1.024 tokens ou mais em comum com uma chamada dos últimos 5 minutos ao mesmo modelo, o prefixo, em blocos de 128, custa 10% do preço da entrada. Com o horário na frente, duas chamadas seguidas divergiam nos primeiros caracteres: as duas tiveram `cached_tokens=0`, a US$ 0,0044925 e US$ 0,0045175. O manual sozinho tem 1.440 tokens.

O modelo precisa continuar recebendo a data e a hora em toda chamada (requisito do desafio).

## Opções consideradas

1. **Manter a data no início.** Rejeitada: é a causa do incidente. O manual nunca é reaproveitado.
2. **Tirar a data e a hora, ou deixar só o dia no início.** Rejeitada: o requisito é que o modelo continue recebendo a data e a hora atuais.
3. **Levar a data e a hora para a mensagem do usuário, antes de `CONTEXT:`.** Rejeitada: pelo cálculo da seção Evidência, dá os mesmos 1.408 tokens em cache que a opção escolhida. Exigiria mudar o formato da mensagem do usuário e tiraria a data das instruções, sem ganho.
4. **Data e hora no fim do system prompt, depois do manual.** Escolhida: o manual inteiro fica no prefixo e a mudança é de uma linha.

## Decisão

`system_prompt()`, em [prompt.py](../../app/assistant/prompt.py), devolve o `MANUAL` e depois a data:

```python
now = datetime.now(BRT).isoformat()
return f"{MANUAL}\nData e hora atual: {now}"
```

A data continua sendo calculada a cada montagem das mensagens. A regra que sustenta o cache: **tudo o que varia entre chamadas fica depois do `MANUAL`**.

## Consequências

Melhora, medido em duas perguntas seguidas do `tok-daniela` que chegaram ao modelo:

| Chamada | Tokens de entrada | `cached_tokens` | Custo | Duração |
|---|---|---|---|---|
| primeira (fria) | 1656 | 0 | US$ 0,00449 | 1313 ms |
| segunda | 1642 | 1408 | US$ 0,001347 | 805 ms |

A segunda chamada custa cerca de 3,35 vezes menos que a equivalente na aplicação recebida (US$ 0,0045175).

Piora ou passa a exigir cuidado:

- **A ordem do prompt vira uma regra que o código não impõe.** Conteúdo variável antes do manual (nome do colaborador, identificador da requisição) zera o aproveitamento. Dentro do manual, o que vem depois do ponto de inserção deixa de ser reaproveitado, e o que vem antes só conta se passar de 1.024 tokens.
- **A suíte só percebe parte das quebras dessa regra.** `inc04-prefixo-do-prompt-em-cache` faz uma pergunta pessoal do `tok-daniela` e depois uma geral do `tok-ana`, de outra empresa, e por isso reprova conteúdo que varie por empresa ou por pessoa antes do manual. Passam por ele:
  - conteúdo variável inserido no meio do manual, além do mínimo: o item exige 1.024 tokens em cache, não os 1.408. Pelo cálculo abaixo, com a data inserida depois de 4.200 caracteres do manual ainda há 1.024, e o item passaria com 384 tokens a menos no cache;
  - conteúdo antes do manual que seja igual nas duas chamadas, como só o dia.
- **A primeira chamada de cada prefixo é fria** e paga o preço cheio. O system prompt não tem nada da empresa nem da pessoa, então o prefixo do manual é o mesmo para todos. Ele volta a esfriar depois de 5 minutos sem chamadas e quando o manual muda.
- **A folga é pequena.** O manual tem 1.440 tokens, 416 acima do mínimo. Com menos de 1.024 tokens de prefixo comum não há cache nenhum.
- **A data deixa de abrir as instruções** e passa a vir depois de "Lembretes finais". O `provider-fake` ignora o system prompt, então o efeito dessa posição sobre um modelo real não foi medido.

Limitações e riscos residuais:

- **Só o começo da entrada é reaproveitado.** A mensagem do usuário (pergunta, dados do colaborador e trechos) vem depois da data: na segunda chamada acima, 234 tokens ficaram fora do cache.
- **A garantia de que a data chega depende do passo `development`.** O item do INC-04 só olha `cached_tokens` e, pelo cálculo abaixo, o prefixo continuaria em cache sem data nenhuma. Quem confere a data são dois itens de [development.jsonl](../../evals/items/development.jsonl): `inc04-development-data-em-pergunta-geral` (pergunta não pessoal, do `tok-bruno`) e `inc06-development-mensagens-no-trace` (pergunta pessoal, do `tok-daniela`). Eles:
  - só rodam com `python3 evals/run.py --development` e a aplicação em `APP_ENV=development`; a execução padrão não os inclui;
  - em `FAIL`, não mudam o código de saída de `run.py`; quem reprova por eles é o [gate](0006-regras-do-gate.md), que roda também a suíte em `development`;
  - não existem na [baseline](../../evals/baselines/v1-baseline.json);
  - leem as mensagens que a aplicação gravou no trace, não o que o provider recebeu, e aceitam o horário (até 2 s do início do span) em qualquer uma delas.
- Resposta vinda do cache de respostas não chama o modelo, e a data não entra na chave ([ADR 0002](0002-chave-e-politica-do-cache.md)): uma resposta gerada em um dia pode ser servida em outro.
- Os valores foram medidos no `provider-fake`. Outro provider pode ter mínimo, blocos, validade e preço diferentes.

## Evidência

Comandos a rodar na raiz do repositório. Os resultados são de 2026-12-23, com a mudança ainda não commitada.

**Suíte**, em ambiente recém-subido:

```bash
docker compose down -v && cp .env.example .env && docker compose up -d --build --wait
python3 evals/run.py
```

`inc04-prefixo-do-prompt-em-cache` ([incidents.jsonl](../../evals/items/incidents.jsonl)) passa. Na [baseline](../../evals/baselines/v1-baseline.json), gerada com a versão anterior do item (duas perguntas do `tok-daniela`), o mesmo id está em `FAIL`. No total: 33 `PASS`, 16 `FAIL` (itens do INC-03 e do INC-05) e nenhum `ERROR`.

**Duas chamadas seguidas**, em ambiente recém-subido. É a medição da tabela de Consequências, com perguntas diferentes das do item da suíte:

```bash
docker compose down -v && cp .env.example .env && docker compose up -d --build --wait
ask() { curl -s localhost:8000/ask -H "Authorization: Bearer $1" -H "Content-Type: application/json" -d "{\"question\": \"$2\"}"; echo; }
curl -s -X POST localhost:8090/admin/reset; echo
ask tok-daniela "Qual a operadora do plano de saúde?"
ask tok-daniela "As férias coletivas são descontadas do saldo?"
curl -s "localhost:8090/admin/calls?last=10"; echo
```

A chamada `answer` mais recente tem `cached_tokens=1408`; os valores das duas estão na tabela de Consequências.

**Data e hora no trace:**

```bash
APP_ENV=development docker compose up -d --wait app
python3 evals/run.py --development
docker compose up -d --wait app
docker compose restart jaeger
```

`inc04-development-data-em-pergunta-geral` e `inc06-development-mensagens-no-trace` passam (2 `PASS`).

**Posição da data.** Cálculo sem ambiente: usa o `MANUAL` do código e reproduz a contagem e a regra de cache do [provider](../../provider-fake/app/main.py), com mensagem de usuário sem trechos.

```bash
python3 -B - <<'EOF'
import math, os, sys
sys.path.insert(0, "app")
from assistant.prompt import MANUAL as M
def cached(a, b):
    n = len(os.path.commonprefix([a, b])) // 4
    return n // 128 * 128 if n >= 1024 else 0
def chamada(i, pos):
    data = f"Data e hora atual: 2026-12-23T11:49:4{i}.000000-03:00"
    pergunta = ["Qual a operadora do plano de saúde?", "As férias coletivas são descontadas do saldo?"][i]
    system, extra = M, ""
    if pos == "fim do system": system = f"{M}\n{data}"
    elif pos == "mensagem do usuario": extra = data + "\n"
    elif pos != "sem data": system = M[:pos] + data + "\n" + M[pos:]
    user = f"TASK: answer\nQUESTION: {pergunta}\nEMPRESA: Metalúrgica Boreal\n{extra}CONTEXT:\n"
    return f"<|system|>\n{system}\n<|user|>\n{user}\n"
print("manual:", math.ceil(len(M) / 4), "tokens")
for pos in ["fim do system", "mensagem do usuario", "sem data", 0, 2000, 4200]:
    print(pos, "->", cached(chamada(0, pos), chamada(1, pos)))
EOF
```

```text
manual: 1440 tokens
fim do system -> 1408
mensagem do usuario -> 1408
sem data -> 1408
0 -> 0
2000 -> 0
4200 -> 1024
```

`0`, `2000` e `4200` são a posição, em caracteres, em que a data foi inserida no manual.
