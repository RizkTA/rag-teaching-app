
import os
from dotenv import load_dotenv

# Load environment variables from .env
load_dotenv()

# =========================
# GROQ
# =========================
GROQ_API_KEY = os.getenv("GROQ_API_KEY")

# =========================
# QDRANT
# =========================
QDRANT_URL = os.getenv("QDRANT_URL", "").strip().rstrip("/")
QDRANT_API_KEY = os.getenv("QDRANT_API_KEY", "").strip()
QDRANT_COLLECTION = os.getenv("QDRANT_COLLECTION", "docs").strip()

# =========================
# EMBEDDINGS
# =========================
EMBED_DIM = int(os.getenv("EMBED_DIM", "384"))
EMBED_MODEL = os.getenv(
    "EMBED_MODEL",
    "sentence-transformers/all-MiniLM-L6-v2"
)

# =========================
# VALIDATION
# =========================
if not QDRANT_URL:
    raise ValueError("QDRANT_URL is missing from .env")

if not QDRANT_API_KEY:
    raise ValueError("QDRANT_API_KEY is missing from .env")

if EMBED_DIM != 384:
    print(f"WARNING: EMBED_DIM is {EMBED_DIM}; verify it matches your embedding model.")

# =========================
# DEBUG
# =========================
print("CONFIG QDRANT_URL =", QDRANT_URL)
print("CONFIG COLLECTION =", QDRANT_COLLECTION)
print("CONFIG EMBED_DIM =", EMBED_DIM)
print("CONFIG EMBED_MODEL =", EMBED_MODEL)
print("CONFIG QDRANT_API_KEY EXISTS =", bool(QDRANT_API_KEY))
