import logging
import os

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.auth import get_current_user
from app.database import get_db
from app.integrations.dynamics import (
    DynamicsApiError,
    DynamicsConfigError,
    fetch_customer_profiles,
    get_dynamics_status,
)
from app.models import Customer, Document, User


logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/integrations/dynamics",
    tags=["Dynamics"],
)


class DynamicsImportResponse(BaseModel):
    message: str
    customer_id: str
    document_id: str
    file_name: str
    record_count: int
    entity_set_name: str
    table_logical_name: str


def dynamics_enabled() -> bool:
    return (
        os.getenv(
            "ENABLE_DYNAMICS_INTEGRATION",
            "false",
        ).lower() == "true"
    )


def require_dynamics_access(
    current_user: User = Depends(get_current_user),
) -> User:

    if not dynamics_enabled():
        raise HTTPException(
            status_code=403,
            detail=(
                "Dynamics integration is disabled "
                "in the public demo environment."
            ),
        )

    allowed_users = {
        email.strip().lower()
        for email in os.getenv(
            "DYNAMICS_ALLOWED_USERS",
            "",
        ).split(",")
        if email.strip()
    }

    if current_user.email.lower() not in allowed_users:
        raise HTTPException(
            status_code=403,
            detail="Dynamics integration access denied.",
        )

    return current_user


@router.get("/status")
async def dynamics_status(
    current_user: User = Depends(get_current_user),
):
    allowed_users = {
        email.strip().lower()
        for email in os.getenv(
            "DYNAMICS_ALLOWED_USERS",
            "",
        ).split(",")
        if email.strip()
    }

    if (
        not dynamics_enabled()
        or current_user.email.lower() not in allowed_users
    ):
        return {
            "status": "disabled",
            "enabled": False,
            "configured": False,
            "message": (
                "Dynamics integration is unavailable "
                "for this account."
            ),
        }

    return get_dynamics_status()


@router.get("/customer-profiles")
async def get_customer_profiles(
    limit: int = Query(
        default=25,
        ge=1,
        le=100,
    ),
    current_user: User = Depends(
        require_dynamics_access
    ),
):
    try:
        return await fetch_customer_profiles(
            limit=limit
        )

    except DynamicsConfigError:
        logger.error(
            "Dynamics configuration error"
        )

        raise HTTPException(
            status_code=503,
            detail="Dynamics integration is not configured.",
        )

    except DynamicsApiError:
        logger.error(
            "Dynamics API request failed"
        )

        raise HTTPException(
            status_code=502,
            detail="Dynamics API request failed.",
        )

    except Exception:
        logger.error(
            "Unexpected Dynamics integration error"
        )

        raise HTTPException(
            status_code=500,
            detail="Dynamics integration failed.",
        )


@router.post(
    "/import-customer-profiles",
    response_model=DynamicsImportResponse,
)
async def import_customer_profiles(
    limit: int = Query(
        default=25,
        ge=1,
        le=100,
    ),
    current_user: User = Depends(
        require_dynamics_access
    ),
    db: Session = Depends(get_db),
):

    try:
        dynamics_data = await fetch_customer_profiles(
            limit=limit
        )

    except DynamicsConfigError:
        logger.error(
            "Dynamics configuration error"
        )

        raise HTTPException(
            status_code=503,
            detail="Dynamics integration is not configured.",
        )

    except DynamicsApiError:
        logger.error(
            "Dynamics API request failed"
        )

        raise HTTPException(
            status_code=502,
            detail="Dynamics API request failed.",
        )

    except Exception:
        logger.error(
            "Unexpected Dynamics import error"
        )

        raise HTTPException(
            status_code=500,
            detail="Dynamics import failed.",
        )

    rag_text = dynamics_data.get("rag_text") or ""

    record_count = dynamics_data.get(
        "record_count",
        0,
    )

    if not rag_text.strip():
        raise HTTPException(
            status_code=400,
            detail="Dynamics returned no text to import.",
        )

    if len(rag_text.encode("utf-8")) > 2 * 1024 * 1024:
        raise HTTPException(
            status_code=413,
            detail="Imported data exceeds the 2 MB limit.",
        )

    try:
        dynamics_customer = (
            db.query(Customer)
            .filter(
                Customer.name == "Dynamics 365 CRM",
                Customer.user_id == current_user.id,
            )
            .first()
        )

        if dynamics_customer is None:
            dynamics_customer = Customer(
                user_id=current_user.id,
                name="Dynamics 365 CRM",
                description=(
                    "Imported customer profile records "
                    "from Dynamics 365 CRM / Dataverse."
                ),
            )

            db.add(dynamics_customer)
            db.flush()

        document = Document(
            customer_id=dynamics_customer.id,
            file_name="dynamics_customer_profiles.txt",
            content=rag_text,
        )

        db.add(document)
        db.commit()
        db.refresh(document)

    except Exception:
        db.rollback()

        logger.error(
            "Failed to save Dynamics import"
        )

        raise HTTPException(
            status_code=500,
            detail="Failed to save imported data.",
        )

    return {
        "message": (
            "Dynamics customer profiles imported "
            "as a Smart RAG document."
        ),
        "customer_id": str(dynamics_customer.id),
        "document_id": str(document.id),
        "file_name": document.file_name,
        "record_count": record_count,
        "entity_set_name": dynamics_data.get(
            "entity_set_name",
            "",
        ),
        "table_logical_name": dynamics_data.get(
            "table_logical_name",
            "",
        ),
    }
