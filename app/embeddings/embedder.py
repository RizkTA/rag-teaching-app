import os
import threading
from functools import lru_cache

print("🔥 EMBEDDER.PY IMPORT START", flush=True)

# ============================================================
# FORCE CPU
# ============================================================
os.environ["CUDA_VISIBLE_DEVICES"] = ""

from fastembed import TextEmbedding

_EMBED_LOCK = threading.Lock()
MODEL_NAME = "BAAI/bge-small-en-v1.5"


# ============================================================
# FASTEMBED SINGLETON — LAZY LOADING
# ============================================================
@lru_cache(maxsize=1)
def get_embedder():
    print("🔥 Creating FastEmbed singleton...", flush=True)
    try:
        model = TextEmbedding(
            model_name=MODEL_NAME,
            providers=["CPUExecutionProvider"],
        )
        print("🔥 FastEmbed singleton ready", flush=True)
        return model
    except Exception as e:
        print("❌ FASTEMBED INITIALIZATION FAILED:", str(e), flush=True)
        raise


# ============================================================
# TEXT SANITIZATION
# ============================================================
def sanitize_text(x):
    if x is None:
        return ""

    if isinstance(x, str):
        return x.strip()

    if isinstance(x, list):
        cleaned = []
        for item in x:
            if isinstance(item, list):
                cleaned.extend(str(v) for v in item if v is not None)
            elif item is not None:
                cleaned.append(str(item))
        return " ".join(cleaned).strip()

    return str(x).strip()


# ============================================================
# EMBEDDING
# ============================================================
def embed_texts(texts, batch_size=32):
    if not texts:
        print("⚠️ embed_texts() received empty input", flush=True)
        return []

    cleaned_texts = [t for t in (sanitize_text(text) for text in texts) if t]

    if not cleaned_texts:
        print("⚠️ No valid text available for embedding", flush=True)
        return []

    print(f"🔥 EMBEDDING {len(cleaned_texts)} TEXTS", flush=True)

    try:
        with _EMBED_LOCK:
            model = get_embedder()
            vectors = [
                vector.tolist()
                for vector in model.embed(cleaned_texts, batch_size=batch_size)
            ]

        print(f"🔥 EMBEDDING COMPLETE: {len(vectors)} VECTORS", flush=True)
        return vectors
    except Exception as e:
        print("❌ EMBEDDING FAILED:", str(e), flush=True)
        raise