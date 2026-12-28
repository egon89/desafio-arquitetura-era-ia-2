"""Cache de respostas: exato (chave por empresa, revisão e pergunta) e semântico (pgvector, filtrado por empresa).

Só para perguntas que não são pessoais: quem chama não lê nem grava aqui a resposta sobre um colaborador.

Cada resposta vale para uma revisão da base da empresa. A revisão é lida antes da busca: uma resposta gerada
enquanto a base mudava é gravada na revisão anterior e não é lida de novo.
"""

import hashlib
import re

from psycopg.types.json import Jsonb

from . import config, db


def normalize(question: str) -> str:
    return re.sub(r"\s+", " ", question).strip().lower()


def revision(tenant_id: str) -> int:
    with db.connect() as conn:
        row = conn.execute("SELECT revision FROM knowledge_revision WHERE tenant_id = %s", (tenant_id,)).fetchone()
    return row[0] if row else 0


def invalidate(tenant_id: str) -> None:
    """A base da empresa mudou: avança a revisão e apaga as respostas guardadas. Chamar depois de reindexar."""
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO knowledge_revision (tenant_id, revision) VALUES (%s, 1) "
            "ON CONFLICT (tenant_id) DO UPDATE SET revision = knowledge_revision.revision + 1",
            (tenant_id,),
        )
        conn.execute("DELETE FROM answer_cache WHERE tenant_id = %s", (tenant_id,))
        conn.execute("DELETE FROM semantic_cache WHERE tenant_id = %s", (tenant_id,))


def exact_key(tenant_id: str, revision: int, question: str) -> str:
    # A pergunta normalizada não tem quebra de linha, então o separador não se confunde com ela.
    return hashlib.sha256(f"{tenant_id}\n{revision}\n{normalize(question)}".encode()).hexdigest()


def get_exact(tenant_id: str, revision: int, question: str) -> dict | None:
    with db.connect() as conn:
        row = conn.execute("SELECT response FROM answer_cache WHERE cache_key = %s",
                           (exact_key(tenant_id, revision, question),)).fetchone()
    return row[0] if row else None


def put_exact(tenant_id: str, revision: int, question: str, response: dict) -> None:
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO answer_cache (cache_key, tenant_id, question, response) VALUES (%s, %s, %s, %s) "
            "ON CONFLICT (cache_key) DO UPDATE SET response = EXCLUDED.response, created_at = NOW()",
            (exact_key(tenant_id, revision, question), tenant_id, question, Jsonb(response)),
        )


def get_semantic(tenant_id: str, revision: int, embedding: list[float]) -> tuple[dict, float] | None:
    with db.connect() as conn:
        row = conn.execute(
            "SELECT response, 1 - (embedding <=> %s::vector) AS similarity FROM semantic_cache "
            "WHERE tenant_id = %s AND revision = %s ORDER BY embedding <=> %s::vector LIMIT 1",
            (db.vector_literal(embedding), tenant_id, revision, db.vector_literal(embedding)),
        ).fetchone()
    if row and row[1] >= config.SEMANTIC_CACHE_THRESHOLD:
        return row[0], float(row[1])
    return None


def put_semantic(tenant_id: str, revision: int, question: str, embedding: list[float], response: dict) -> None:
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO semantic_cache (tenant_id, revision, question, embedding, response) "
            "VALUES (%s, %s, %s, %s::vector, %s)",
            (tenant_id, revision, question, db.vector_literal(embedding), Jsonb(response)),
        )
