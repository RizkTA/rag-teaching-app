from functools import lru_cache


@lru_cache(maxsize=1)
def get_store():
    from app.config import EMBED_DIM, QDRANT_COLLECTION, QDRANT_URL
    from app.vectorstores.qdrant_store import QdrantStore

    return QdrantStore(
        url=QDRANT_URL,
        collection_name=QDRANT_COLLECTION,
        embed_dim=EMBED_DIM,
    )


def reset_store():
    get_store.cache_clear()