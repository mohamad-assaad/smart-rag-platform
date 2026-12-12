from uuid import UUID

from sqlalchemy.orm import Session

from app.customers.schemas import CustomerCreate
from app.models import Customer


def create_customer(
    db: Session,
    customer_data: CustomerCreate,
    user_id: UUID,
) -> Customer:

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
