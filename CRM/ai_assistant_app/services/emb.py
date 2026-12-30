import hashlib
import json
import logging

import numpy as np
import voyageai
from dotenv import load_dotenv

from .agent_settings import VoyageaiSettings, CACHE_DIR, BudgetVoyageai

load_dotenv()
logger = logging.getLogger('VoyageAi')


CACHE_FILE = CACHE_DIR / "embeddings.json"
_cache = json.loads(CACHE_FILE.read_text()) if CACHE_FILE.exists() else {}

vo = voyageai.Client(max_retries=3)


def _key(text: str, input_type: str | None) -> str:
    # створення ключа, який дозволяє легко шукати вектори в хеші
    # ключ залежить не тільки від тексту, а і від input_type та моделі
    # кеш дозволяє уникнути зайвих запитів
    return hashlib.sha256(f"{VoyageaiSettings.MODEL}|{input_type}|{text}".encode()).hexdigest()


def embed_texts(texts: list[str], input_type: str | None) -> dict:
    """
    Повертає матрицю векторів np.ndarray (len(texts) x розмірність).
    Використовує кеш і пакети.
    Якщо вартість запитів вийшла за рамки б'юджету - поверне all_texts_embedded=False
    """
    keys = [_key(t, input_type) for t in texts]
    missing = [i for i, k in enumerate(keys) if k not in _cache]

    # Генерація embeddings пакетами

    all_texts_embedded = True
    total_tokens = 0
    for start in range(0, len(missing), VoyageaiSettings.BATCH_SIZE):
        # Отримання індексів поточного пакета
        idx = missing[start:start + VoyageaiSettings.BATCH_SIZE]

        # Формування списку текстів
        # Тепер із початкового списку дістаємо лише ті тексти, які потрібно відправити до API.
        batch = [texts[i] for i in idx]

        # Відправлення запиту
        # У відповідь отримуємо об'єкт із результатами генерації.
        result = vo.embed(batch, model=VoyageaiSettings.MODEL, input_type=input_type)

        # Збереження результатів у кеш
        # зберігаємо зв'язок між текстом (через його хеш [idx]) та отриманим вектором [embeddings].
        for i, emb in zip(idx, result.embeddings):
            _cache[keys[i]] = emb

        # підрахунок вартості запиту
        total_tokens += result.total_tokens
        cost = result.total_tokens * VoyageaiSettings.PRICE_PER_1M / 1_000_000
        VoyageaiSettings.cost.cost_voyageai += cost

        if VoyageaiSettings.cost.cost_voyageai >= BudgetVoyageai.max_cost_usd:
            logger.warning("Budget: exceeded max_cost_usd")
            all_texts_embedded = False
            break

    if missing:
        # Якщо були тексти, яких не було в кеші, записуємо оновлений словник у JSON-файл.
        CACHE_FILE.write_text(json.dumps(_cache))

    cost = VoyageaiSettings.cost.cost_voyageai
    logger.info(
        "type=%s texts=%d cache=%d api=%d tokens=%d cost=$%.6f",
        input_type, len(texts), len(texts) - len(missing), len(missing), total_tokens, cost,
    )

    # Формування матриці та нормалізація

    # Створення матриці
    # Дістаємо всі embeddings із кешу в початковому порядку текстів і перетворюємо їх на NumPy-масив.
    matrix = np.array([_cache[k] for k in keys])

    return {
        "matrix": matrix,
        "all_texts_embedded": all_texts_embedded,
    }
