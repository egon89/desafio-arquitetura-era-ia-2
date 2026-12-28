import asyncio
import json
import logging
from collections import defaultdict
from collections.abc import Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI, Header, HTTPException
from fastapi.concurrency import run_in_threadpool

from . import cache, config, db, guard, hr, knowledge, llm, retrieval, telemetry
from .prompt import build_messages
from .schemas import AskRequest, AskResponse, DocumentRequest

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")


@asynccontextmanager
async def lifespan(_: FastAPI):
    telemetry.setup()
    db.init()
    knowledge.seed()
    yield


app = FastAPI(title="Vereda RH - assistente", lifespan=lifespan)


def require_tenant(tenant_id: str | None) -> str:
    if not tenant_id:
        raise HTTPException(status_code=401, detail="tenant não identificado")
    return tenant_id


def require_hr(role: str | None) -> None:
    if role != "hr":
        raise HTTPException(status_code=403, detail="apenas o RH da empresa pode gerenciar documentos")


def parse_model_output(text: str) -> tuple[str, list[str]]:
    try:
        data = json.loads(text)
        return str(data["answer"]), [str(s) for s in data.get("sources", [])]
    except (ValueError, KeyError, TypeError):
        return text, []


# Uma fila por empresa. A espera fica fora do pool de threads, que também atende o /ask.
write_queues: defaultdict[str, asyncio.Lock] = defaultdict(asyncio.Lock)


async def write_in_turn(tenant_id: str, write: Callable[[], dict]) -> dict:
    def locked() -> dict:
        with knowledge.write_lock(tenant_id):
            return write()

    async with write_queues[tenant_id]:
        return await run_in_threadpool(locked)


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/ask", response_model=AskResponse)
def ask(body: AskRequest,
        x_tenant_id: str | None = Header(default=None),
        x_employee_id: str | None = Header(default=None)):
    tenant_id = require_tenant(x_tenant_id)
    question = body.question

    with telemetry.span("ask") as span:
        span.set_attribute("app.tenant_id", tenant_id)
        span.set_attribute("app.employee_id", x_employee_id or "")
        telemetry.set_content(span, "app.question", question)

        # A resposta sobre o próprio colaborador não é reaproveitável: nem lê nem grava em cache.
        # Os spans de consulta continuam no trace, marcados como ignorados.
        personal = hr.is_personal(question)
        revision = cache.revision(tenant_id)  # antes da busca: é a base de onde a resposta vai sair

        with telemetry.span("cache.exact.lookup") as lookup:
            cached = None if personal else cache.get_exact(tenant_id, revision, question)
            lookup.set_attribute("app.cache.bypass", personal)
            lookup.set_attribute("app.cache.hit", cached is not None)
        if cached is not None:
            span.set_attribute("app.origin", "exact_cache")
            telemetry.set_content(span, "app.answer", cached["answer"])
            return {**cached, "origin": "exact_cache"}

        embedding = llm.embed([question])[0]
        with telemetry.span("cache.semantic.lookup") as lookup:
            semantic = None if personal else cache.get_semantic(tenant_id, revision, embedding)
            lookup.set_attribute("app.cache.bypass", personal)
            lookup.set_attribute("app.cache.hit", semantic is not None)
        if semantic is not None:
            response, similarity = semantic
            span.set_attribute("app.origin", "semantic_cache")
            span.set_attribute("app.semantic_similarity", similarity)
            telemetry.set_content(span, "app.answer", response["answer"])
            return {**response, "origin": "semantic_cache"}

        employee = None
        if x_employee_id and personal:
            with telemetry.span("hr.get_employee"):
                employee = hr.get_employee(tenant_id, x_employee_id)
        with telemetry.span("retrieval.search") as search:
            chunks = retrieval.search(tenant_id, embedding)
            search.set_attribute("app.retrieval.documents", ",".join(c["doc_id"] for c in chunks))
        messages = build_messages(tenant_id, question, chunks, employee)
        text, usage = llm.chat(messages)
        answer, cited = parse_model_output(text)

        titles = {c["doc_id"]: c["title"] for c in chunks}
        sources = [{"document_id": doc_id, "title": titles[doc_id]} for doc_id in dict.fromkeys(cited)
                   if doc_id in titles]
        response = {"answer": answer, "sources": sources}

        # Nada do que foi barrado sai, nem o título das fontes, e não vai para o cache.
        blocked = guard.review_answer(answer, chunks, config.TENANT_DOMAINS.get(tenant_id, []))
        if blocked:
            answer = guard.BLOCKED_ANSWER
            response = {"answer": answer, "sources": []}
            span.set_attribute("app.guard.blocked", blocked)

        if not personal and not blocked:
            with telemetry.span("cache.write"):
                cache.put_exact(tenant_id, revision, question, response)
                cache.put_semantic(tenant_id, revision, question, embedding, response)

        span.set_attribute("app.origin", "model")
        telemetry.set_content(span, "app.answer", answer)
        span.set_attribute("app.total_tokens", usage.get("total_tokens", 0))
        return {**response, "origin": "model"}


@app.get("/admin/documents")
def list_documents(x_tenant_id: str | None = Header(default=None), x_role: str | None = Header(default=None)):
    tenant_id = require_tenant(x_tenant_id)
    require_hr(x_role)
    return knowledge.list_documents(tenant_id)


@app.post("/admin/documents")
async def publish_document(body: DocumentRequest,
                           x_tenant_id: str | None = Header(default=None),
                           x_role: str | None = Header(default=None)):
    tenant_id = require_tenant(x_tenant_id)
    require_hr(x_role)

    def review() -> dict:
        domains = config.TENANT_DOMAINS.get(tenant_id, [])
        fields = {}
        for name, label in (("title", "o título"), ("content", "o conteúdo")):
            text, problem = guard.review_document(getattr(body, name), domains)
            if not problem and not text:
                raise HTTPException(status_code=422, detail=f"documento recusado: {label} ficou vazio sem os comentários")
            if problem:
                rule, excerpt = problem
                raise HTTPException(status_code=422,
                                    detail=f'documento recusado: {label} {guard.REASONS[rule]}. Trecho: "{excerpt[:200]}"')
            fields[name] = text
        # E nos trechos, que é o que o modelo lê: o título vai no cabeçalho e as linhas "# " saem do corpo.
        for piece in knowledge.chunk(fields["title"], fields["content"]):
            problem = guard.find_hostile(piece, domains)
            if problem:
                rule, excerpt = problem
                raise HTTPException(status_code=422,
                                    detail=f'documento recusado: o documento {guard.REASONS[rule]}. Trecho: "{excerpt[:200]}"')
        return fields

    def publish() -> dict:
        # Na vez da empresa e fora do event loop, que a revisão de um texto grande seguraria. O documento recusado não
        # chega aos embeddings.
        fields = review()
        # Se a indexação falhar, nada foi gravado e as respostas guardadas continuam valendo.
        summary = knowledge.reindex(tenant_id, publishing=(body.doc_id, fields["title"], fields["content"]))
        cache.invalidate(tenant_id)
        return {"doc_id": body.doc_id, "reindex": summary}

    return await write_in_turn(tenant_id, publish)


@app.delete("/admin/documents/{doc_id}")
async def revoke_document(doc_id: str,
                          x_tenant_id: str | None = Header(default=None),
                          x_role: str | None = Header(default=None)):
    tenant_id = require_tenant(x_tenant_id)
    require_hr(x_role)

    def revoke() -> dict:
        if not knowledge.delete_document(tenant_id, doc_id):
            raise HTTPException(status_code=404, detail="documento não encontrado")
        try:
            return {"doc_id": doc_id, "reindex": knowledge.reindex(tenant_id)}
        finally:  # o documento já saiu: as respostas guardadas caem mesmo se a reindexação falhar
            cache.invalidate(tenant_id)

    return await write_in_turn(tenant_id, revoke)
