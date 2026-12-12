
import os
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.customers.schemas import CustomerCreate
from app.global_limits import check_global_customer_limit
from app.models import Customer, User


MAX_CUSTOMERS_PER_USER = int(
    os.getenv("MAX_CUSTOMERS_PER_USER", "5")
)


def create_customer(
    db: Session,
    customer_data: CustomerCreate,
    user_id: UUID,
) -> Customer:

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

    customer_count = (
        db.query(Customer)
        .filter(Customer.user_id == user_id)
        .count()
    )

    if customer_count >= MAX_CUSTOMERS_PER_USER:
        raise HTTPException(
            status_code=403,
            detail=(
                f"Customer limit reached. "
                f"Maximum {MAX_CUSTOMERS_PER_USER} "
                f"customers per account."
            ),
        )

    check_global_customer_limit(db)

    customer = Customer(
        user_id=user_id,
        name=customer_data.name,
        description=customer_data.description,
    )

    db.add(customer)
    db.commit()
    db.refresh(customer)

    return customer


def get_customers(
    db: Session,
    user_id: UUID,
) -> list[Customer]:

    return (
        db.query(Customer)
        .filter(Customer.user_id == user_id)
        .order_by(Customer.created_at.desc())
        .all()
    )


def get_customer_by_id(
    db: Session,
    customer_id: UUID,
    user_id: UUID,
) -> Customer | None:

    return (
        db.query(Customer)
        .filter(
            Customer.id == customer_id,
            Customer.user_id == user_id,
        )
        .first()
    )
