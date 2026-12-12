
import os
from contextlib import asynccontextmanager

from pydantic import BaseModel
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.orm import Session

from app import models
from app.auth import (
    create_access_token,
    get_current_user,
    hash_password,
    verify_password,
)
from app.customers.router import router as customers_router
from app.database import engine, get_db
from app.documents.router import router as documents_router
from app.global_limits import check_global_user_limit
from app.integrations.router import router as integrations_router
from app.models import User
from app.rag.router import router as rag_router
from app.rate_limiter import check_rate_limit
from app.vector_store import (
    initialize_vector_store,
    ensure_vector_schema,
    check_vector_store_connection,
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    initialize_vector_store()

    models.Base.metadata.create_all(bind=engine)

    ensure_vector_schema()

    yield

    engine.dispose()


app = FastAPI(
    title="Smart RAG Platform",
    description=(
        "Customer intelligence platform with document upload, "
        "RAG answers, source tracking, and Dynamics 365 integration."
    ),
    version="1.1.0",
    lifespan=lifespan,
)


allowed_origins = [
    origin.strip()
    for origin in os.getenv(
        "CORS_ORIGINS",
        "http://localhost:5173,http://127.0.0.1:5173",
    ).split(",")
    if origin.strip()
]


app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class RegisterRequest(BaseModel):
    email: str
    password: str
    full_name: str | None = None


class LoginRequest(BaseModel):
    email: str
    password: str


def get_client_identifier(request: Request) -> str:
    if request.client is not None:
        return request.client.host

    return "unknown"


def serialize_user(user: User) -> dict:
    return {
        "id": str(user.id),
        "email": user.email,
        "full_name": user.full_name,
        "is_active": user.is_active,
        "created_at": (
            user.created_at.isoformat()
            if user.created_at
            else None
        ),
    }


@app.post("/auth/register")
def register_user(
    payload: RegisterRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    client_ip = get_client_identifier(request)

    check_rate_limit(
        action="register",
        identifier=client_ip,
        limit=3,
        window_seconds=3600,
    )

    email = payload.email.strip().lower()

    if not email:
        raise HTTPException(
            status_code=400,
            detail="Email is required.",
        )

    if not payload.password:
        raise HTTPException(
            status_code=400,
            detail="Password is required.",
        )

    hashed_password = hash_password(payload.password)

    check_global_user_limit(db)

    existing_user = (
        db.query(User)
        .filter(User.email == email)
        .first()
    )

    if existing_user:
        raise HTTPException(
            status_code=400,
            detail="Email already registered.",
        )

    user = User(
        email=email,
        full_name=payload.full_name,
        hashed_password=hashed_password,
    )

    db.add(user)
    db.commit()
    db.refresh(user)

    return serialize_user(user)


@app.post("/auth/login")
def login_user(
    payload: LoginRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    client_ip = get_client_identifier(request)

    check_rate_limit(
        action="login",
        identifier=client_ip,
        limit=10,
        window_seconds=900,
    )

    email = payload.email.strip().lower()

    user = (
        db.query(User)
        .filter(User.email == email)
        .first()
    )

    if user is None:
        raise HTTPException(
            status_code=401,
            detail="Invalid email or password.",
        )

    if not verify_password(
        payload.password,
        user.hashed_password,
    ):
        raise HTTPException(
            status_code=401,
            detail="Invalid email or password.",
        )

    if not user.is_active:
        raise HTTPException(
            status_code=403,
            detail="User account is disabled.",
        )

    access_token = create_access_token(user.id)

    return {
        "access_token": access_token,
        "token_type": "bearer",
    }


@app.get("/auth/me")
def get_me(
    current_user: User = Depends(get_current_user),
):
    return serialize_user(current_user)


app.include_router(customers_router)
app.include_router(documents_router)
app.include_router(rag_router)
app.include_router(integrations_router)


@app.get("/health")
def health_check():
    vector_store_ready = check_vector_store_connection()

    return {
        "status": (
            "ok" if vector_store_ready else "degraded"
        ),
        "service": "smart-rag-api",
        "version": "1.1.0",
        "vector_store": "pgvector",
        "vector_store_ready": vector_store_ready,
        "features": {
            "auth": True,
            "customers": True,
            "documents": True,
            "rag": True,
            "dynamics_integration": True,
        },
    }


@app.get("/")
def root():
    return {
        "message": "Smart RAG Platform API",
        "version": "1.1.0",
        "docs": "/docs",
        "health": "/health",
        "vector_store": "pgvector",
    }
