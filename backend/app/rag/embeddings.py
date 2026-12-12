import hashlib
import math
import os
import re
import logging

from openai import OpenAI


logger = logging.getLogger(__name__)

EMBEDDING_DIMENSION = 1536


def tokenize_text(text: str) -> list[str]:
    return re.findall(
        r"\b\w+\b",
        text.lower(),
        flags=re.UNICODE,
    )


def generate_mock_embedding(text: str) -> list[float]:
    tokens = tokenize_text(text)

    vector = [0.0] * EMBEDDING_DIMENSION

    for token in tokens:
        token_hash = hashlib.sha256(
            token.encode("utf-8")
        ).hexdigest()

        index = int(token_hash[:16], 16) % EMBEDDING_DIMENSION

        vector[index] += 1.0

    magnitude = math.sqrt(
        sum(value * value for value in vector)
    )

    if magnitude > 0:
        vector = [
            value / magnitude
            for value in vector
        ]

    return vector


def generate_openai_embedding(text: str) -> list[float]:
    api_key = os.getenv("OPENAI_API_KEY")

    if not api_key:
        raise RuntimeError(
            "OPENAI_API_KEY is not configured."
        )

    model = os.getenv(
        "OPENAI_EMBEDDING_MODEL",
        "text-embedding-3-small",
    )

    client = OpenAI(api_key=api_key)

    response = client.embeddings.create(
        model=model,
        input=text,
    )

    embedding = response.data[0].embedding

    if len(embedding) != EMBEDDING_DIMENSION:
        raise ValueError(
            "Unexpected embedding dimension."
        )

    return embedding


def generate_embedding(text: str) -> list[float]:
    use_openai_embeddings = (
        os.getenv(
            "USE_OPENAI_EMBEDDINGS",
            "false",
        ).lower() == "true"
    )

    if use_openai_embeddings:
        return generate_openai_embedding(text)

    return generate_mock_embedding(text)


def get_embedding_status() -> dict:
    use_openai_embeddings = (
        os.getenv(
            "USE_OPENAI_EMBEDDINGS",
            "false",
        ).lower() == "true"
    )

    api_key = os.getenv("OPENAI_API_KEY")

    model = os.getenv(
        "OPENAI_EMBEDDING_MODEL",
        "text-embedding-3-small",
    )

    if use_openai_embeddings:
        return {
            "provider": "openai",
            "model": model,
            "enabled": bool(api_key),
            "api_key_configured": bool(api_key),
            "dimension": EMBEDDING_DIMENSION,
        }

    return {
        "provider": "local",
        "model": "feature-hashing",
        "enabled": True,
        "api_key_configured": bool(api_key),
        "dimension": EMBEDDING_DIMENSION,
        "cost": "free",
    }
