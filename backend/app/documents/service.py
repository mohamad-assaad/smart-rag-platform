
import os
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.customers.service import get_customer_by_id
from app.documents.schemas import DocumentCreate
from app.global_limits import check_global_document_limit
from app.models import Customer, Document, User


MAX_DOCUMENTS_PER_USER = int(
    os.getenv("MAX_DOCUMENTS_PER_USER", "10")
)

MAX_STORAGE_MB_PER_USER = int(
    os.getenv("MAX_STORAGE_MB_PER_USER", "10")
)

MAX_STORAGE_BYTES = (
    MAX_STORAGE_MB_PER_USER * 1024 * 1024
)

MAX_FILE_SIZE = 2 * 1024 * 1024


def create_document_for_customer(
    db: Session,
    customer_id: UUID,
    document_data: DocumentCreate,
    user_id: UUID,
) -> Document:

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

    customer = get_customer_by_id(
        db=db,
        customer_id=customer_id,
        user_id=user_id,
    )

    if customer is None:
        raise HTTPException(
            status_code=404,
            detail="Customer not found.",
        )

    if not document_data.content.strip():
        raise HTTPException(
            status_code=400,
            detail="Document content is empty.",
        )

    new_document_size = len(
        document_data.content.encode("utf-8")
    )

    if new_document_size > MAX_FILE_SIZE:
        raise HTTPException(
            status_code=413,
            detail="Document exceeds the 2 MB limit.",
        )

    document_count = (
        db.query(Document)
        .join(
            Customer,
            Document.customer_id == Customer.id,
        )
        .filter(Customer.user_id == user_id)
        .count()
    )

    if document_count >= MAX_DOCUMENTS_PER_USER:
        raise HTTPException(
            status_code=403,
            detail=(
                f"Document limit reached. Maximum "
                f"{MAX_DOCUMENTS_PER_USER} documents "
                f"per account."
            ),
        )

    current_storage = (
        db.query(
            func.coalesce(
                func.sum(
                    func.octet_length(Document.content)
                ),
                0,
            )
        )
        .join(
            Customer,
            Document.customer_id == Customer.id,
        )
        .filter(Customer.user_id == user_id)
        .scalar()
    )

    current_storage = int(current_storage or 0)

    if (
        current_storage + new_document_size
        > MAX_STORAGE_BYTES
    ):
        raise HTTPException(
            status_code=403,
            detail=(
                f"Storage limit reached. Maximum "
                f"{MAX_STORAGE_MB_PER_USER} MB "
                f"per account."
            ),
        )

    check_global_document_limit(
        db=db,
        new_document_bytes=new_document_size,
    )

    document = Document(
        customer_id=customer_id,
        file_name=document_data.file_name,
        content=document_data.content,
    )

    db.add(document)
    db.commit()
    db.refresh(document)

    return document


def get_customer_documents(
    db: Session,
    customer_id: UUID,
    user_id: UUID,
) -> list[Document]:

    customer = get_customer_by_id(
        db=db,
        customer_id=customer_id,
        user_id=user_id,
    )

    if customer is None:
        raise HTTPException(
            status_code=404,
            detail="Customer not found.",
        )

    return (
        db.query(Document)
        .join(
            Customer,
            Document.customer_id == Customer.id,
        )
        .filter(
            Document.customer_id == customer_id,
            Customer.user_id == user_id,
        )
        .order_by(Document.created_at.desc())
        .all()
    )


def get_document_by_id(
    db: Session,
    document_id: UUID,
    user_id: UUID,
) -> Document | None:

    return (
        db.query(Document)
        .join(
            Customer,
            Document.customer_id == Customer.id,
        )
        .filter(
            Document.id == document_id,
            Customer.user_id == user_id,
        )
        .first()
    )
