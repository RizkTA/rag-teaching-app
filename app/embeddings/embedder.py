import os
from functools import lru_cache

print("🔥 EMBEDDER.PY IMPORT START", flush=True)

# ============================================================
# FORCE CPU
# ============================================================

os.environ["CUDA_VISIBLE_DEVICES"] = ""

# ============================================================
# FASTEMBED
# ============================================================

from fastembed import TextEmbedding


# ============================================================
# FASTEMBED SINGLETON — LAZY LOADING
# ============================================================
#
# IMPORTANT:
# The model is NOT created when this module is imported.
#
# It is created only the first time get_embedder() is called.
#
# @lru_cache(maxsize=1) ensures that the same model instance
# is reused for the lifetime of this Python process.
# ============================================================

@lru_cache(maxsize=1)
def get_embedder():

    print("🔥 Creating FastEmbed singleton...", flush=True)

    try:

        model = TextEmbedding(
            model_name="BAAI/bge-small-en-v1.5",
            providers=["CPUExecutionProvider"]
        )

        print(
            "🔥 FastEmbed singleton ready",
            flush=True
        )

        return model

    except Exception as e:

        print(
            "❌ FASTEMBED INITIALIZATION FAILED:",
            str(e),
            flush=True
        )

        raise


# ============================================================
# TEXT SANITIZATION
# ============================================================

def sanitize_text(x):

    if x is None:
        return ""

    # --------------------------------------------------------
    # Normal string
    # --------------------------------------------------------

    if isinstance(x, str):

        return x.strip()

    # --------------------------------------------------------
    # List
    # --------------------------------------------------------

    if isinstance(x, list):

        cleaned = []

        for item in x:

            # Nested list
            if isinstance(item, list):

                cleaned.extend(
                    str(v)
                    for v in item
                    if v is not None
                )

            else:

                if item is not None:

                    cleaned.append(
                        str(item)
                    )

        return " ".join(cleaned).strip()

    # --------------------------------------------------------
    # Anything else
    # --------------------------------------------------------

    return str(x).strip()


# ============================================================
# EMBEDDING
# ============================================================

def embed_texts(texts):

    if not texts:

        print(
            "⚠️ embed_texts() received empty input",
            flush=True
        )

        return []

    # --------------------------------------------------------
    # Sanitize input
    # --------------------------------------------------------

    cleaned_texts = [
        sanitize_text(text)
        for text in texts
    ]

    # Remove empty strings
    cleaned_texts = [
        text
        for text in cleaned_texts
        if text
    ]

    if not cleaned_texts:

        print(
            "⚠️ No valid text available for embedding",
            flush=True
        )

        return []

    # --------------------------------------------------------
    # Get cached FastEmbed model
    # --------------------------------------------------------

    model = get_embedder()

    print(
        f"🔥 EMBEDDING {len(cleaned_texts)} TEXTS",
        flush=True
    )

    # --------------------------------------------------------
    # Generate embeddings
    # --------------------------------------------------------

    try:

        vectors = list(
            model.embed(cleaned_texts)
        )

        print(
            f"🔥 EMBEDDING COMPLETE: {len(vectors)} VECTORS",
            flush=True
        )

        return [
            vector.tolist()
            for vector in vectors
        ]

    except Exception as e:

        print(
            "❌ EMBEDDING FAILED:",
            str(e),
            flush=True
        )

        raise

