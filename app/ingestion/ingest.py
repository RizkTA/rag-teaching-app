import os
import uuid
import hashlib
import gc
import traceback
import ctypes
import time

print("🔥 INGEST.PY IMPORT START", flush=True)


# ============================================================
# IMPORTS
# ============================================================

from app.ingestion.chunker import (
    chunk_text,
    stream_chunks
)

from .pdf_stream import stream_pdf_pages

from pypdf import PdfReader

from qdrant_client.models import (
    Filter,
    FieldCondition,
    MatchValue
)

from app.config import (
    QDRANT_URL,
    QDRANT_COLLECTION,
    EMBED_DIM
)

from app.jobs import update_job

from app.vectorstores.qdrant_store import QdrantStore
from app.vectorstores.vector_upsert import VectorUpsert

import psutil

import fitz
import pytesseract

from PIL import Image


# ============================================================
# CONFIGURATION
# ============================================================

print(
    f"CONFIG QDRANT_URL = {QDRANT_URL}",
    flush=True
)

print(
    f"CONFIG COLLECTION = {QDRANT_COLLECTION}",
    flush=True
)

print(
    f"CONFIG EMBED_DIM = {EMBED_DIM}",
    flush=True
)


# ============================================================
# MEMORY DIAGNOSTICS
# ============================================================

def mem(label):

    try:

        process = psutil.Process()

        rss_mb = (
            process.memory_info().rss
            / 1024
            / 1024
        )

        print(
            f"🧠 {label}: {rss_mb:.1f} MB",
            flush=True
        )

        return rss_mb

    except Exception as e:

        print(
            f"⚠️ Memory check failed: {e}",
            flush=True
        )

        return None


# ============================================================
# MEMORY CLEANUP
# ============================================================

def cleanup_memory():

    try:
        gc.collect()
    except Exception:
        pass

    # Linux only
    try:

        ctypes.CDLL(
            "libc.so.6"
        ).malloc_trim(0)

    except Exception:
        pass


# ============================================================
# SINGLETONS
# ============================================================

_store = None
_upserter = None


# ============================================================
# QDRANT STORE
# ============================================================

def get_store():

    global _store

    print(
        "STORE STEP 1",
        flush=True
    )

    if _store is None:

        print(
            "STORE STEP 2 - Creating QdrantStore",
            flush=True
        )

        mem("BEFORE QDRANT STORE")

        _store = QdrantStore(
            QDRANT_URL,
            QDRANT_COLLECTION,
            EMBED_DIM
        )

        mem("AFTER QDRANT STORE")

        print(
            "STORE STEP 3 - QdrantStore ready",
            flush=True
        )

    else:

        print(
            "STORE ALREADY INITIALIZED",
            flush=True
        )

    return _store


# ============================================================
# VECTOR UPSERTER
# ============================================================

def get_upserter():

    global _upserter

    if _upserter is None:

        print(
            "🔥 Creating VectorUpsert",
            flush=True
        )

        _upserter = VectorUpsert(
            get_store()
        )

        print(
            "🔥 VectorUpsert ready",
            flush=True
        )

    else:

        print(
            "UPSERTER ALREADY INITIALIZED",
            flush=True
        )

    return _upserter


# ============================================================
# FILE HASH
# ============================================================

def get_file_hash(path: str) -> str:

    sha = hashlib.sha256()

    with open(path, "rb") as f:

        while True:

            chunk = f.read(8192)

            if not chunk:
                break

            sha.update(chunk)

    return sha.hexdigest()


# ============================================================
# CLEAN TEXT
# ============================================================

def clean_text(text):

    if text is None:

        return ""

    if isinstance(text, list):

        text = " ".join(
            map(str, text)
        )

    return (
        str(text)
        .replace("â", "-")
        .replace("Â", "")
        .replace("\n", " ")
        .strip()
    )


# ============================================================
# CODE DETECTION
# ============================================================

def is_code_chunk(text: str) -> bool:

    indicators = [

        "#include",
        "include",
        "cout",
        "printf",
        "def ",
        "class ",
        "return",
        "{",
        "}",
        ";"
    ]

    text_lower = text.lower()

    return any(
        token.lower() in text_lower
        for token in indicators
    )


# ============================================================
# DUPLICATE CHECK
# ============================================================

def file_exists(store, file_hash):

    try:

        print(
            "🔎 Checking whether file already exists...",
            flush=True
        )

        records, _ = store.client.scroll(

            collection_name=QDRANT_COLLECTION,

            scroll_filter=Filter(

                must=[

                    FieldCondition(

                        key="file_hash",

                        match=MatchValue(
                            value=file_hash
                        )
                    )
                ]
            ),

            limit=5,

            with_payload=True
        )

        print(
            "HASH LOOKUP:",
            file_hash,
            flush=True
        )

        print(
            "MATCHES FOUND:",
            len(records),
            flush=True
        )

        for r in records:

            print(
                "MATCH PAYLOAD:",
                r.payload,
                flush=True
            )

        return len(records) > 0

    except Exception as e:

        print(
            "❌ Duplicate check failed:",
            str(e),
            flush=True
        )

        traceback.print_exc()

        return False


# ============================================================
# MAIN INGEST
# ============================================================

def ingest_file(
    path: str,
    filename: str,
    replace_existing=True,
    job_id=None
):

    start = time.time()

    total_chunks = 0
    pages_processed = 0

    print("=" * 80, flush=True)

    print(
        f"🔥 INGEST START: {filename}",
        flush=True
    )

    print(
        f"📁 PATH: {path}",
        flush=True
    )

    print("=" * 80, flush=True)

    mem("MEMORY AT INGEST START")

    # ========================================================
    # JOB INITIALIZATION
    # ========================================================

    if job_id:

        update_job(

            job_id,

            progress=1,

            stage="Initializing upload..."
        )

    try:

        # ====================================================
        # QDRANT STORE
        # ====================================================

        print(
            "🔥 Getting Qdrant store...",
            flush=True
        )

        store = get_store()

        mem("MEMORY AFTER QDRANT STORE")

        # ====================================================
        # FILE HASH
        # ====================================================

        print(
            "🔥 Calculating file hash...",
            flush=True
        )

        file_hash = get_file_hash(path)

        if not file_hash:

            raise Exception(
                "Failed to generate file hash"
            )

        print(
            "FILE HASH:",
            file_hash,
            flush=True
        )

        # ====================================================
        # DUPLICATE CHECK
        # ====================================================

        if job_id:

            update_job(

                job_id,

                progress=5,

                stage="Checking for duplicates..."
            )

        exists = file_exists(
            store,
            file_hash
        )

        print(
            "FILE EXISTS:",
            exists,
            flush=True
        )

        print(
            "REPLACE EXISTING:",
            replace_existing,
            flush=True
        )

        # ====================================================
        # EXISTING FILE
        # ====================================================

        if exists:

            if replace_existing:

                if job_id:

                    update_job(

                        job_id,

                        progress=8,

                        stage="Removing previous version..."
                    )

                print(
                    "♻ Removing existing vectors",
                    flush=True
                )

                store.delete_by_file_hash(
                    file_hash
                )

                time.sleep(1)

                cleanup_memory()

                mem(
                    "MEMORY AFTER DELETE"
                )

            else:

                elapsed = round(
                    time.time() - start,
                    1
                )

                print(
                    "⚠️ File already exists - skipping",
                    flush=True
                )

                return {

                    "status": "ok",

                    "filename": filename,

                    "file_hash": file_hash,

                    "chunks": total_chunks,

                    "pages": pages_processed,

                    "elapsed": elapsed
                }

        # ====================================================
        # FILE TYPE
        # ====================================================

        suffix = os.path.splitext(
            filename
        )[1].lower()

        print(
            f"📄 FILE TYPE: {suffix}",
            flush=True
        )

        total_chunks = 0

        # ====================================================
        # PDF
        # ====================================================

        if suffix == ".pdf":

            if job_id:

                update_job(

                    job_id,

                    progress=10,

                    stage="Reading PDF..."
                )

            print(
                "📄 Streaming PDF",
                flush=True
            )

            chunk_id = 0

            # ------------------------------------------------
            # PAGE STREAM
            # ------------------------------------------------

            for page_num, page_text in enumerate(

                stream_pdf_pages(path),

                start=1

            ):

                pages_processed = page_num

                print("=" * 60, flush=True)

                print(
                    f"PAGE {page_num}",
                    flush=True
                )

                print("=" * 60, flush=True)

                mem(
                    f"MEMORY START PAGE {page_num}"
                )

                # ============================================
                # JOB PROGRESS
                # ============================================

                if job_id:

                    progress = min(

                        10 + page_num * 2,

                        40
                    )

                    update_job(

                        job_id,

                        progress=progress,

                        stage=f"Processing page {page_num}"
                    )

                # ============================================
                # CLEAN PAGE
                # ============================================

                page_text = clean_text(
                    page_text
                )

                if not page_text:

                    print(
                        "⚠️ Empty page",
                        flush=True
                    )

                    cleanup_memory()

                    continue

                print(
                    f"📄 Page characters: {len(page_text)}",
                    flush=True
                )

                # ============================================
                # CHUNKS
                # ============================================

                structured = []

                estimated_chunks = 0

                print(
                    "✂️ Starting chunking...",
                    flush=True
                )

                for chunk in stream_chunks(

                    page_text,

                    job_id=job_id
                ):

                    estimated_chunks += 1

                    if not chunk:

                        continue

                    chunk = str(
                        chunk
                    ).strip()

                    if not chunk:

                        continue

                    structured.append({

                        "id": str(
                            uuid.uuid4()
                        ),

                        "text": chunk,

                        "source": filename,

                        "chunk_id": chunk_id,

                        "language": "text",

                        "topic": "general",

                        "metadata": {

                            "file_hash":
                                file_hash,

                            "filename":
                                filename,

                            "page":
                                page_num,

                            "is_code":
                                is_code_chunk(
                                    chunk
                                )
                        }
                    })

                    chunk_id += 1

                print(
                    f"✂️ CHUNKS CREATED: {len(structured)}",
                    flush=True
                )

                mem(
                    f"MEMORY BEFORE UPSERT PAGE {page_num}"
                )

                # ============================================
                # UPSERT
                # ============================================

                if structured:

                    print(
                        f"🔥 Uploading {len(structured)} chunks",
                        flush=True
                    )

                    if job_id:

                        update_job(

                            job_id,

                            stage=(
                                f"Embedding page "
                                f"{page_num}"
                            ),

                            chunks=chunk_id,

                            progress=min(
                                80,
                                55 + estimated_chunks
                            )
                        )

                    # ----------------------------------------
                    # THIS IS WHERE FASTEMBED WILL LAZY-LOAD
                    # ----------------------------------------

                    print(
                        "🔥 Calling VectorUpsert...",
                        flush=True
                    )

                    get_upserter().upsert_chunks(

                        structured,

                        job_id=job_id
                    )

                    print(
                        f"✅ PAGE {page_num} UPSERT COMPLETE",
                        flush=True
                    )

                    total_chunks += len(
                        structured
                    )

                else:

                    print(
                        f"⚠️ No chunks generated for page {page_num}",
                        flush=True
                    )

                # ============================================
                # MEMORY AFTER UPSERT
                # ============================================

                mem(
                    f"MEMORY AFTER UPSERT PAGE {page_num}"
                )

                # ============================================
                # FREE MEMORY
                # ============================================

                del structured
                del page_text

                cleanup_memory()

                mem(
                    f"MEMORY AFTER CLEANUP PAGE {page_num}"
                )

                # ============================================
                # PERIODIC MEMORY REPORT
                # ============================================

                if page_num % 10 == 0:

                    mem(
                        f"MEMORY AFTER PAGE {page_num}"
                    )

            print(
                "📄 PDF STREAM COMPLETE",
                flush=True
            )

        # ====================================================
        # TXT / MARKDOWN
        # ====================================================

        elif suffix in [".txt", ".md"]:

            pages_processed = 1

            if job_id:

                update_job(

                    job_id,

                    progress=10,

                    stage="Reading text file..."
                )

            print(
                "📄 Reading text/markdown file",
                flush=True
            )

            with open(

                path,

                "r",

                encoding="utf-8",

                errors="ignore"

            ) as f:

                text = f.read()

            print(
                f"📄 Characters read: {len(text)}",
                flush=True
            )

            text = clean_text(text)

            print(
                "✂️ Chunking text file...",
                flush=True
            )

            chunks = chunk_text(

                text,

                job_id=job_id
            )

            structured = []

            for i, chunk in enumerate(chunks):

                if not chunk:

                    continue

                chunk = str(
                    chunk
                ).strip()

                if not chunk:

                    continue

                structured.append({

                    "id": str(
                        uuid.uuid4()
                    ),

                    "text": chunk,

                    "source": filename,

                    "chunk_id": i,

                    "language": "text",

                    "topic": "general",

                    "metadata": {

                        "file_hash":
                            file_hash,

                        "filename":
                            filename,

                        "is_code":
                            is_code_chunk(
                                chunk
                            )
                    }
                })

            print(
                f"✂️ CHUNKS CREATED: {len(structured)}",
                flush=True
            )

            if not structured:

                return {

                    "status": "error",

                    "message":
                        "No valid chunks generated"
                }

            mem(
                "MEMORY BEFORE TEXT UPSERT"
            )

            print(
                f"🔥 Uploading {len(structured)} text chunks",
                flush=True
            )

            get_upserter().upsert_chunks(

                structured,

                job_id=job_id
            )

            total_chunks = len(
                structured
            )

            print(
                "✅ TEXT UPSERT COMPLETE",
                flush=True
            )

            del structured
            del chunks
            del text

            cleanup_memory()

            mem(
                "MEMORY AFTER TEXT CLEANUP"
            )

        # ====================================================
        # UNSUPPORTED
        # ====================================================

        else:

            print(
                f"❌ Unsupported file type: {suffix}",
                flush=True
            )

            return {

                "status": "error",

                "message":
                    f"Unsupported file type: {suffix}"
            }

        # ====================================================
        # COMPLETE
        # ====================================================

        print("=" * 80, flush=True)

        print(
            "INGEST COMPLETE",
            flush=True
        )

        print(
            "FILENAME:",
            filename,
            flush=True
        )

        print(
            "TOTAL PAGES:",
            pages_processed,
            flush=True
        )

        print(
            "TOTAL CHUNKS:",
            total_chunks,
            flush=True
        )

        print("=" * 80, flush=True)

        elapsed = round(
            time.time() - start,
            1
        )

        mem(
            "FINAL MEMORY"
        )

        if job_id:

            update_job(

                job_id,

                progress=100,

                stage="Completed",

                pages=pages_processed,

                chunks=total_chunks,

                elapsed=elapsed
            )

        return {

            "status": "ok",

            "filename": filename,

            "file_hash": file_hash,

            "chunks": total_chunks,

            "pages": pages_processed,

            "elapsed": elapsed
        }

    # ========================================================
    # ERROR HANDLING
    # ========================================================

    except Exception as e:

        print("=" * 80, flush=True)

        print(
            "❌ INGEST ERROR",
            flush=True
        )

        print(
            "ERROR:",
            str(e),
            flush=True
        )

        print("=" * 80, flush=True)

        traceback.print_exc()

        mem(
            "MEMORY AT INGEST ERROR"
        )

        if job_id:

            try:

                update_job(

                    job_id,

                    progress=100,

                    stage=f"Failed: {e}"
                )

            except Exception as job_error:

                print(
                    "❌ Failed to update job:",
                    job_error,
                    flush=True
                )

        cleanup_memory()

        return {

            "status": "error",

            "message": str(e)
        }