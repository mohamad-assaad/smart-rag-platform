
from uuid import UUID

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.auth import get_current_user
from app.database import get_db
from app.customers.service import get_customer_by_id
from app.documents.schemas import DocumentCreate, DocumentResponse
from app.documents.service import (
    create_document_for_customer,
    get_customer_documents,
)
from app.models import User
from app.rate_limiter import check_rate_limit


router = APIRouter(
    tags=["Documents"],
)

MAX_FILE_SIZE = 2 * 1024 * 1024

DOCUMENT_RATE_LIMIT = 10
DOCUMENT_RATE_WINDOW = 3600


@router.post(
    "/customers/{customer_id}/documents",
    response_model=DocumentResponse,
)
def create_document_endpoint(
    customer_id: UUID,
    document_data: DocumentCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    check_rate_limit(
        action="create_document",
        identifier=str(current_user.id),
        limit=DOCUMENT_RATE_LIMIT,
        window_seconds=DOCUMENT_RATE_WINDOW,
    )

    if len(document_data.content.encode("utf-8")) > MAX_FILE_SIZE:
        raise HTTPException(
            status_code=413,
            detail="Document exceeds the 2 MB limit.",
        )

    return create_document_for_customer(
        db=db,
        customer_id=customer_id,
        document_data=document_data,
        user_id=current_user.id,
    )


@router.post(
    "/customers/{customer_id}/documents/upload",
    response_model=DocumentResponse,
)
async def upload_document_endpoint(
    customer_id: UUID,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        await run_in_threadpool(
            check_rate_limit,
            action="create_document",
            identifier=str(current_user.id),
            limit=DOCUMENT_RATE_LIMIT,
            window_seconds=DOCUMENT_RATE_WINDOW,
        )

        customer = get_customer_by_id(
            db=db,
            customer_id=customer_id,
            user_id=current_user.id,
        )

        if customer is None:
            raise HTTPException(
                status_code=404,
                detail="Customer not found.",
            )

        if not file.filename:
            raise HTTPException(
                status_code=400,
                detail="Uploaded file must have a filename.",
            )

        if not file.filename.lower().endswith(".txt"):
            raise HTTPException(
                status_code=400,
                detail="Only .txt files are supported.",
            )

        file_bytes = await file.read(MAX_FILE_SIZE + 1)

        if len(file_bytes) > MAX_FILE_SIZE:
            raise HTTPException(
                status_code=413,
                detail="File exceeds the 2 MB limit.",
            )

        if not file_bytes:
            raise HTTPException(
                status_code=400,
                detail="Uploaded file is empty.",
            )

        try:
            content = file_bytes.decode("utf-8")

        except UnicodeDecodeError:
            raise HTTPException(
                status_code=400,
                detail="File must be valid UTF-8 text.",
            )

        if not content.strip():
            raise HTTPException(
                status_code=400,
                detail="Document content is empty.",
            )

        document_data = DocumentCreate(
            file_name=file.filename,
            content=content,
        )

        return create_document_for_customer(
            db=db,
            customer_id=customer_id,
            document_data=document_data,
            user_id=current_user.id,
        )

    finally:
        await file.close()


@router.get(
    "/customers/{customer_id}/documents",
    response_model=list[DocumentResponse],
)
def get_customer_documents_endpoint(
    customer_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return get_customer_documents(
        db=db,
        customer_id=customer_id,
        user_id=current_user.id,
    )
