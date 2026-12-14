from dataclasses import dataclass
import os

import psycopg
from dotenv import load_dotenv
from pgvector.psycopg import register_vector

from .emb import embed_texts
from .agent_settings import RagSettings, VoyageaiSettings

load_dotenv()


def get_conn():
    conn = psycopg.connect(os.environ["DATABASE_URL"], autocommit=True)
    conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
    register_vector(conn)
    return conn


def init_schema(conn, dim: int):
    dim = int(dim)  # розмірність потрапляє в SQL-текст, тому лише ціле число
    conn.execute(f"""
        CREATE TABLE IF NOT EXISTS chunks (
            id           serial PRIMARY KEY,
            chunk_id     uuid  NOT NULL,
            content      text NOT NULL,
            model        text NOT NULL,
            embedding    vector({dim}) NOT NULL,
            created_at   timestamptz NOT NULL DEFAULT now(),
            UNIQUE (chunk_id)
        )
    """)


def reset_db():
    """
    - повністю очищає таблицю chunks;
    - скидає лічильник id (наступний запис знову отримає ID 1).
    """
    conn = get_conn()
    with conn.transaction():
        conn.execute("TRUNCATE chunks RESTART IDENTITY")


@dataclass
class Hit:
    id: int
    chunk_id: str
    content: str
    distance: float

    @property
    def similarity(self) -> float:
        return 1 - self.distance


def retrieve(query: str) -> list:
    """Пошук k найближчих до запиту (query) фрагментів. Якщо задано max_distance - відсікає надто далекі."""
    conn = get_conn()
    qv = embed_texts([query], "query")[0]

    params = [qv, qv, RagSettings.K]

    with conn.transaction():
        rows = conn.execute(
            f"""
            SELECT id, chunk_id, content, embedding <=> %s AS distance
            FROM chunks
            ORDER BY embedding <=> %s
            LIMIT %s
            """,
            params,
        ).fetchall()

    hits = [Hit(*r) for r in rows]
    if RagSettings.MAX_DISTANCE is not None:
        hits = [h for h in hits if h.distance <= RagSettings.MAX_DISTANCE]
    return [h.chunk_id for h in hits]


def embed_all_notes(notes):
    """отримання embeddings для notes та запис embeddings в бд"""

    # повертає embeddings для всіх notes
    # Використовує кеш
    vecs = embed_texts([n["title"] + ("\n" + n["text"] if n["text"] else '') for n in notes], "document")

    # Підключення до бази та створення таблиці
    conn = get_conn()

    # vecs.shape[1] - Це отримання розмірності embedding-вектора (1024)
    init_schema(conn, vecs.shape[1])

    # Запис фрагментів у базу
    with conn.transaction():
        for n, v in zip(notes, vecs):
            # ON CONFLICT - якщо такого фрагмента ще немає — створює новий запис, якщо є - оновлює дані
            # EXCLUDED — це спеціальне позначення PostgreSQL для значень, які ми намагалися вставити
            # означає: заміни старий content на новий текст, який ми передали через INSERT
            conn.execute(
                """
                INSERT INTO chunks (chunk_id, content, model, embedding)
                VALUES (%s, %s, %s, %s)
                ON CONFLICT (chunk_id) DO UPDATE SET
                    content = EXCLUDED.content,
                    model = EXCLUDED.model,
                    embedding = EXCLUDED.embedding
                """,
                (str(n["id"]), n["title"] + ("\n" + n["text"] if n["text"] else ''), VoyageaiSettings.MODEL, v),
            )


def get_notes(notes, query: str) -> list | None:
    """повертає нотатки зі списку notes (QuerySet), що відповідають запиту query"""

    # чистимо бд, щоб не шукати серед нотаток, які залишились з попередніх запитів
    # вектори для нотаток кешуються, тому зайвих запитів не буде
    reset_db()

    embed_all_notes(notes)

    return retrieve(query)
