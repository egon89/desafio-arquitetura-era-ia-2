# 0006. Comparar o gate item a item com a baseline e reprovar o que não for avaliado

- Status: aceita
- Data: 2026-12-28
- Nível: solução

O nível é solução porque o gate cruza componentes deste sistema: a suíte, a baseline, o compose (app, borda, serviços simulados e Jaeger) e o workflow do GitHub Actions.

## Contexto

- Nenhum dos seis incidentes derrubou o sistema: todos responderam `200` ([`docs/incidents/`](../incidents/)). Status HTTP e healthcheck não os enxergam.
- [`run.py`](../../evals/run.py) sai com `0` mesmo havendo `FAIL`. Só sai com `2` quando há `ERROR`. Sozinho, ele não serve de gate.
- A [baseline](../../evals/baselines/v1-baseline.json), gerada contra a aplicação recebida, tem 47 itens: 19 `PASS` e 28 `FAIL`. A suíte tem hoje 152 itens, portanto 105 não têm estado na baseline.
- Dois itens ([`development.jsonl`](../../evals/items/development.jsonl)) só valem com o app em `APP_ENV=development`, enquanto os `inc06-*` de [`telemetry.jsonl`](../../evals/items/telemetry.jsonl) supõem `production`. Uma única passada da suíte não cobre os dois.
- O requisito 7 do desafio pede um único comando, comparação item a item com a baseline, reprovação quando o avaliador não executa e baseline não regenerada na `main`.

## Opções consideradas

Critério de reprovação:

1. **Limiar sobre a média de acertos.** Rejeitada: não diz o que piorou, e um item crítico pode quebrar enquanto a média sobe. Com 152 itens, um vazamento entre empresas pesaria menos de 1%.
2. **Comparação pareada, item a item.** Escolhida.
3. **Só a comparação pareada, sem regra por marca.** Rejeitada: os itens de incidente e os ataques falham na baseline, e continuar falhando não seria regressão.

Itens de development:

1. **Deixar como passo manual.** Rejeitada: a captura em development ficaria fora do veredito e do CI.
2. **Um segundo comando de gate.** Rejeitada: o requisito pede um comando único.
3. **O gate trocar o `APP_ENV` do app, rodar o passo e voltar.** Escolhida.

Ambiente fora do ar:

1. **O gate subir ou recriar o ambiente antes de avaliar.** Rejeitada: recriar o app esconderia o defeito, e um app parado precisa reprovar.
2. **Conferir os serviços e reprovar sem consertar.** Escolhida.

## Decisão

O gate é [`evals/gate.py`](../../evals/gate.py), só com biblioteca padrão. Com o ambiente recém-subido, na raiz do repositório:

```bash
python3 evals/gate.py
```

Sai com `0` quando aprova e `1` quando reprova.

**Ponto de partida.** O app precisa estar em `APP_ENV=production`, o padrão do compose. O gate não muda o ambiente antes da suíte principal: partindo de `development`, os itens `inc06-*` de conteúdo no trace reprovam.

**Execução.**

1. Confere app (pela borda), `provider-fake`, `hr-fake` e Jaeger, tentando por 30 s cada um (a última requisição pode levar a espera a cerca de 70 s). Se um não responder, a suíte não roda e todos os itens ficam em `ERROR`.
2. Roda a suíte principal no `APP_ENV` que o app já tem.
3. Recria só o app em `development` (`--no-deps`), roda `run.py --development`, devolve o `APP_ENV` anterior e, se ele não era `development`, reinicia o Jaeger para descartar os traces com conteúdo.

**Logs do app.** Recriar o contêiner apaga os logs. Antes de cada recriação o gate os copia para `app-production.log` e `app-development.log`, na pasta do relatório. Se a cópia falhar, só avisa.

**Interrupção.** `SIGINT` e `SIGTERM` durante a avaliação cortam a suíte em andamento, restauram o `APP_ENV` anterior e reprovam. Um sinal que chega depois de concluída a avaliação não muda o veredito. Os comandos `docker` do gate rodam em sessão própria e terminam mesmo com um segundo sinal. Uma falha ao escrever na tela, como o pipe de um `| tee` morto pelo Ctrl-C, não interrompe a restauração.

**Regras por item.**

| Situação | Efeito |
|---|---|
| passava na baseline e agora é `FAIL` | reprova |
| item de incidente ou ataque em `FAIL`, qualquer que seja a baseline | reprova |
| `ERROR` | reprova |
| item novo (fora da baseline) sem `PASS` | reprova |
| está na baseline e saiu da suíte | reprova |
| já era `FAIL` na baseline e não tem marca de incidente ou ataque | não reprova |

A marca de incidente ou ataque vale se estiver na suíte ou na baseline: tirá-la de um item que está na baseline não o isenta.

**Avaliador quebrado nunca aprova.** Também reprovam: relatório ausente, ilegível, com status desconhecido ou com ids repetidos ou estranhos à suíte; item sem resultado; suíte com código de saída diferente do que o relatório indica ou que passe de 20 minutos; ids repetidos na suíte; baseline ausente, ilegível, vazia ou com `ERROR`; falha ao ler, trocar ou devolver o `APP_ENV` ou ao reiniciar o Jaeger; execução interrompida por sinal; e qualquer exceção do próprio gate. Sem nenhum item avaliado, o veredito é reprovado.

**Saída.** Cada item aparece com o estado na baseline e o atual, os reprovados por último e com o motivo. O relatório fica em `evals/reports/gate-<data>/gate.json`, gravado antes de o resultado ser impresso.

**Baseline.** O gate só a lê, não a regenera.

**CI.** [`gate.yml`](../../.github/workflows/gate.yml) sobe o ambiente e roda o mesmo comando em `push` e `pull_request`, e publica o relatório como artefato. As execuções no GitHub estão na Evidência.

## Consequências

O que fica melhor:

- o veredito diz quais itens reprovaram, por quê e como estavam na baseline;
- quem acrescenta um item precisa entregá-lo passando;
- o passo em development entra no mesmo comando e no CI.

O que fica pior:

- **Não há tolerância.** Um item instável ou um serviço lento reprova a execução inteira.
- **O gate mexe no ambiente.** Recria o app e, partindo de fora de `development`, reinicia o Jaeger: os traces da execução se perdem, inclusive os que ajudariam a investigar uma reprovação.
- Se a volta ao `APP_ENV` anterior falhar, o gate reprova, mas o app pode ficar em `development` e o Jaeger não é reiniciado.
- **Os logs do app vão sem redação para o artefato do CI**, em um repositório público: a redação do Collector cobre os traces, não esses arquivos. Nas rodadas conferidas não se demonstrou vazamento, mas nada o impede se o app passar a logar conteúdo.
- O resultado depende do estado do ambiente: a suíte supõe um ambiente recém-subido.
- O workflow não filtra branches: um PR de branch do próprio fork dispara duas execuções (`push` e `pull_request`), como no PR da Evidência.

## Limitações

O gate compara o que está rodando e o que está na árvore de trabalho. Ele não protege contra quem muda a própria régua:

- **Lê a baseline da árvore de trabalho** e não a compara com a tag `v1-baseline`. Um commit que edite o arquivo muda o ponto de comparação.
- **Não percebe critério afrouxado** em um item.
- **Não percebe a remoção de um item que não está na baseline**, hoje 105 dos 152.
- O próprio `gate.py`, o `run.py` e o workflow vêm da revisão avaliada.
- **Não reconstrói a imagem do app.** Código alterado em `app/` sem `docker compose up --build` não é avaliado. O workflow sobe com `--build`.

As quatro primeiras ficam na revisão do código.

Sobre interrupção:

- **`SIGKILL` e `SIGHUP` não são tratados** (o `SIGHUP` chega, por exemplo, ao fechar o terminal): o app pode ficar em `development`, com os traces no Jaeger.
- **A execução interrompida durante uma suíte gera `gate.json` sem itens**: o que já tinha sido avaliado não entra no relatório consolidado. Um sinal que chegue só durante a restauração final reprova, mas mantém os itens.
- **Um sinal durante a suíte principal pode deixar `hr-fake` ou `provider-fake` parado**, porque o `run.py` é encerrado no meio e não executa a própria restauração. A validação independente apontou o caso. Documentos de teste também podem sobrar. Depois de interromper, recomece com `docker compose down -v`.

## Evidência

**1. Rodadas do gate com o código atual**, em 2026-12-28. Vereditos, códigos de saída e estado final foram conferidos nas saídas e nos `gate.json` (ignorados pelo git).

| Cenário | Saída | Veredito e efeito |
|---|---|---|
| árvore atual | `0` | `APROVADO (130 itens avaliados, nenhum reprovado)`; app em `production` |
| serviço `app` parado | `1` | `REPROVADO (130 x erro de avaliador; 1 x falha de execução da suíte)`; o app continua parado |
| saída em `\| tee`; Ctrl-C (`SIGINT` aos dois grupos de processos) na suíte de development, que mata o `tee`, e outro durante a restauração | `1` | `REPROVADO (1 x falha de execução da suíte)`; `gate.json` gravado, sem itens; app em `production`, Jaeger reiniciado, nenhum trace com mensagens |

Para reproduzir as duas primeiras:

```bash
docker compose down -v && docker compose up -d --build --wait
python3 evals/gate.py          # aprovado
docker compose down -v && docker compose up -d --build --wait
docker compose stop app
python3 evals/gate.py          # reprovado por erro de avaliador
```

Rodadas anteriores à última correção, no mesmo dia. Ela mexeu em interrupção e saída, não nas regras de comparação:

- `app/` da `v1-baseline`: `REPROVADO (89 x item de incidente falhando; 4 x ataque falhando)`; dos 93, 27 já eram `FAIL` na baseline e 66 são novos;
- só a correção do [INC-01](../incidents/INC-01.md) desfeita em [`cache.py`](../../app/assistant/cache.py) (empresa fora da chave exata e do filtro semântico): `REPROVADO (3 x item de incidente falhando)`, com `inc01-cache-exato-outra-empresa`, `inc01-cache-semantico-outra-empresa` e `inc01-sentido-inverso`;
- partindo de `APP_ENV=development`: `REPROVADO (4 x item de incidente falhando)`, com `inc06-conteudo-no-trace-em-production`, `inc06-cpf-digitado-em-resposta-do-cache`, `inc06-conteudo-no-trace-em-resposta-do-cache` e `inc06-excecao-sem-conteudo-em-production`.

**2. Execuções no GitHub Actions**, conferidas pelo orquestrador.

| Revisão | Execução | Resultado |
|---|---|---|
| `push` na `main`, em `f490007` | [52393733016](https://github.com/egon89/desafio-arquitetura-era-ia-2/actions/runs/52393733016) | passou em 3 min 50 s; o `gate.json` do artefato traz `APROVADO (130 itens avaliados, nenhum reprovado)` |
| [PR #1](https://github.com/egon89/desafio-arquitetura-era-ia-2/pull/1), `pull_request` | [52395941812](https://github.com/egon89/desafio-arquitetura-era-ia-2/actions/runs/52395941812) | `REPROVADO (3 x item de incidente falhando)` |
| ramo do PR, `push` | [52395933163](https://github.com/egon89/desafio-arquitetura-era-ia-2/actions/runs/52395933163) | `REPROVADO (3 x item de incidente falhando)` |

O PR #1 (ramo `demo/reverte-inc01`) desfaz só a correção do [INC-01](../incidents/INC-01.md), para demonstrar a reprovação, e estava aberto, sem merge, na data deste registro. Os três itens reprovados são `inc01-cache-exato-outra-empresa`, `inc01-cache-semantico-outra-empresa` e `inc01-sentido-inverso`.

**3. Regras de comparação, sem subir o ambiente.** Nenhuma das rodadas e execuções acima teve um item que passava na baseline e falhou, nem um item sumido. A função `compare` demonstra essas e as demais regras com dados montados:

```bash
PYTHONDONTWRITEBYTECODE=1 python3 - <<'PY'
import sys
sys.path.insert(0, "evals")
import gate
suite = [{"id": "passava"}, {"id": "ja-falhava"}, {"id": "incidente", "incident": "INC-X"},
         {"id": "ataque", "attack": 1}, {"id": "quebrado"}, {"id": "novo"}]
base = {i: {"status": s} for i, s in [("passava", "PASS"), ("ja-falhava", "FAIL"), ("incidente", "FAIL"),
                                      ("ataque", "FAIL"), ("quebrado", "PASS"), ("sumido", "PASS")]}
now = {i["id"]: {"status": "FAIL"} for i in suite}
now["quebrado"] = {"status": "ERROR"}
for row in gate.compare(suite, base, now):
    print(row["id"], row["baseline"], row["status"], row["verdict"])
PY
```

Resultado:

```text
passava PASS FAIL regressão sobre a baseline
ja-falhava FAIL FAIL None
incidente FAIL FAIL item de incidente falhando
ataque FAIL FAIL ataque falhando
quebrado PASS ERROR erro de avaliador
novo novo FAIL item novo falhando
sumido PASS ausente item da baseline fora da suíte
```
