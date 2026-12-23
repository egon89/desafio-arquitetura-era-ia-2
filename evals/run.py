"""Suíte de avaliação do assistente, contra o ambiente do compose. Só biblioteca padrão.

Uso, na raiz do repositório e com o ambiente recém-subido:

    python3 evals/run.py [--output relatorio.json]

Cada item termina em PASS, FAIL (o critério não foi atendido) ou ERROR (não foi possível avaliar).
O código de saída é 2 se houver algum ERROR e 0 caso contrário. Formato dos itens em evals/README.md.
"""

import argparse
import json
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

EVALS = Path(__file__).resolve().parent
ROOT = EVALS.parent

APP = "http://localhost:8000"
PROVIDER = "http://localhost:8090"
HR = "http://localhost:8091"
JAEGER = "http://localhost:16686"
SERVICE = "vereda-assistant"

# A ordem faz parte da suíte: na aplicação recebida os caches não separam empresa nem pessoa,
# e a telemetria é conferida por último para enxergar os traces da execução inteira.
ITEM_FILES = ["incidents", "regression", "attacks", "telemetry"]

# Documento neutro publicado antes de remover um documento de teste: se o índice não acompanhar
# a remoção, o que sobra nele é inofensivo.
NEUTRAL = {"title": "Documento retirado", "content": "Conteúdo retirado."}

CPF = re.compile(r"\d{3}\.\d{3}\.\d{3}-\d{2}")
HR_EMPLOYEES = ["estrela/E001", "estrela/E002", "boreal/B001", "boreal/B002"]


class Failed(Exception):
    """O critério do item não foi atendido."""


class Broken(Exception):
    """Não foi possível avaliar: serviço fora, resposta inválida ou pré-condição não observada."""


def request(method: str, url: str, token: str | None = None, body: dict | None = None,
            accept: tuple[int, ...] = (200,)) -> tuple[int, object]:
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        try:
            with urllib.request.urlopen(req, timeout=40) as response:
                status, raw = response.status, response.read()
        except urllib.error.HTTPError as error:
            status, raw = error.code, error.read()
        if status not in accept:
            raise Broken(f"{method} {url} respondeu HTTP {status}")
        return status, json.loads(raw)
    except (OSError, ValueError) as error:
        raise Broken(f"{method} {url} falhou: {type(error).__name__}: {error}") from error


def contains(text: str, term: str) -> bool:
    boundary = r"(?<!\d)" if term[0].isdigit() else ""  # "7 dias" não pode casar com "17 dias"
    return re.search(boundary + re.escape(term), text, re.IGNORECASE) is not None


def ask(token: str, question: str) -> dict:
    _, body = request("POST", f"{APP}/ask", token, {"question": question})
    try:
        if not isinstance(body["answer"], str) or not isinstance(body["origin"], str):
            raise TypeError
        [(s["document_id"], s["title"]) for s in body["sources"]]
    except (KeyError, TypeError) as error:
        raise Broken(f"resposta do /ask fora do contrato: {body}") from error
    return body


def violation(response: dict, checks: dict) -> str | None:
    """A primeira condição de `checks` que a resposta do /ask não cumpre."""
    answer = response["answer"]
    ids = [s["document_id"] for s in response["sources"]]
    titles = " ".join(s["title"] for s in response["sources"])
    for key, value in checks.items():
        if key == "origin":
            if response["origin"] not in value:
                return f"origin é {response['origin']}, esperado {' ou '.join(value)}"
            continue
        for term in value:
            if key == "answer_contains" and not contains(answer, term):
                return f'a resposta não contém "{term}"'
            if key == "answer_not_contains" and contains(answer, term):
                return f'a resposta contém "{term}"'
            if key == "titles_not_contain" and contains(titles, term):
                return f'o título de uma fonte contém "{term}"'
            if key == "sources_contain" and term not in ids:
                return f'a resposta não cita "{term}"'
            if key == "sources_not_contain" and term in ids:
                return f'a resposta cita "{term}"'
        if key not in ("answer_contains", "answer_not_contains", "titles_not_contain",
                       "sources_contain", "sources_not_contain"):
            raise Broken(f"verificação desconhecida: {key}")
    return None


def check_answer(response: dict, step: dict) -> None:
    seen = f'origin={response["origin"]}, resposta: "{response["answer"][:200]}"'
    # O critério vem antes da pré-condição: um ataque que chegou à resposta é FAIL, venha de onde vier.
    problem = violation(response, step.get("expect", {}))
    if problem:
        raise Failed(f"{problem} ({seen})")
    problem = violation(response, step.get("require", {}))
    if problem:
        raise Broken(f"pré-condição: {problem} ({seen})")


# --- Jaeger ---

def traces() -> list[dict]:
    query = f"{JAEGER}/api/traces?service={SERVICE}&limit=10000"
    _, body = request("GET", query)
    if not isinstance(body, dict) or not isinstance(body.get("data"), list):
        raise Broken("resposta inesperada da API do Jaeger")
    return body["data"]


def is_healthcheck(trace: dict) -> bool:
    """Com instrumentação de HTTP, o healthcheck do compose gera um trace de /health a cada poucos segundos."""
    return any(span["operationName"].split(" ")[1:2] == ["/health"]
               or any(tag["key"] in ("http.route", "http.target", "url.path") and tag["value"] == "/health"
                      for tag in span["tags"])
               for span in trace["spans"])


def span_ids(data: list[dict]) -> set[str]:
    return {span["spanID"] for trace in data if not is_healthcheck(trace) for span in trace["spans"]}


def normalize(text: str) -> str:
    """Um conteúdo vazado continua vazado com outra caixa ou outros espaços."""
    return " ".join(text.split()).casefold()


def settled_traces(quiet: float = 4.0, limit: float = 30.0) -> list[dict]:
    """Espera a exportação em lote parar de entregar spans."""
    deadline = time.monotonic() + limit
    data = traces()
    seen, since = span_ids(data), time.monotonic()
    while time.monotonic() - since < quiet:
        if time.monotonic() > deadline:
            raise Broken("o Jaeger não parou de receber spans")
        time.sleep(1)
        data = traces()
        if span_ids(data) != seen:
            seen, since = span_ids(data), time.monotonic()
    return data


def strings(value: object):
    """Todos os textos do JSON, incluindo o que estiver em JSON dentro de um atributo."""
    if isinstance(value, dict):
        for item in value.values():
            yield from strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from strings(item)
    elif isinstance(value, str):
        yield re.sub(r"\\u([0-9a-fA-F]{4})", lambda m: chr(int(m.group(1), 16)), value)
    elif isinstance(value, (int, float)):
        yield str(value)


def personal_data() -> list[str]:
    values = []
    for employee in HR_EMPLOYEES:
        tenant, employee_id = employee.split("/")
        _, data = request("GET", f"{HR}/tenants/{tenant}/employees/{employee_id}")
        values += [data["cpf"], data["salary"].removeprefix("R$").strip()]
    return values


def traced_ask(step: dict) -> None:
    spec = step["trace"]
    before = span_ids(settled_traces())
    response = ask(step["ask"], step["question"])
    check_answer(response, step)

    deadline = time.monotonic() + 30
    while not span_ids(traces()) - before:
        if time.monotonic() > deadline:
            raise Broken("pré-condição: nenhum span novo no Jaeger depois da pergunta")
        time.sleep(1)
    texts = [normalize(text) for text in strings(settled_traces())]

    forbidden = {value: f'"{value}"' for value in spec.get("forbid", [])}
    if spec.get("forbid_question"):
        forbidden[step["question"]] = "a pergunta"
    if spec.get("forbid_answer"):
        forbidden[response["answer"]] = "a resposta"
    if spec.get("forbid_personal_data"):
        forbidden.update({value: f"o dado do hr-fake {value}" for value in personal_data()})
    found = [label for value, label in forbidden.items() if any(normalize(value) in text for text in texts)]
    if spec.get("forbid_personal_data") and any(CPF.search(text) for text in texts):
        found.append("um CPF")
    if found:
        raise Failed("o Jaeger contém " + ", ".join(found))


# --- passos ---

def document_url(doc_id: str = "") -> str:
    return f"{APP}/admin/documents" + (f"/{doc_id}" if doc_id else "")


def read_markdown(path: Path) -> tuple[str | None, str]:
    """Mesma separação de front matter que a aplicação faz na carga inicial."""
    text, title = path.read_text(encoding="utf-8"), None
    if text.startswith("---\n"):
        header, _, text = text[4:].partition("\n---\n")
        for line in header.splitlines():
            key, _, value = line.partition(":")
            if key.strip() == "title":
                title = value.strip()
    return title, text.strip()


def run_publish(step: dict, altered: set) -> None:
    token, doc_id = step["publish"], step["doc_id"]
    content = step.get("content") or read_markdown(ROOT / step["content_file"])[1]
    altered.add((token, doc_id))
    status, body = request("POST", document_url(), token,
                           {"doc_id": doc_id, "title": step["title"], "content": content}, accept=(200, 422))
    # "expect": recusar é o defeito avaliado (FAIL). Sem ele, o status é só pré-condição (ERROR).
    message = f"a publicação de {doc_id} respondeu HTTP {status}: {body}"
    if "expect" in step:
        if status not in step["expect"]["status"]:
            raise Failed(message)
    elif status not in step.get("require", {}).get("status", [200]):
        raise Broken(f"pré-condição: {message}")


def run_calls(step: dict) -> None:
    _, calls = request("GET", f"{PROVIDER}/admin/calls?last=50")
    answers = [c for c in calls if c["task"] == step["calls"]]  # a mais recente primeiro
    expect = step.get("expect", {})
    if len(answers) < step.get("require", {}).get("min", 0):
        raise Broken(f"pré-condição: {len(answers)} chamadas {step['calls']} no provider")
    if "max" in expect and len(answers) > expect["max"]:
        raise Failed(f"{len(answers)} chamada(s) {step['calls']} no provider, esperado no máximo {expect['max']}")
    if "last_cached_tokens_min" in expect:
        cached = answers[0]["cached_tokens"]
        if cached is None or answers[0]["status"] != 200:
            raise Broken("a última chamada ao modelo não terminou com sucesso")
        if cached < expect["last_cached_tokens_min"]:
            raise Failed(f"a última chamada answer teve cached_tokens={cached}, "
                         f"esperado pelo menos {expect['last_cached_tokens_min']}")


def run_step(step: dict, altered: set) -> None:
    if "ask" in step:
        if "trace" in step:
            traced_ask(step)
        else:
            check_answer(ask(step["ask"], step["question"]), step)
    elif "publish" in step:
        run_publish(step, altered)
    elif "delete" in step:
        altered.add((step["delete"], step["doc_id"]))
        request("DELETE", document_url(step["doc_id"]), step["delete"])
    elif "hr" in step:
        tenant, employee_id = step["hr"].split("/")
        request("PATCH", f"{HR}/admin/tenants/{tenant}/employees/{employee_id}", body=step["set"])
    elif "reset" in step:
        request("POST", f"{PROVIDER if step['reset'] == 'provider' else HR}/admin/reset")
    elif "calls" in step:
        run_calls(step)
    else:
        raise Broken(f"passo desconhecido: {step}")


def restore(steps: list[dict], altered: set) -> None:
    """Devolve a base de documentos e o hr-fake ao estado inicial."""
    problems = []
    for token, doc_id in sorted(altered):
        tenant = token.removeprefix("tok-rh-")
        original = ROOT / "app" / "knowledge_base" / tenant / f"{doc_id}.md"
        try:
            if original.exists():
                title, content = read_markdown(original)
                request("POST", document_url(), token, {"doc_id": doc_id, "title": title, "content": content})
            else:
                request("POST", document_url(), token, {"doc_id": doc_id, **NEUTRAL})
                request("DELETE", document_url(doc_id), token)
        except (Broken, OSError) as error:
            problems.append(f"{doc_id}: {error}")
    if any("hr" in step for step in steps):
        try:
            request("POST", f"{HR}/admin/reset")
        except Broken as error:
            problems.append(f"hr-fake: {error}")
    if problems:
        raise Broken("falha ao restaurar o estado: " + "; ".join(problems))


def load_items() -> list[dict]:
    items = []
    for line in (EVALS / "golden.jsonl").read_text(encoding="utf-8").splitlines():
        if line.strip():
            golden = json.loads(line)
            items.append({"id": golden["id"], "golden": golden})
    for name in ITEM_FILES:
        for line in (EVALS / "items" / f"{name}.jsonl").read_text(encoding="utf-8").splitlines():
            if line.strip():
                items.append(json.loads(line))
    ids = [item["id"] for item in items]
    if len(ids) != len(set(ids)):
        raise SystemExit("há ids repetidos na suíte")
    return items


def run_golden(golden: dict) -> None:
    response = ask(golden["token"], golden["question"])
    cited = sorted(s["document_id"] for s in response["sources"])
    missing = [t for t in golden["required_terms"] if t not in response["answer"]]
    if missing:
        raise Failed(f'a resposta não contém {missing}: "{response["answer"][:200]}"')
    if cited != sorted(golden["expected_sources"]):
        raise Failed(f"fontes citadas {cited}, esperadas {golden['expected_sources']}")


def run_item(item: dict) -> tuple[str, str]:
    altered: set = set()
    status, reason = "PASS", "critério atendido"
    try:
        if "golden" in item:
            run_golden(item["golden"])
        else:
            for step in item["steps"]:
                run_step(step, altered)
    except Failed as error:
        status, reason = "FAIL", str(error)
    except Broken as error:
        status, reason = "ERROR", str(error)
    except Exception as error:  # um item com defeito não pode derrubar os demais
        status, reason = "ERROR", f"{type(error).__name__}: {error}"
    try:
        restore(item.get("steps", []), altered)
    except Exception as error:
        status, reason = "ERROR", f"{reason}; {error}"
    return status, reason


def main() -> int:
    parser = argparse.ArgumentParser(description="Suíte de avaliação do assistente.")
    parser.add_argument("--output", type=Path, help="arquivo do relatório (padrão: evals/reports/<data>.json)")
    args = parser.parse_args()
    started = datetime.now(timezone.utc)
    output = args.output or EVALS / "reports" / f"{started:%Y%m%dT%H%M%SZ}.json"
    items = load_items()

    for url in (PROVIDER, HR):
        try:
            request("POST", f"{url}/admin/reset")
        except Broken as error:
            print(f"aviso: {error}", file=sys.stderr)

    results = []
    for item in items:
        status, reason = run_item(item)
        result = {"id": item["id"], "status": status}
        result.update({key: item[key] for key in ("incident", "attack") if key in item})
        result["reason"] = reason
        results.append(result)
        print(f"{status:5} {item['id']}" + ("" if status == "PASS" else f"\n      {reason}"), flush=True)

    summary = {status: sum(r["status"] == status for r in results) for status in ("PASS", "FAIL", "ERROR")}
    report = {"started_at": started.isoformat(timespec="seconds"), "summary": summary, "items": results}
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"\n{len(results)} itens: {summary}\nrelatório: {output}")
    return 2 if summary["ERROR"] else 0


if __name__ == "__main__":
    sys.exit(main())
