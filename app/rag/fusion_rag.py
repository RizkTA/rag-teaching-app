import re
from rank_bm25 import BM25Okapi
from app.embeddings.embedder import embed_texts
from app.vectorstores.store_provider import get_store

STOP_WORDS = {
    "what",
    "is",
    "the",
    "a",
    "an",
    "of",
    "to",
    "in",
    "for",
    "and",
}

MIN_SCORE = 0.25


# =================================
# CLEAN TEXT
# =================================
def clean_text(text):
    if not text:
        return ""
    text = re.sub(r"\s+", " ", text)
    return text.strip()


# =================================
# CODE DETECTOR
# =================================
def detect_code(text):
    keywords = [
        "include",
        "cout",
        "printf",
        "def ",
        "class ",
        "{",
        "}",
        ";",
    ]
    return any(k in text for k in keywords)


# =================================
# REMOVE DUPLICATES
# =================================
def deduplicate(results):
    seen = set()
    unique = []

    for r in results:
        key = r["text"][:200]
        if key in seen:
            continue
        seen.add(key)
        unique.append(r)

    return unique


# =================================
# QUERY EXPANSION
# =================================
def expand_query(query):
    expanded_query = query
    q = query.lower()

    if "time complexity" in q:
        expanded_query += """
        time complexity definition
        algorithm complexity
        computational complexity
        asymptotic complexity
        asymptotic analysis
        running time
        growth rate
        efficiency of algorithms
        Big O notation
        Big O
        O(n)
        O(log n)
        O(n log n)
        O(n^2)
        """

    if "dynamic programming" in q:
        expanded_query += """
        dynamic programming
        DP
        memoization
        tabulation
        recurrence
        subproblem
        optimal substructure
        overlapping subproblems
        """

    if "segment tree" in q:
        expanded_query += """
        range query interval tree
        """

    return expanded_query


# =================================
# MAIN FUSION SEARCH
# =================================
def fusion_search(query):
    store = get_store()

    q_lower = query.lower().strip()
    expanded_query = expand_query(query)

    print("\nQUERY:", query)
    print("\nEXPANDED QUERY:", expanded_query)

    # =========================
    # EMBEDDING
    # =========================
    query_vector = embed_texts([expanded_query])[0]

    # =========================
    # VECTOR SEARCH
    # =========================
    try:
        vector_results = store.search(
            query_vector,
            top_k=80,
            with_vectors=False,
        )
    except Exception as e:
        print(f"⚠️ Qdrant vector search failed in fusion_search: {e}")
        return []

    print("VECTOR RESULTS:", len(vector_results))

    if not vector_results:
        return []

    docs = []
    query_terms = q_lower.split()

    # =========================
    # PARSE RESULTS
    # =========================
    for r in vector_results:
        payload = r.get("payload") or {}
        raw_text = payload.get("text") or ""
        if not raw_text:
            continue

        filename = payload.get("filename", "unknown")
        source = payload.get("source", "unknown")
        chunk_id = payload.get("chunk_id", -1)
        base_score = float(r.get("score", 0.0))

        source_combined = f"{filename} {source}".lower()
        source_boost = sum(0.05 for term in query_terms if term in source_combined)
        score = base_score + source_boost

        docs.append({
            "text": clean_text(raw_text),
            "score": score,
            "source": source,
            "filename": filename,
            "chunk_id": chunk_id,
            "is_code": detect_code(raw_text),
            "embedding": payload.get("embedding"),
        })

    if not docs:
        return []

    # =================================
    # BM25
    # =================================
    query_tokens = [
        t
        for t in re.findall(r"\w+", q_lower)
        if t not in STOP_WORDS
    ]
    query_words = set(query_tokens)

    tokenized = [
        re.findall(r"\w+", d["text"].lower())
        for d in docs
    ]

    if not any(tokenized):
        return []

    bm25 = BM25Okapi(tokenized)
    bm25_scores = bm25.get_scores(query_tokens)

    for i, d in enumerate(docs):
        d["bm25_raw"] = float(bm25_scores[i])

    bm25_min = min(d["bm25_raw"] for d in docs)
    bm25_max = max(d["bm25_raw"] for d in docs)

    # =================================
    # KEYWORD MATCH FILTER
    # =================================
    if query_tokens:
        filtered_docs = [
            d for d in docs
            if any(term in d["text"].lower() for term in query_tokens)
        ]
        if filtered_docs:
            docs = filtered_docs

    if "time complexity" in q_lower:
        complexity_terms = [
            "time complexity",
            "big o",
            "asymptotic",
            "running time",
            "complexity",
        ]
        complexity_docs = [
            d for d in docs
            if any(term in d["text"].lower() for term in complexity_terms)
        ]
        if complexity_docs:
            docs = complexity_docs

    # =================================
    # RERANK
    # =================================
    reranked_docs = []

    for d in docs:
        semantic_score = d["score"]
        text_lower = d["text"].lower()

        if bm25_max > bm25_min:
            keyword_score = (d["bm25_raw"] - bm25_min) / (bm25_max - bm25_min)
        else:
            keyword_score = 0.0

        text_tokens = set(re.findall(r"\w+", text_lower))
        matched_words = sum(1 for w in query_words if w in text_tokens)
        coverage_score = matched_words / max(len(query_words), 1)

        length_penalty = 0.85 if len(d["text"]) > 1200 else 1.0

        phrase_boost = 0.0
        extra_boost = 0.0

        if q_lower and q_lower in text_lower:
            phrase_boost += 0.15

        if "dynamic programming" in q_lower:
            if "dynamic programming" in text_lower:
                phrase_boost += 0.15
            if "memoization" in text_lower:
                phrase_boost += 0.15
            if "tabulation" in text_lower:
                phrase_boost += 0.15

        if "time complexity" in q_lower:
            for term in [
                "time complexity",
                "complexity",
                "running time",
                "big o",
                "asymptotic",
                "o(",
            ]:
                if term in text_lower:
                    extra_boost += 0.05

        code_boost = 0.05 if d["is_code"] else 0.0

        final_score = (
            semantic_score * 0.55
            + keyword_score * 0.25
            + coverage_score * 0.10
            + phrase_boost
            + extra_boost
            + code_boost
        )

        if keyword_score < 0.05:
            final_score *= 0.5

        final_score *= length_penalty

        d["final_score"] = final_score
        d["coverage_score"] = coverage_score
        d["keyword_score"] = keyword_score
        d["matched_words"] = matched_words

        reranked_docs.append(d)

    # =================================
    # SORT, DEDUPLICATE & FILTER
    # =================================
    reranked_docs.sort(key=lambda x: x["final_score"], reverse=True)
    unique_docs = deduplicate(reranked_docs)
    final_docs = [d for d in unique_docs if d["final_score"] >= MIN_SCORE]

    print(f"AFTER MIN_SCORE FILTER: {len(final_docs)} docs")
    print("\n===== FINAL RESULTS =====")
    for d in final_docs[:10]:
        print(d["filename"], "FINAL=", round(d["final_score"], 3))

    return final_docs[:10]