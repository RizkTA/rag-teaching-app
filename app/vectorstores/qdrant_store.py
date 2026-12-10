import time
from httpx import ConnectError
from qdrant_client import QdrantClient
from qdrant_client.http.exceptions import ResponseHandlingException
from qdrant_client.models import (
    VectorParams,
    Distance,
    PointStruct,
    PayloadSchemaType,
    Filter,
    FieldCondition,
    MatchValue,
)

from app.config import QDRANT_API_KEY

UPLOADED_FILES_COLLECTION = "uploaded_files"
TRANSIENT_QDRANT_ERRORS = (ResponseHandlingException, ConnectError, OSError)


class QdrantStore:
    def __init__(self, url, collection_name, embed_dim, timeout=120, max_retries=3):
        self.url = url
        self.api_key = QDRANT_API_KEY
        self.collection_name = collection_name
        self.embed_dim = embed_dim
        self.timeout = timeout
        self.max_retries = max_retries

        print("=" * 70)
        print("🔥 CONNECTING TO QDRANT")
        print("QDRANT URL:", repr(self.url))
        print("API KEY EXISTS:", bool(self.api_key))
        print("=" * 70)

        self.client = self._create_client()
        self._run_with_retry(self.client.get_collections)
        print("✅ Connected to Qdrant")

        self._ensure_collection(self.collection_name, self.embed_dim)
        self._ensure_collection(UPLOADED_FILES_COLLECTION, 1)

        self.ensure_indexes(self.collection_name)
        self.ensure_indexes(UPLOADED_FILES_COLLECTION)

    def _create_client(self):
        return QdrantClient(
            url=self.url,
            api_key=self.api_key,
            timeout=self.timeout,
        )

    def _reconnect(self):
        try:
            self.client.close()
        except Exception:
            pass
        self.client = self._create_client()

    def _run_with_retry(self, fn, *args, **kwargs):
        last_exc = None
        for attempt in range(self.max_retries):
            try:
                return fn(*args, **kwargs)
            except TRANSIENT_QDRANT_ERRORS as exc:
                last_exc = exc
                print(f"⚠️ Qdrant transient error on attempt {attempt + 1}/{self.max_retries}: {exc}")
                self._reconnect()
                if attempt < self.max_retries - 1:
                    time.sleep(0.25 * (2 ** attempt))
        raise last_exc

    def ensure_indexes(self, collection_name):
        indexes = [
            ("file_hash", PayloadSchemaType.KEYWORD),
            ("filename", PayloadSchemaType.KEYWORD),
            ("status", PayloadSchemaType.KEYWORD),
            ("date", PayloadSchemaType.KEYWORD),
        ]

        for field_name, schema in indexes:
            try:
                self._run_with_retry(
                    self.client.create_payload_index,
                    collection_name=collection_name,
                    field_name=field_name,
                    field_schema=schema,
                )
                print(f"✅ Index ready: {field_name}")
            except Exception as e:
                print(f"ℹ️ Index check ({field_name}): {e}")

    def _ensure_collection(self, collection_name, vector_size):
        collections = self._run_with_retry(self.client.get_collections)
        existing = {c.name for c in collections.collections}

        if collection_name in existing:
            print(f"✅ Collection '{collection_name}' already exists")
            return

        print(f"🔥 Creating collection '{collection_name}'")
        self._run_with_retry(
            self.client.create_collection,
            collection_name=collection_name,
            vectors_config=VectorParams(
                size=vector_size,
                distance=Distance.COSINE,
            ),
        )
        print(f"✅ Collection '{collection_name}' created")

    def delete_by_filename(self, filename):
        self._run_with_retry(
            self.client.delete,
            collection_name=self.collection_name,
            points_selector=Filter(
                must=[
                    FieldCondition(
                        key="filename",
                        match=MatchValue(value=filename),
                    )
                ]
            ),
            wait=True,
        )
        print("✅ Deleted:", filename)

    def delete_by_file_hash(self, file_hash):
        self._run_with_retry(
            self.client.delete,
            collection_name=self.collection_name,
            points_selector=Filter(
                must=[
                    FieldCondition(
                        key="file_hash",
                        match=MatchValue(value=file_hash),
                    )
                ]
            ),
            wait=True,
        )
        print(f"✅ Deleted vectors for hash: {file_hash}")

    def upsert(self, ids, vectors, payloads, batch_size=32):
        for i in range(0, len(ids), batch_size):
            points = [
                PointStruct(
                    id=ids[j],
                    vector=vectors[j],
                    payload=payloads[j],
                )
                for j in range(i, min(i + batch_size, len(ids)))
            ]
            self._run_with_retry(
                self.client.upsert,
                collection_name=self.collection_name,
                points=points,
            )
        print("✅ Upsert completed")

    def search(self, query_vector, top_k=5, language=None, with_vectors=False):
        query_filter = None
        if language:
            query_filter = Filter(
                must=[
                    FieldCondition(
                        key="language",
                        match=MatchValue(value=language),
                    )
                ]
            )

        results = self._run_with_retry(
            self.client.query_points,
            collection_name=self.collection_name,
            query=query_vector,
            limit=top_k,
            query_filter=query_filter,
            with_payload=True,
            with_vectors=with_vectors,
        )

        points = getattr(results, "points", []) or []
        return [
            {
                "id": r.id,
                "score": float(r.score),
                "payload": r.payload,
                "vector": r.vector,
            }
            for r in points
        ]

    def delete_all(self):
        self._run_with_retry(
            self.client.delete_collection,
            collection_name=self.collection_name,
        )
        print("✅ Collection deleted")

        self._run_with_retry(
            self.client.create_collection,
            collection_name=self.collection_name,
            vectors_config=VectorParams(
                size=self.embed_dim,
                distance=Distance.COSINE,
            ),
        )
        print("✅ Empty collection recreated")