import os
import subprocess
import tempfile
import threading
import traceback
from fastapi import FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from groq import Groq
import psutil
from pydantic import BaseModel
from qdrant_client import QdrantClient
from qdrant_client.http.models import PayloadSchemaType

from app.history import (
    delete_uploaded_file,
    get_uploaded_files,
    load_history,
    save_history,
    save_uploaded_file,
)
from app.ingestion.chunker import stream_chunks
from app.ingestion.ingest import ingest_file
from app.jobs import (
    create_job,
    delete_job,
    fail_job,
    finish_job,
    get_job,
    list_jobs,
    update_job,
)
from app.llm.streaming import stream_answer
from app.rag.fusion_rag import fusion_search
from app.vectorstores.store_provider import get_store

print(
    "MEMORY MB:",
    round(psutil.Process(os.getpid()).memory_info().rss / 1024 / 1024, 2),
)
print("🔥 MAIN.PY LOADED")

try:
    import multipart

    print("🔥 MULTIPART OK")
    print("🔥 VERSION:", multipart.__version__)
except Exception as e:
    print("❌ MULTIPART FAILED")
    print(e)

app = FastAPI()


class QueryRequest(BaseModel):
    q: str


@app.middleware("http")
async def log_every_request(request: Request, call_next):
    print("🔥 REQUEST:", request.method, request.url.path)
    response = await call_next(request)
    print("🔥 RESPONSE:", response.status_code)
    return response


def create_qdrant_indexes():
    qdrant_url = os.getenv("QDRANT_URL")
    qdrant_api_key = os.getenv("QDRANT_API_KEY")
    qdrant_collection = os.getenv("QDRANT_COLLECTION", "docs")

    if not qdrant_url:
        print("⚠️ QDRANT_URL not set; skipping startup index check")
        return

    client = QdrantClient(
        url=qdrant_url,
        api_key=qdrant_api_key,
    )
    try:
        try:
            client.create_payload_index(
                collection_name=qdrant_collection,
                field_name="file_hash",
                field_schema=PayloadSchemaType.KEYWORD,
            )
            print("✅ file_hash index created")
        except Exception as e:
            print("Index creation skipped:", e)
    finally:
        try:
            client.close()
        except Exception:
            pass


@app.on_event("startup")
async def startup_event():
    create_qdrant_indexes()


@app.get("/")
def root():
    print(
        "MEMORY MB:",
        round(psutil.Process(os.getpid()).memory_info().rss / 1024 / 1024, 2),
    )
    return {"status": "ok"}


@app.head("/")
def root_head():
    return


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.get("/test")
def test():
    print("🔥 TEST ENDPOINT HIT")
    return {"status": "test_ok"}


@app.get("/upload_test")
async def upload_test():
    print("🔥 upload_test reached")
    return {"message": "upload route server alive"}


@app.get("/versions")
def versions():
    import huggingface_hub
    import numpy

    return {
        "numpy": numpy.__version__,
        "huggingface_hub": huggingface_hub.__version__,
    }


@app.get("/groq-models")
def groq_models():
    try:
        client = Groq(api_key=os.getenv("GROQ_API_KEY"))
        models = client.models.list()
        return {
            "api_key_exists": bool(os.getenv("GROQ_API_KEY")),
            "models": [model.id for model in models.data],
        }
    except Exception as e:
        return {"error": str(e)}


@app.get("/ocr_check")
def ocr_check():
    def version(cmd):
        try:
            return subprocess.check_output(cmd).decode().splitlines()[0]
        except Exception as e:
            return str(e)

    return {
        "tesseract": version(["tesseract", "--version"]),
        "ghostscript": version(["gs", "--version"]),
        "ocrmypdf": version(["ocrmypdf", "--version"]),
    }


@app.get("/qdrant_count")
def qdrant_count():
    store = get_store()
    count = store.client.count(collection_name=store.collection_name)
    return count


@app.get("/debug_sources")
def debug_sources():
    store = get_store()
    points, _ = store.client.scroll(
        collection_name=os.getenv("QDRANT_COLLECTION", "docs"),
        limit=20,
        with_payload=True,
    )
    return [p.payload.get("source") for p in points if p.payload]


@app.get("/job/{job_id}")
def job_status(job_id: str):
    job = get_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    return job


@app.get("/jobs")
def jobs():
    return list_jobs()


@app.get("/upload_progress/{job_id}")
def upload_progress(job_id: str):
    job = get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    return job


@app.get("/uploaded_files")
def uploaded_files():
    df = get_uploaded_files()
    return df.to_dict(orient="records")


@app.delete("/delete_file")
def delete_file(file_hash: str):
    delete_uploaded_file(file_hash)
    return {"status": "deleted", "file_hash": file_hash}


@app.post("/query")
def query(req: QueryRequest):
    try:
        results = fusion_search(req.q)
        if not results:
            return {
                "answer": "I don't know based on the documents.",
                "sources": [],
            }

        context = "\n\n".join([r["text"] for r in results])[:2500]
        prompt = f"""
        You are a helpful teaching assistant.

        Answer ONLY using the provided context.

        If the answer is not contained in the context,
        respond exactly:

        I don't know based on the documents.

        Rules:
- Use the context only
- Give a detailed explanation
- Use examples when available
- Include code if relevant

        Context:
        {context}

        Question:
        {req.q}

        Answer:
        """

        answer_parts = []
        for chunk in stream_answer(prompt):
            answer_parts.append(chunk)

        answer = "".join(answer_parts).strip()
        if not answer:
            answer = "I don't know based on the documents."

        return {
            "answer": answer,
            "sources": results,
        }
    except Exception:
        traceback.print_exc()
        return {
            "answer": "I encountered a temporary issue retrieving or generating the answer. Please try again.",
            "sources": [],
        }


def run_ingestion_job(temp_path: str, filename: str, replace_existing: bool, job_id: str):
    try:
        result = ingest_file(
            temp_path,
            filename,
            replace_existing,
            job_id=job_id,
        )
        status = result.get("status")

        if status == "ok":
            create_qdrant_indexes()

            if result.get("duplicate", False):
                save_history(
                    filename=filename,
                    status="duplicate",
                    filetype=filename.split(".")[-1].lower(),
                    chunks=0,
                    file_hash=result["file_hash"],
                )
            else:
                save_uploaded_file(
                    filename=filename,
                    file_hash=result["file_hash"],
                    chunks=result["chunks"],
                )
                save_history(
                    filename=filename,
                    status="uploaded",
                    filetype=filename.split(".")[-1].lower(),
                    chunks=result["chunks"],
                    file_hash=result["file_hash"],
                )
            finish_job(job_id)
        else:
            fail_job(job_id, result.get("message", "Upload failed"))
    except Exception as e:
        traceback.print_exc()
        fail_job(job_id, str(e))
    finally:
        try:
            os.remove(temp_path)
        except Exception:
            pass


@app.post("/upload_file")
async def upload_file(
    file: UploadFile = File(...),
    replace_existing: bool = Form(False),
):
    try:
        suffix = os.path.splitext(file.filename)[1]
        filename = file.filename

        with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
            total_size = 0
            while True:
                chunk = await file.read(1024 * 1024)
                if not chunk:
                    break
                total_size += len(chunk)
                tmp.write(chunk)
            temp_path = tmp.name

        job_id = create_job(filename)
        threading.Thread(
            target=run_ingestion_job,
            args=(temp_path, filename, replace_existing, job_id),
            daemon=True,
        ).start()

        return {
            "status": "started",
            "job_id": job_id,
        }
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(e))