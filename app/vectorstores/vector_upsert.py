from app.embeddings.embedder import embed_texts
from app.jobs import update_job

import gc
import psutil
import ctypes


class VectorUpsert:

    def __init__(self, store):

        self.store = store

        print(
            "🔥 VectorUpsert initialized",
            flush=True
        )


    # ============================================================
    # MEMORY
    # ============================================================

    @staticmethod
    def memory(label):

        try:

            rss_mb = (
                psutil.Process()
                .memory_info()
                .rss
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
    # CLEAN MEMORY
    # ============================================================

    @staticmethod
    def cleanup_memory():

        try:

            gc.collect()

        except Exception:

            pass

        try:

            ctypes.CDLL(
                "libc.so.6"
            ).malloc_trim(0)

        except Exception:

            pass


    # ============================================================
    # UPSERT CHUNKS
    # ============================================================

    def upsert_chunks(
        self,
        chunks,
        job_id=None
    ):

        print("=" * 80, flush=True)

        print(
            "🔥 UPSERT START",
            flush=True
        )

        print("=" * 80, flush=True)


        # ========================================================
        # EMPTY INPUT
        # ========================================================

        if not chunks:

            print(
                "⚠️ No chunks supplied",
                flush=True
            )

            return {

                "status": "empty",

                "inserted": 0

            }


        self.memory(
            "MEMORY UPSERT START"
        )


        # ========================================================
        # EMBEDDING BATCH SIZE
        # ========================================================
        #
        # Keep this small for Render.
        #
        # 8 is a conservative value for bge-small.
        #
        # If memory is still high, reduce to 4.
        #
        # Do NOT increase this yet.
        # ========================================================

        EMBED_BATCH = 8


        inserted = 0


        # ========================================================
        # PROCESS CHUNKS DIRECTLY
        # ========================================================
        #
        # We don't need to make a second large copy of the
        # entire chunks list.
        # ========================================================

        total_chunks = len(chunks)

        total_batches = (
            total_chunks
            + EMBED_BATCH
            - 1
        ) // EMBED_BATCH


        print(
            f"📦 Total chunks: {total_chunks}",
            flush=True
        )

        print(
            f"📦 Embedding batch size: {EMBED_BATCH}",
            flush=True
        )

        print(
            f"📦 Total batches: {total_batches}",
            flush=True
        )


        # ========================================================
        # BATCH LOOP
        # ========================================================

        for batch_index in range(
            0,
            total_chunks,
            EMBED_BATCH
        ):

            batch_number = (
                batch_index
                // EMBED_BATCH
            ) + 1


            # ----------------------------------------------------
            # Get current batch
            # ----------------------------------------------------

            batch = chunks[
                batch_index:
                batch_index + EMBED_BATCH
            ]


            print(
                "",
                flush=True
            )

            print(
                "=" * 60,
                flush=True
            )

            print(
                f"🔥 BATCH {batch_number}/{total_batches}",
                flush=True
            )

            print(
                f"📦 Chunks in batch: {len(batch)}",
                flush=True
            )

            print(
                "=" * 60,
                flush=True
            )


            self.memory(
                f"MEMORY BEFORE BATCH {batch_number}"
            )


            # ----------------------------------------------------
            # Job progress
            # ----------------------------------------------------

            if job_id:

                progress = min(

                    95,

                    55
                    + int(
                        batch_number
                        * 40
                        / total_batches
                    )

                )

                update_job(

                    job_id,

                    progress=progress,

                    stage=(
                        f"🧠 Embedding batch "
                        f"{batch_number}/"
                        f"{total_batches}"
                    )
                )


            # ----------------------------------------------------
            # Temporary objects
            # ----------------------------------------------------

            texts = None

            vectors = None

            ids = None

            payloads = None


            try:

                # =================================================
                # EXTRACT TEXT
                # =================================================

                texts = [

                    str(
                        chunk["text"]
                    ).strip()

                    for chunk in batch

                    if chunk.get("text")
                ]


                if not texts:

                    print(
                        "⚠️ Batch contains no valid text",
                        flush=True
                    )

                    continue


                print(
                    f"📝 Texts prepared: {len(texts)}",
                    flush=True
                )


                # =================================================
                # EMBEDDING
                # =================================================

                print(
                    "🔥 Calling embed_texts()...",
                    flush=True
                )

                self.memory(
                    f"MEMORY BEFORE EMBEDDING BATCH {batch_number}"
                )


                vectors = embed_texts(
                    texts
                )


                print(
                    f"🔥 Embeddings returned: "
                    f"{len(vectors)}",
                    flush=True
                )


                self.memory(
                    f"MEMORY AFTER EMBEDDING BATCH {batch_number}"
                )


                # =================================================
                # VALIDATE EMBEDDINGS
                # =================================================

                if not vectors:

                    raise RuntimeError(
                        "Embedding returned no vectors."
                    )


                if len(vectors) != len(texts):

                    raise RuntimeError(

                        "Embedding count mismatch: "

                        f"{len(vectors)} != "
                        f"{len(texts)}"

                    )


                # =================================================
                # BUILD IDS AND PAYLOADS
                # =================================================

                ids = []

                payloads = []


                for vector, chunk in zip(
                    vectors,
                    batch
                ):

                    metadata = chunk.get(
                        "metadata",
                        {}
                    )


                    ids.append(
                        chunk["id"]
                    )


                    payloads.append({

                        "text":
                            chunk["text"],

                        "source":
                            chunk.get(
                                "source",
                                "unknown"
                            ),

                        "filename":
                            metadata.get(
                                "filename",
                                chunk.get(
                                    "source",
                                    "unknown"
                                )
                            ),

                        "chunk_id":
                            chunk.get(
                                "chunk_id",
                                0
                            ),

                        "language":
                            chunk.get(
                                "language",
                                "text"
                            ),

                        "topic":
                            chunk.get(
                                "topic",
                                "general"
                            ),

                        "page":
                            metadata.get(
                                "page"
                            ),

                        "file_hash":
                            metadata.get(
                                "file_hash"
                            ),

                        "is_code":
                            metadata.get(
                                "is_code",
                                False
                            )

                    })


                # =================================================
                # UPLOAD TO QDRANT
                # =================================================

                print(
                    f"💾 Uploading {len(ids)} vectors "
                    f"to Qdrant...",
                    flush=True
                )


                self.memory(
                    f"MEMORY BEFORE QDRANT BATCH {batch_number}"
                )


                self.store.upsert(

                    ids,

                    vectors,

                    payloads

                )


                inserted += len(ids)


                print(
                    f"✅ QDRANT UPLOAD COMPLETE "
                    f"BATCH {batch_number}/{total_batches}",
                    flush=True
                )


                print(
                    f"✅ Total inserted so far: "
                    f"{inserted}",
                    flush=True
                )


                self.memory(
                    f"MEMORY AFTER QDRANT BATCH {batch_number}"
                )


            except Exception as e:

                print("=" * 60, flush=True)

                print(
                    f"❌ BATCH {batch_number} FAILED",
                    flush=True
                )

                print(
                    "ERROR:",
                    str(e),
                    flush=True
                )

                print("=" * 60, flush=True)


                raise


            finally:

                # =================================================
                # FREE TEMPORARY OBJECTS
                # =================================================

                try:

                    del texts

                except Exception:

                    pass


                try:

                    del vectors

                except Exception:

                    pass


                try:

                    del ids

                except Exception:

                    pass


                try:

                    del payloads

                except Exception:

                    pass


                try:

                    del batch

                except Exception:

                    pass


                self.cleanup_memory()


                self.memory(
                    f"MEMORY AFTER CLEANUP BATCH {batch_number}"
                )


        # ========================================================
        # FINAL CLEANUP
        # ========================================================

        self.cleanup_memory()


        self.memory(
            "FINAL MEMORY AFTER UPSERT"
        )


        # ========================================================
        # JOB UPDATE
        # ========================================================

        if job_id:

            update_job(

                job_id,

                progress=98,

                stage="💾 Saving vectors..."

            )


        # ========================================================
        # COMPLETE
        # ========================================================

        print("=" * 80, flush=True)

        print(
            "✅ UPSERT COMPLETE",
            flush=True
        )

        print(
            f"✅ TOTAL INSERTED: {inserted}",
            flush=True
        )

        print("=" * 80, flush=True)


        return {

            "status": "ok",

            "inserted": inserted

        }