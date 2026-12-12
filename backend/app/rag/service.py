import hashlib
import json
import logging
import os
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.cache import redis_client
from app.documents.service import get_document_by_id
from app.global_limits import check_global_chunk_limit
from app.models import Chunk, Customer, Document, User
from app.rag.chunking import split_text_into_chunks
from app.rag.llm import generate_llm_answer
from app.rag.retrieval import calculate_keyword_score
from app.rag.schemas import (
    AnswerRequest,
    AnswerResponse,
    AnswerSource,
    SearchRequest,
    SearchResult,
    VectorSearchRequest,
    VectorSearchResult,
)
from app.rag.vector_service import search_document_chunks_in_pgvector


logger = logging.getLogger(__name__)

SUPPORTED_SEARCH_MODES = {"keyword", "vector", "hybrid"}
MAX_CHUNKS_PER_DOCUMENT = int(os.getenv("MAX_CHUNKS_PER_DOCUMENT", "200"))
MAX_CHUNKS_PER_USER = int(os.getenv("MAX_CHUNKS_PER_USER", "1000"))

if MAX_CHUNKS_PER_DOCUMENT <= 0 or MAX_CHUNKS_PER_USER <= 0:
    raise ValueError("Chunk quotas must be positive.")


def require_document_owner(db: Session, document_id: UUID, user_id: UUID) -> None:
    if get_document_by_id(db=db, document_id=document_id, user_id=user_id) is None:
        raise HTTPException(status_code=404, detail="Document not found")


def create_chunks_for_document(
    db: Session,
    document_id: UUID,
    user_id: UUID,
) -> list[Chunk]:
    logger.info("Creating chunks for document_id=%s", document_id)

    # Serialize chunk creation for the same account until commit/rollback.
    user = db.query(User).filter(User.id == user_id).with_for_update().first()
    if user is None:
        raise HTTPException(status_code=404, detail="User not found.")

    document = get_document_by_id(
        db=db,
        document_id=document_id,
        user_id=user_id,
    )

    if document is None:
        logger.warning("Document not found document_id=%s", document_id)

        raise HTTPException(
            status_code=404,
            detail="Document not found",
        )

    existing_chunks = (
        db.query(Chunk)
        .join(Document, Chunk.document_id == Document.id)
        .join(Customer, Document.customer_id == Customer.id)
        .filter(Chunk.document_id == document_id, Customer.user_id == user_id)
        .order_by(Chunk.chunk_index.asc())
        .all()
    )

    if existing_chunks:
        logger.info(
            "Chunks already exist for document_id=%s count=%s",
            document_id,
            len(existing_chunks),
        )

        return existing_chunks

    text_chunks = split_text_into_chunks(document.content)

    if not text_chunks:
        logger.warning("Document has no content to chunk document_id=%s", document_id)

        raise HTTPException(
            status_code=400,
            detail="Document has no content to chunk.",
        )

    if len(text_chunks) > MAX_CHUNKS_PER_DOCUMENT:
        raise HTTPException(
            status_code=403,
            detail=f"Document exceeds the limit of {MAX_CHUNKS_PER_DOCUMENT} chunks.",
        )

    existing_count = (
        db.query(Chunk)
        .join(Document, Chunk.document_id == Document.id)
        .join(Customer, Document.customer_id == Customer.id)
        .filter(Customer.user_id == user_id)
        .count()
    )

    if existing_count + len(text_chunks) > MAX_CHUNKS_PER_USER:
        raise HTTPException(
            status_code=403,
            detail=f"Account chunk limit reached. Maximum {MAX_CHUNKS_PER_USER} chunks.",
        )

    check_global_chunk_limit(db=db, new_chunks=len(text_chunks))

    created_chunks: list[Chunk] = []

    for index, chunk_text in enumerate(text_chunks):
        chunk = Chunk(
            document_id=document_id,
            chunk_index=index,
            content=chunk_text,
        )

        db.add(chunk)
        created_chunks.append(chunk)

    db.commit()

    for chunk in created_chunks:
        db.refresh(chunk)

    logger.info(
        "Created chunks for document_id=%s count=%s",
        document_id,
        len(created_chunks),
    )

    return created_chunks


def get_chunks_by_document(
    db: Session,
    document_id: UUID,
    user_id: UUID,
) -> list[Chunk]:
    require_document_owner(db, document_id, user_id)
    return (
        db.query(Chunk)
        .join(Document, Chunk.document_id == Document.id)
        .join(Customer, Document.customer_id == Customer.id)
        .filter(Chunk.document_id == document_id, Customer.user_id == user_id)
        .order_by(Chunk.chunk_index.asc())
        .all()
    )


def search_chunks(
    db: Session,
    search_request: SearchRequest,
    user_id: UUID,
    top_k: int = 5,
) -> list[SearchResult]:
    logger.info(
        "Running keyword search document_id=%s",
        search_request.document_id,
    )

    document_chunks = get_chunks_by_document(
        db=db,
        document_id=search_request.document_id,
        user_id=user_id,
    )

    results: list[SearchResult] = []

    for chunk in document_chunks:
        score = calculate_keyword_score(
            question=search_request.question,
            chunk_content=chunk.content,
        )

        if score > 0:
            results.append(
                SearchResult(
                    chunk_id=chunk.id,
                    document_id=chunk.document_id,
                    chunk_index=chunk.chunk_index,
                    content=chunk.content,
                    score=score,
                )
            )

    results.sort(key=lambda item: item.score, reverse=True)

    top_results = results[:top_k]

    logger.info(
        "Keyword search completed document_id=%s results=%s",
        search_request.document_id,
        len(top_results),
    )

    return top_results


def validate_search_mode(search_mode: str) -> str:
    normalized_search_mode = search_mode.strip().lower()

    if normalized_search_mode not in SUPPORTED_SEARCH_MODES:
        logger.warning("Invalid search_mode=%s", search_mode)

        raise HTTPException(
            status_code=400,
            detail=(
                "Invalid search_mode. Supported values are: "
                "keyword, vector, hybrid."
            ),
        )

    return normalized_search_mode


def build_answer_cache_key(answer_request: AnswerRequest, user_id: UUID) -> str:
    question_hash = hashlib.sha256(answer_request.question.encode("utf-8")).hexdigest()
    search_mode = validate_search_mode(answer_request.search_mode)

    return (
        f"rag_answer:pgvector_v2:{user_id}:{search_mode}:"
        f"{answer_request.document_id}:"
        f"{question_hash}"
    )


def get_cached_answer(cache_key: str) -> AnswerResponse | None:
    try:
        cached_value = redis_client.get(cache_key)

        if cached_value is None:
            return None

        cached_data = json.loads(cached_value)

        return AnswerResponse(**cached_data)

    except Exception:
        logger.exception("Failed to read answer from Redis cache")
        return None


def save_answer_to_cache(
    cache_key: str,
    answer_response: AnswerResponse,
    ttl_seconds: int = 300,
) -> None:
    try:
        redis_client.setex(
            cache_key,
            ttl_seconds,
            answer_response.model_dump_json(),
        )

        logger.info("Saved answer to Redis cache")

    except Exception:
        logger.exception("Failed to save answer to Redis cache")
        return


def build_answer_from_sources(
    question: str,
    sources: list[AnswerSource],
) -> AnswerResponse:
    if not sources:
        logger.info("No sources found")

        return AnswerResponse(
            question=question,
            answer="I could not find relevant information in the document chunks.",
            sources=[],
        )

    context_chunks = [
        source.content
        for source in sources
    ]

    answer = generate_llm_answer(
        question=question,
        context_chunks=context_chunks,
    )

    return AnswerResponse(
        question=question,
        answer=answer,
        sources=sources,
    )


def get_keyword_sources(
    db: Session,
    answer_request: AnswerRequest,
    user_id: UUID,
    limit: int = 5,
) -> list[AnswerSource]:
    search_request = SearchRequest(
        document_id=answer_request.document_id,
        question=answer_request.question,
    )

    keyword_results = search_chunks(
        db=db,
        search_request=search_request,
        user_id=user_id,
        top_k=limit,
    )

    return [
        AnswerSource(
            chunk_id=result.chunk_id,
            chunk_index=result.chunk_index,
            score=float(result.score),
            content=result.content,
            source_type="keyword",
        )
        for result in keyword_results
    ]


def get_vector_sources(
    db: Session,
    answer_request: AnswerRequest,
    user_id: UUID,
    limit: int = 5,
) -> list[AnswerSource]:
    require_document_owner(db, answer_request.document_id, user_id)
    vector_search_request = VectorSearchRequest(
        document_id=answer_request.document_id,
        question=answer_request.question,
        limit=limit,
    )

    try:
        vector_results: list[VectorSearchResult] = search_document_chunks_in_pgvector(
            vector_search_request=vector_search_request,
            user_id=user_id,
        )

    except HTTPException as exc:
        if exc.status_code in (401, 403, 404):
            raise
        logger.exception("Vector search failed")
        return []
    except Exception:
        logger.exception(
            "Vector search failed document_id=%s",
            answer_request.document_id,
        )
        return []

    return [
        AnswerSource(
            chunk_id=result.chunk_id,
            chunk_index=result.chunk_index,
            score=float(result.score),
            content=result.content,
            source_type="vector",
        )
        for result in vector_results
    ]


def normalize_vector_score(score: float) -> float:
    if score < 0:
        return 0.0

    return score


def merge_hybrid_sources(
    keyword_sources: list[AnswerSource],
    vector_sources: list[AnswerSource],
    limit: int = 3,
) -> list[AnswerSource]:
    merged: dict[UUID, AnswerSource] = {}

    for source in keyword_sources:
        merged[source.chunk_id] = AnswerSource(
            chunk_id=source.chunk_id,
            chunk_index=source.chunk_index,
            score=source.score,
            content=source.content,
            source_type="keyword",
        )

    for source in vector_sources:
        vector_score = normalize_vector_score(source.score)

        if source.chunk_id in merged:
            existing_source = merged[source.chunk_id]
            existing_source.score = existing_source.score + vector_score
            existing_source.source_type = "hybrid"
        else:
            merged[source.chunk_id] = AnswerSource(
                chunk_id=source.chunk_id,
                chunk_index=source.chunk_index,
                score=vector_score,
                content=source.content,
                source_type="vector",
            )

    sorted_sources = sorted(
        merged.values(),
        key=lambda source: source.score,
        reverse=True,
    )

    return sorted_sources[:limit]


def generate_answer_from_keyword_search(
    db: Session,
    answer_request: AnswerRequest,
    user_id: UUID,
) -> AnswerResponse:
    sources = get_keyword_sources(
        db=db,
        answer_request=answer_request,
        user_id=user_id,
        limit=3,
    )

    return build_answer_from_sources(
        question=answer_request.question,
        sources=sources,
    )


def generate_answer_from_vector_search(
    db: Session,
    answer_request: AnswerRequest,
    user_id: UUID,
) -> AnswerResponse:
    sources = get_vector_sources(
        db=db,
        answer_request=answer_request,
        user_id=user_id,
        limit=3,
    )

    if not sources:
        return AnswerResponse(
            question=answer_request.question,
            answer=(
                "I could not find relevant information in the vector store. "
                "Make sure chunks were created and vectors were stored in PostgreSQL (pgvector)."
            ),
            sources=[],
        )

    return build_answer_from_sources(
        question=answer_request.question,
        sources=sources,
    )


def generate_answer_from_hybrid_search(
    db: Session,
    answer_request: AnswerRequest,
    user_id: UUID,
) -> AnswerResponse:
    keyword_sources = get_keyword_sources(
        db=db,
        answer_request=answer_request,
        user_id=user_id,
        limit=5,
    )

    vector_sources = get_vector_sources(
        db=db,
        answer_request=answer_request,
        user_id=user_id,
        limit=5,
    )

    hybrid_sources = merge_hybrid_sources(
        keyword_sources=keyword_sources,
        vector_sources=vector_sources,
        limit=3,
    )

    return build_answer_from_sources(
        question=answer_request.question,
        sources=hybrid_sources,
    )


def generate_answer(
    db: Session,
    answer_request: AnswerRequest,
    user_id: UUID,
) -> AnswerResponse:
    require_document_owner(db, answer_request.document_id, user_id)
    search_mode = validate_search_mode(answer_request.search_mode)

    logger.info(
        "Generating answer document_id=%s search_mode=%s",
        answer_request.document_id,
        search_mode,
    )

    cache_key = build_answer_cache_key(answer_request, user_id)

    cached_answer = get_cached_answer(cache_key)

    if cached_answer is not None:
        logger.info(
            "Cache hit for document_id=%s search_mode=%s",
            answer_request.document_id,
            search_mode,
        )

        cached_answer.answer = "[CACHE HIT] " + cached_answer.answer
        return cached_answer

    if search_mode == "keyword":
        answer_response = generate_answer_from_keyword_search(
            db=db,
            answer_request=answer_request,
            user_id=user_id,
        )

    elif search_mode == "vector":
        answer_response = generate_answer_from_vector_search(
            db=db,
            answer_request=answer_request,
            user_id=user_id,
        )

    else:
        answer_response = generate_answer_from_hybrid_search(
            db=db,
            answer_request=answer_request,
            user_id=user_id,
        )

    save_answer_to_cache(
        cache_key=cache_key,
        answer_response=answer_response,
    )

    logger.info(
        "Answer generated document_id=%s search_mode=%s sources=%s",
        answer_request.document_id,
        search_mode,
        len(answer_response.sources),
    )

    return answer_response