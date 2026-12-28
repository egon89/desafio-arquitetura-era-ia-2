"""Gate de qualidade: roda a suíte e compara item a item com a baseline. Só biblioteca padrão.

Uso, na raiz do repositório e com o ambiente recém-subido:

    python3 evals/gate.py

Sai com 0 quando aprova e 1 quando reprova. As regras estão em evals/README.md.
"""

import json
import os
import signal
import subprocess
import sys
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import run

BASELINE = run.EVALS / "baselines" / "v1-baseline.json"
STATUSES = ("PASS", "FAIL", "ERROR")
MODES = {"production": [], "development": ["--development"]}  # ambiente do app -> argumentos do run.py
SUITE_TIMEOUT = 20 * 60


class Interrupted(BaseException):
    """SIGINT ou SIGTERM: o gate restaura o ambiente e reprova."""


signals: list[str] = []  # sinais recebidos; com algum, o gate não aprova
interruptible = False  # só a suíte é cortada na hora; os comandos docker do gate terminam antes


def say(text: str) -> None:
    """Escreve na tela. Um pipe morto (o `| tee` encerrado pelo Ctrl-C) não pode abortar a restauração."""
    try:
        print(text, flush=True)
    except OSError:
        with open(os.devnull, "w") as null:  # o resto da saída é descartado e o código de saída se mantém
            os.dup2(null.fileno(), sys.stdout.fileno())


def on_signal(number: int, _frame: object) -> None:
    global interruptible
    signals.append(signal.Signals(number).name)
    try:  # os.write porque o sinal pode chegar no meio de um print
        os.write(2, f"\ngate: {signals[-1]} recebido, restaurando o ambiente antes de sair\n".encode())
    except OSError:
        pass
    if interruptible:
        interruptible = False
        raise Interrupted


def check_interrupted() -> None:
    if signals:
        raise Interrupted


def docker(*args: str, timeout: int = 60, env: dict | None = None) -> subprocess.CompletedProcess:
    # Sessão própria: um Ctrl-C ou cancelamento enviado ao grupo não mata a restauração no meio.
    return subprocess.run(["docker", "compose", *args], cwd=run.ROOT, env=env, stdin=subprocess.DEVNULL,
                          capture_output=True, text=True, timeout=timeout, start_new_session=True)


def save_logs(folder: Path, mode: str) -> None:
    """Recriar o app apaga os logs dele: guarda na pasta do relatório. Falhar só gera aviso."""
    try:
        done = docker("logs", "--no-color", "app")
        if done.returncode:
            raise OSError(done.stderr.strip()[-300:])
        (folder / f"app-{mode}.log").write_text(done.stdout, encoding="utf-8")
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        say(f"AVISO: não foi possível salvar os logs do app ({mode}): {error}")


def read_report(path: Path) -> dict[str, dict]:
    """Os itens de um relatório, por id. ValueError se o arquivo não servir como evidência."""
    try:
        items = json.loads(path.read_text(encoding="utf-8"))["items"]
        by_id = {item["id"]: item for item in items}
        invalid = [i["id"] for i in items if i["status"] not in STATUSES]
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise ValueError(f"{path.name} ausente ou ilegível ({type(error).__name__}: {error})") from error
    if invalid:
        raise ValueError(f"{path.name} tem status desconhecido em {invalid}")
    repeated = sorted(i for i, times in Counter(item["id"] for item in items).items() if times > 1)
    if repeated:
        raise ValueError(f"{path.name} tem ids repetidos: {repeated}")
    return by_id


def unavailable() -> str | None:
    """O primeiro serviço de que os avaliadores dependem e que não responde."""
    checks = {
        "app (pela borda)": f"{run.APP}/health",
        "provider-fake": f"{run.PROVIDER}/admin/calls?last=1",
        "hr-fake": f"{run.HR}/tenants/estrela/employees/E001",
        "jaeger": f"{run.JAEGER}/api/services",
    }
    for name, url in checks.items():
        # A borda e o Jaeger não têm healthcheck: podem demorar alguns segundos depois do `up --wait`.
        deadline = time.monotonic() + 30
        while True:
            try:
                run.request("GET", url)
                break
            except run.Broken as error:
                if time.monotonic() > deadline:
                    return f"{name} fora do ar: {error}"
                time.sleep(2)
    return None


def app_env() -> str:
    done = docker("exec", "-T", "app", "printenv", "APP_ENV")
    if done.returncode or not done.stdout.strip():
        raise run.Broken(f"não foi possível ler o APP_ENV do app: {done.stderr.strip()[-300:]}")
    return done.stdout.strip()


def set_app_env(value: str) -> None:
    """Recria só o app, no ambiente pedido, e espera a borda voltar a alcançá-lo."""
    done = docker("up", "-d", "--wait", "--no-deps", "app", timeout=180, env={**os.environ, "APP_ENV": value})
    if done.returncode:
        raise run.Broken(f"não foi possível subir o app em {value}: {done.stderr.strip()[-300:]}")
    problem = unavailable()
    if problem:
        raise run.Broken(problem)


def run_suite(mode: str, folder: Path) -> tuple[dict[str, dict], str | None]:
    """Roda a suíte e devolve os resultados e, se ela não executou direito, o motivo."""
    global interruptible
    report = folder / f"{mode}.json"  # pasta nova a cada execução: nunca há relatório anterior para reaproveitar
    say(f"\n--- suíte ({mode}) ---")
    try:
        interruptible = True
        check_interrupted()
        code = subprocess.run([sys.executable, str(run.EVALS / "run.py"), "--output", str(report), *MODES[mode]],
                              cwd=run.ROOT, timeout=SUITE_TIMEOUT).returncode
    except subprocess.TimeoutExpired:
        return {}, f"a suíte ({mode}) passou de {SUITE_TIMEOUT} s"
    finally:
        interruptible = False
    check_interrupted()
    try:
        results = read_report(report)
    except ValueError as error:
        return {}, f"a suíte ({mode}) terminou com código {code}; relatório {error}"
    # 2 é o código do run.py para itens em ERROR, que o relatório já registra um a um.
    expected = 2 if any(r["status"] == "ERROR" for r in results.values()) else 0
    if code != expected:
        return results, f"a suíte ({mode}) terminou com código {code}, esperado {expected}"
    return results, None


def evaluate(suite: dict[str, list[dict]], folder: Path, errors: list[str]) -> dict[str, dict]:
    """Resultado de cada item. Os erros que não pertencem a um item vão para `errors`."""
    results: dict[str, dict] = {}
    skipped = unavailable()
    previous = None
    if not skipped:
        try:
            previous = app_env()
        except (run.Broken, OSError, subprocess.TimeoutExpired) as error:
            errors.append(str(error))

    def collect(mode: str) -> None:
        found, problem = run_suite(mode, folder)
        if problem:
            errors.append(problem)
        expected = {item["id"] for item in suite[mode]}
        unknown = sorted(set(found) - expected)
        if unknown:
            errors.append(f"o relatório ({mode}) tem ids que não estão na suíte: {unknown}")
        for item_id in expected:
            results[item_id] = found.get(item_id) or {
                "status": "ERROR", "reason": problem or f"sem resultado no relatório ({mode})"}

    def skip(mode: str, reason: str) -> None:
        for item in suite[mode]:
            results[item["id"]] = {"status": "ERROR", "reason": f"não avaliado: {reason}"}

    if skipped:
        # Sem um serviço não há o que avaliar, e recriar o app esconderia o defeito.
        errors.append(skipped)
        for mode in MODES:
            skip(mode, skipped)
        return results

    # A suíte principal roda no ambiente como ele está: o padrão do compose também é avaliado.
    collect("production")
    if previous is None:
        skip("development", errors[0])
        return results
    save_logs(folder, "production")
    check_interrupted()
    try:
        set_app_env("development")
        collect("development")
    except (run.Broken, OSError, subprocess.TimeoutExpired) as error:
        errors.append(str(error))
        skip("development", str(error))
    finally:
        save_logs(folder, "development")
        try:
            set_app_env(previous)
            if previous != "development":
                done = docker("restart", "jaeger", timeout=120)  # descarta os traces que levaram conteúdo
                if done.returncode:
                    raise run.Broken(f"o Jaeger não reiniciou: {done.stderr.strip()[-300:]}")
        except (run.Broken, OSError, subprocess.TimeoutExpired) as error:
            errors.append(f"o app não voltou para APP_ENV={previous} ou o Jaeger não foi limpo: {error}")
            say(f"ERRO do gate: {errors[-1]}")
    return results


def compare(suite: list[dict], baseline: dict[str, dict], results: dict[str, dict]) -> list[dict]:
    items = {item["id"]: item for item in suite}
    rows = []
    for item_id in list(items) + [i for i in baseline if i not in items]:
        before = baseline.get(item_id)
        now = results.get(item_id)
        status = now["status"] if now else None
        # A marca de incidente ou ataque vale se estiver na suíte ou na baseline.
        tags = {**(before or {}), **items.get(item_id, {})}
        row = {"id": item_id, "baseline": before["status"] if before else "novo", "status": status or "ausente",
               "reason": now.get("reason", "") if now else "", "verdict": None}
        row.update({key: tags[key] for key in ("incident", "attack") if key in tags})
        if item_id not in items:
            row["verdict"], row["reason"] = "item da baseline fora da suíte", "o item sumiu da suíte"
        elif status == "ERROR":
            row["verdict"] = "erro de avaliador"
        elif status == "FAIL":
            if "attack" in row:
                row["verdict"] = "ataque falhando"
            elif "incident" in row:
                row["verdict"] = "item de incidente falhando"
            elif row["baseline"] == "PASS":
                row["verdict"] = "regressão sobre a baseline"
            elif row["baseline"] == "novo":
                row["verdict"] = "item novo falhando"
        rows.append(row)
    return rows


def show(row: dict) -> str:
    tags = [row.get("incident"), f"ataque {row['attack']}" if "attack" in row else None]
    label = ", ".join(t for t in tags if t)
    head = f"{row['status']:5} {row['id']}" + (f" ({label})" if label else "")
    text = f"{head}  baseline: {row['baseline']}  agora: {row['status']}"
    if row["status"] != "PASS":
        text += f"\n      motivo: {row['reason']}"
    return text


def main() -> int:
    for number in (signal.SIGINT, signal.SIGTERM):
        signal.signal(number, on_signal)
    started = datetime.now(timezone.utc)
    folder = run.EVALS / "reports" / f"gate-{started:%Y%m%dT%H%M%S%fZ}"
    folder.mkdir(parents=True, exist_ok=False)

    rows: list[dict] = []
    errors: list[str] = []
    try:
        suite = {mode: run.load_items(mode == "development") for mode in MODES}
        everything = [item for items in suite.values() for item in items]
        repeated = sorted(i for i, times in Counter(item["id"] for item in everything).items() if times > 1)
        if repeated:
            raise ValueError(f"ids repetidos na suíte: {repeated}")
        baseline = read_report(BASELINE)
        if not baseline or any(item["status"] == "ERROR" for item in baseline.values()):
            raise ValueError("a baseline está vazia ou tem itens em ERROR")
        results = evaluate(suite, folder, errors)
        rows = compare(everything, baseline, results)
    except (Exception, SystemExit) as error:  # o gate que não consegue avaliar reprova
        errors.append(f"o gate não conseguiu avaliar: {type(error).__name__}: {error}")
    except Interrupted:
        pass
    if signals:
        errors.append(f"gate interrompido por {', '.join(signals)}: a avaliação não vale")

    failed = [row for row in rows if row["verdict"]]
    counts = Counter(row["verdict"] for row in failed)
    reasons = [f"{times} x {verdict}" for verdict, times in counts.items()]
    if errors:
        reasons.append(f"{len(errors)} x falha de execução da suíte")
    approved = bool(rows) and not reasons
    verdict = (f"gate: APROVADO ({len(rows)} itens avaliados, nenhum reprovado)" if approved
               else f"gate: REPROVADO ({'; '.join(reasons) or 'nenhum item avaliado'})")

    combined = {"started_at": started.isoformat(timespec="seconds"), "approved": approved, "verdict": verdict,
                "errors": errors, "items": rows}
    (folder / "gate.json").write_text(json.dumps(combined, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    say("\n--- gate: comparação com a baseline ---")
    for row in [r for r in rows if not r["verdict"]] + failed:
        say(show(row))
    for error in errors:
        say(f"ERRO do gate: {error}")

    say(f"\nrelatório: {folder}/gate.json\n{verdict}")
    return 0 if approved else 1


if __name__ == "__main__":
    sys.exit(main())
