import logging

from sqlalchemy import text

from app.database import engine


logger = logging.getLogger(__name__)


def initialize_vector_store() -> None:
    with engine.begin() as connection:
        connection.execute(
            text("CREATE EXTENSION IF NOT EXISTS vector")
        )

    logger.info(
        "pgvector extension initialized successfully"
    )


def ensure_user_ownership_schema() -> None:
    with engine.begin() as connection:

        connection.execute(
            text("""
                ALTER TABLE customers
                ADD COLUMN IF NOT EXISTS user_id UUID
                REFERENCES users(id)
            """)
        )

        connection.execute(
            text("""
                CREATE INDEX IF NOT EXISTS
                ix_customers_user_id
                ON customers (user_id)
            """)
        )

        unassigned_customers = connection.execute(
            text("""
                SELECT COUNT(*)
                FROM customers
                WHERE user_id IS NULL
            """)
        ).scalar()

        if unassigned_customers == 0:
            connection.execute(
                text("""
                    ALTER TABLE customers
                    ALTER COLUMN user_id SET NOT NULL
                """)
            )

        else:
            logger.warning(
                "Found %s legacy customers without ownership. "
                "These records require manual ownership assignment.",
                unassigned_customers,
            )

    logger.info(
        "User ownership schema initialized successfully"
    )


def ensure_vector_schema() -> None:
    with engine.begin() as connection:

        connection.execute(
            text("""
                ALTER TABLE chunks
                ADD COLUMN IF NOT EXISTS
                embedding vector(1536)
            """)
        )

    ensure_user_ownership_schema()

    logger.info(
        "pgvector schema initialized successfully"
    )


def check_vector_store_connection() -> bool:
    try:
        with engine.connect() as connection:

            result = connection.execute(
                text("""
                    SELECT EXISTS (
                        SELECT 1
                        FROM pg_extension
                        WHERE extname = 'vector'
                    )
                """)
            ).scalar()

        return bool(result)

    except Exception:
        logger.exception(
            "pgvector connection check failed"
        )

        return False
