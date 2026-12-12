
import os
import logging
import math
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.database import SessionLocal
from app.documents.service import get_document_by_id
from app.global_limits import check_global_vector_limit
from app.models import Chunk, Customer, Document, User
from app.rag.embeddings import (
    EMBEDDING_DIMENSION,
    generate_embedding,
)
from app.rag.schemas import (
    VectorSearchRequest,
    VectorSearchResult,
)


logger = logging.getLogger(__name__)

COLLECTION_NAME = "document_chunks"

MAX_VECTORS_PER_USER = int(
    os.getenv("MAX_VECTORS_PER_USER", "1000")
)


def validate_document_ownership(
    db: Session,
    document_id: UUID,
    user_id: UUID,
) -> None:

    document = get_document_by_id(
        db=db,
        document_id=document_id,
        user_id=user_id,
    )

    if document is None:
        raise HTTPException(
            status_code=404,
            detail="Document not found.",
        )


def validate_embedding(
    embedding: list[float],
) -> None:

    if len(embedding) != EMBEDDING_DIMENSION:
        raise ValueError(
            "Invalid embedding dimension."
        )

    if not all(math.isfinite(value) for value in embedding):
        raise ValueError(
            "Invalid embedding values."
        )


def store_document_chunks_in_pgvector(
    db: Session,
    document_id: UUID,
    user_id: UUID,
) -> dict:

    user = (
        db.query(User)
        .filter(User.id == user_id)
        .with_for_update()
        .first()
    )

    if user is None:
        raise HTTPException(
            status_code=404,
            detail="User not found.",
        )

    validate_document_ownership(
        db=db,
        document_id=document_id,
        user_id=user_id,
    )

    chunks = (
        db.query(Chunk)
        .join(
            Document,
            Chunk.document_id == Document.id,
        )
        .join(
            Customer,
            Document.customer_id == Customer.id,
        )
        .filter(
            Chunk.document_id == document_id,
            Customer.user_id == user_id,
        )
        .order_by(Chunk.chunk_index.asc())
        .all()
    )

    if not chunks:
        raise HTTPException(
            status_code=404,
            detail=(
                "No chunks found for this document. "
                "Create chunks first."
            ),
        )

    existing_vector_count = (
        db.query(Chunk)
        .join(
            Document,
            Chunk.document_id == Document.id,
        )
        .join(
            Customer,
            Document.customer_id == Customer.id,
        )
        .filter(
            Customer.user_id == user_id,
            Chunk.embedding.isnot(None),
        )
        .count()
    )

    pending_chunks = [
        chunk
        for chunk in chunks
        if chunk.embedding is None
    ]

    vectors_skipped = len(chunks) - len(pending_chunks)

    prepared_vectors = []

    try:
        for chunk in pending_chunks:

            embedding = generate_embedding(
                chunk.content
            )

            validate_embedding(embedding)

            if not any(embedding):
                continue

            if (
                existing_vector_count
                + len(prepared_vectors)
                >= MAX_VECTORS_PER_USER
            ):
                raise HTTPException(
                    status_code=403,
                    detail=(
                        "Vector storage limit reached. "
                        f"Maximum {MAX_VECTORS_PER_USER} "
                        "vectors per account."
                    ),
                )

            prepared_vectors.append(
                (chunk, embedding)
            )

        vectors_stored = len(prepared_vectors)

        if vectors_stored > 0:
            check_global_vector_limit(
                db=db,
                new_vectors=vectors_stored,
            )

        for chunk, embedding in prepared_vectors:
            chunk.embedding = embedding

        db.commit()

    except HTTPException:
        db.rollback()
        raise

    except Exception:
        db.rollback()

        logger.exception(
            "Failed to store document vectors"
        )

        raise HTTPException(
            status_code=500,
            detail="Failed to store document vectors.",
        )

    logger.info(
        "Stored vectors document_id=%s count=%s skipped=%s",
        document_id,
        vectors_stored,
        vectors_skipped,
    )

    return {
        "status": "ok",
        "collection": COLLECTION_NAME,
        "document_id": str(document_id),
        "vectors_stored": vectors_stored,
        "vectors_skipped": vectors_skipped,
        "total_user_vectors": (
            existing_vector_count + vectors_stored
        ),
        "max_user_vectors": MAX_VECTORS_PER_USER,
    }


def search_document_chunks_in_pgvector(
    vector_search_request: VectorSearchRequest,
    user_id: UUID,
) -> list[VectorSearchResult]:

    db = SessionLocal()

    try:
        validate_document_ownership(
            db=db,
            document_id=vector_search_request.document_id,
            user_id=user_id,
        )

        query_embedding = generate_embedding(
            vector_search_request.question
        )

        validate_embedding(query_embedding)

        if not any(query_embedding):
            return []

        distance = Chunk.embedding.cosine_distance(
            query_embedding
        )

        limit = min(
            max(vector_search_request.limit, 1),
            100,
        )

        rows = (
            db.query(
                Chunk,
                (1 - distance).label("score"),
            )
            .join(
                Document,
                Chunk.document_id == Document.id,
            )
            .join(
                Customer,
                Document.customer_id == Customer.id,
            )
            .filter(
                Chunk.document_id
                == vector_search_request.document_id,
                Customer.user_id == user_id,
                Chunk.embedding.isnot(None),
            )
            .order_by(distance.asc())
            .limit(limit)
            .all()
        )

        results: list[VectorSearchResult] = []

        for chunk, score in rows:

            if score is None:
                continue

            if not math.isfinite(float(score)):
                continue

            results.append(
                VectorSearchResult(
                    chunk_id=chunk.id,
                    document_id=chunk.document_id,
                    chunk_index=chunk.chunk_index,
                    content=chunk.content,
                    score=float(score),
                )
            )

        logger.info(
            "Vector search completed document_id=%s results=%s",
            vector_search_request.document_id,
            len(results),
        )

        return results

    except HTTPException:
        raise

    except Exception:
        logger.exception(
            "pgvector search failed"
        )

        raise HTTPException(
            status_code=500,
            detail="Vector search failed.",
        )

    finally:
        db.close()
