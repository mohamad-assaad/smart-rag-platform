
import os

from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.models import User, Customer, Document, Chunk
from app.rate_limiter import check_rate_limit


MAX_GLOBAL_USERS = int(
    os.getenv("MAX_GLOBAL_USERS", "100")
)

MAX_GLOBAL_CUSTOMERS = int(
    os.getenv("MAX_GLOBAL_CUSTOMERS", "200")
)

MAX_GLOBAL_DOCUMENTS = int(
    os.getenv("MAX_GLOBAL_DOCUMENTS", "300")
)

MAX_GLOBAL_STORAGE_MB = int(
    os.getenv("MAX_GLOBAL_STORAGE_MB", "30")
)

MAX_GLOBAL_CHUNKS = int(
    os.getenv("MAX_GLOBAL_CHUNKS", "5000")
)

MAX_GLOBAL_VECTORS = int(
    os.getenv("MAX_GLOBAL_VECTORS", "5000")
)

MAX_GLOBAL_AI_REQUESTS = int(
    os.getenv("MAX_GLOBAL_AI_REQUESTS", "500")
)

GLOBAL_STORAGE_BYTES = (
    MAX_GLOBAL_STORAGE_MB * 1024 * 1024
)

GLOBAL_LOCK_ID = 2026121201


def acquire_global_lock(db: Session) -> None:
    db.execute(
        text(
            "SELECT pg_advisory_xact_lock(:lock_id)"
        ),
        {"lock_id": GLOBAL_LOCK_ID},
    )


def enforce_limit(
    current: int,
    additional: int,
    maximum: int,
    resource: str,
) -> None:

    if current + additional > maximum:
        raise HTTPException(
            status_code=503,
            detail=(
                f"Platform {resource} capacity reached. "
                "Please try again later or contact support."
            ),
        )


def check_global_user_limit(db: Session) -> None:

    acquire_global_lock(db)

    count = db.query(User).count()

    enforce_limit(
        count,
        1,
        MAX_GLOBAL_USERS,
        "account",
    )


def check_global_customer_limit(db: Session) -> None:

    acquire_global_lock(db)

    count = db.query(Customer).count()

    enforce_limit(
        count,
        1,
        MAX_GLOBAL_CUSTOMERS,
        "customer",
    )


def check_global_document_limit(
    db: Session,
    new_document_bytes: int,
) -> None:

    acquire_global_lock(db)

    count = db.query(Document).count()

    enforce_limit(
        count,
        1,
        MAX_GLOBAL_DOCUMENTS,
        "document",
    )

    from sqlalchemy import func

    storage = (
        db.query(
            func.coalesce(
                func.sum(
                    func.octet_length(Document.content)
                ),
                0,
            )
        )
        .scalar()
    )

    enforce_limit(
        int(storage or 0),
        new_document_bytes,
        GLOBAL_STORAGE_BYTES,
        "storage",
    )


def check_global_chunk_limit(
    db: Session,
    new_chunks: int,
) -> None:

    acquire_global_lock(db)

    count = db.query(Chunk).count()

    enforce_limit(
        count,
        new_chunks,
        MAX_GLOBAL_CHUNKS,
        "chunk",
    )


def check_global_vector_limit(
    db: Session,
    new_vectors: int,
) -> None:

    acquire_global_lock(db)

    count = (
        db.query(Chunk)
        .filter(Chunk.embedding.isnot(None))
        .count()
    )

    enforce_limit(
        count,
        new_vectors,
        MAX_GLOBAL_VECTORS,
        "vector",
    )


def check_global_ai_limit() -> None:

    check_rate_limit(
        action="global_ai_requests",
        identifier="platform",
        limit=MAX_GLOBAL_AI_REQUESTS,
        window_seconds=86400,
    )
