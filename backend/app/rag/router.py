
from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.auth import get_current_user
from app.database import get_db
from app.global_limits import check_global_ai_limit
from app.models import User
from app.rate_limiter import check_rate_limit
from app.rag.schemas import (
    AnswerRequest,
    AnswerResponse,
    ChunkResponse,
    SearchRequest,
    SearchResult,
    VectorSearchRequest,
    VectorSearchResult,
)
from app.rag.service import (
    create_chunks_for_document,
    generate_answer,
    get_chunks_by_document,
    search_chunks,
)
from app.rag.vector_service import (
    search_document_chunks_in_pgvector,
    store_document_chunks_in_pgvector,
)


router = APIRouter(
    tags=["RAG"],
)

RATE_LIMIT_WINDOW = 3600


@router.post(
    "/documents/{document_id}/chunks",
    response_model=list[ChunkResponse],
)
def create_chunks_endpoint(
    document_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    check_rate_limit(
        action="create_chunks",
        identifier=str(current_user.id),
        limit=10,
        window_seconds=RATE_LIMIT_WINDOW,
    )

    return create_chunks_for_document(
        db=db,
        document_id=document_id,
        user_id=current_user.id,
    )


@router.get(
    "/documents/{document_id}/chunks",
    response_model=list[ChunkResponse],
)
def get_chunks_endpoint(
    document_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    check_rate_limit(
        action="read_chunks",
        identifier=str(current_user.id),
        limit=60,
        window_seconds=RATE_LIMIT_WINDOW,
    )

    return get_chunks_by_document(
        db=db,
        document_id=document_id,
        user_id=current_user.id,
    )


@router.post(
    "/documents/{document_id}/vectors",
)
def store_vectors_endpoint(
    document_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    check_rate_limit(
        action="store_vectors",
        identifier=str(current_user.id),
        limit=10,
        window_seconds=RATE_LIMIT_WINDOW,
    )

    return store_document_chunks_in_pgvector(
        db=db,
        document_id=document_id,
        user_id=current_user.id,
    )


@router.post(
    "/rag/search",
    response_model=list[SearchResult],
)
def search_chunks_endpoint(
    search_request: SearchRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    check_rate_limit(
        action="rag_search",
        identifier=str(current_user.id),
        limit=30,
        window_seconds=RATE_LIMIT_WINDOW,
    )

    return search_chunks(
        db=db,
        search_request=search_request,
        user_id=current_user.id,
    )


@router.post(
    "/rag/vector-search",
    response_model=list[VectorSearchResult],
)
def vector_search_chunks_endpoint(
    vector_search_request: VectorSearchRequest,
    current_user: User = Depends(get_current_user),
):
    check_rate_limit(
        action="rag_search",
        identifier=str(current_user.id),
        limit=30,
        window_seconds=RATE_LIMIT_WINDOW,
    )

    return search_document_chunks_in_pgvector(
        vector_search_request=vector_search_request,
        user_id=current_user.id,
    )


@router.post(
    "/rag/answer",
    response_model=AnswerResponse,
)
def answer_question_endpoint(
    answer_request: AnswerRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    check_rate_limit(
        action="generate_answer",
        identifier=str(current_user.id),
        limit=30,
        window_seconds=RATE_LIMIT_WINDOW,
    )

    check_global_ai_limit()

    return generate_answer(
        db=db,
        answer_request=answer_request,
        user_id=current_user.id,
    )
