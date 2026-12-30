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


def get_query_emb(query: str):
    """Отримання матриці векторів для запиту (query)."""
    return embed_texts([query], "query")["matrix"][0]


def retrieve(qv, k: int) -> list:
    """
    Пошук k найближчих до запиту фрагментів.
    qv - матриця векторів для запиту.
    """
    conn = get_conn()
    params = [qv, qv, k]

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


def embed_all_notes(notes) -> bool:
    """
    отримання embeddings для notes та запис embeddings в бд
    якщо вартість запитів вийшла за рамки б'юджету - поверне False
    якщо отримано вектори для всіх нотаток - True
    """

    # повертає embeddings для всіх notes
    # Використовує кеш
    embed = embed_texts([n["title"] + ("\n" + n["text"] if n["text"] else '') for n in notes], "document")
    vecs = embed["matrix"]
    all_texts_embedded = embed["all_texts_embedded"]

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

    return all_texts_embedded


def embed_all_deals(deals) -> bool:
    """
    отримання embeddings для deals та запис embeddings в бд
    якщо вартість запитів вийшла за рамки б'юджету - поверне False
    якщо отримано вектори для всіх угод - True
    """

    # повертає embeddings для всіх deals
    # Використовує кеш
    embed = embed_texts(
        [d["name"] + "\n" + d["pipeline__name"] +
         ("\n" + d["product__name"] if d["product__name"] else '') +
         ("\n" + d["description"] if d["description"] else '') for d in deals],
        "document",
    )
    vecs = embed["matrix"]
    all_texts_embedded = embed["all_texts_embedded"]

    # Підключення до бази та створення таблиці
    conn = get_conn()

    # vecs.shape[1] - Це отримання розмірності embedding-вектора (1024)
    init_schema(conn, vecs.shape[1])

    # Запис фрагментів у базу
    with conn.transaction():
        for d, v in zip(deals, vecs):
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
                (
                    str(d["id"]),
                    (d["name"] + "\n" + d["pipeline__name"] +
                     ("\n" + d["product__name"] if d["product__name"] else '') +
                     ("\n" + d["description"] if d["description"] else '')),
                    VoyageaiSettings.MODEL,
                    v,
                ),
            )

    return all_texts_embedded


def embed_all_activities(activities) -> bool:
    """
    отримання embeddings для activities та запис embeddings в бд
    якщо вартість запитів вийшла за рамки б'юджету - поверне False
    якщо отримано вектори для всіх activities - True
    """

    # повертає embeddings для всіх activities
    # Використовує кеш
    embed = embed_texts(
        [a["title"] + "\n" +
         ("\n" + a["description"] if a["description"] else '') +
         ("\n" + a["outcome"] if a["outcome"] else '') for a in activities],
        "document",
    )
    vecs = embed["matrix"]
    all_texts_embedded = embed["all_texts_embedded"]

    # Підключення до бази та створення таблиці
    conn = get_conn()

    # vecs.shape[1] - Це отримання розмірності embedding-вектора (1024)
    init_schema(conn, vecs.shape[1])

    # Запис фрагментів у базу
    with conn.transaction():
        for a, v in zip(activities, vecs):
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
                (
                    str(a["id"]),
                    (a["title"] + "\n" +
                     ("\n" + a["description"] if a["description"] else '') +
                     ("\n" + a["outcome"] if a["outcome"] else '')),
                    VoyageaiSettings.MODEL,
                    v,
                ),
            )

    return all_texts_embedded


def get_notes(notes, query: str) -> dict | None:
    """
    повертає dict, де notes - нотатки зі списку notes (QuerySet), що відповідають запиту query
    якщо вартість запитів вийшла за рамки б'юджету - поверне all_notes_embedded=False
    якщо отримано вектори для всіх notes - all_notes_embedded=True
    """

    # чистимо бд, щоб не шукати серед нотаток, які залишились з попередніх запитів
    # вектори для нотаток кешуються, тому зайвих запитів не буде
    reset_db()

    # спочатку отримуємо матрицю для запиту,
    # щоб у разі перевищення ліміту витрат, при отримані векторів нотаток, ми мали вектор запиту
    qv = get_query_emb(query)

    all_notes_embedded = embed_all_notes(notes)

    return {
        "notes": retrieve(qv, RagSettings.K_NOTES),
        "all_notes_embedded": all_notes_embedded,
    }


def get_deals(deals, query: str) -> dict | None:
    """
    повертає dict, де deals - угоди зі списку deals (QuerySet), що відповідають запиту query
    якщо вартість запитів вийшла за рамки б'юджету - поверне all_deals_embedded=False
    якщо отримано вектори для всіх deals - all_deals_embedded=True
    """

    # чистимо бд, щоб не шукати серед угод, які залишились з попередніх запитів
    # вектори для угод кешуються, тому зайвих запитів не буде
    reset_db()
    qv = get_query_emb(query)

    all_deals_embedded = embed_all_deals(deals)

    return {
        "deals": retrieve(qv, RagSettings.K_DEALS),
        "all_deals_embedded": all_deals_embedded,
    }


def get_activities(activities, query: str) -> dict | None:
    """
    повертає dict, де activities - активності зі списку deals (QuerySet), що відповідають запиту query
    якщо вартість запитів вийшла за рамки б'юджету - поверне all_activities_embedded=False
    якщо отримано вектори для всіх activities - all_activities_embedded=True
    """

    reset_db()
    qv = get_query_emb(query)

    all_activities_embedded = embed_all_activities(activities)

    return {
        "activities": retrieve(qv, RagSettings.K_ACTIVITIES),
        "all_activities_embedded": all_activities_embedded,
    }
