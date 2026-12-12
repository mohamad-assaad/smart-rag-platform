# Smart RAG Platform

A full-stack customer knowledge and document intelligence platform that turns uploaded text into searchable knowledge, retrieves relevant passages, and returns answers with traceable sources. The project also includes an optional Microsoft Dynamics 365 / Dataverse connector.

**[Live application](https://smart-rag-frontend.onrender.com/) | [API documentation](https://smart-rag-platform.onrender.com/docs) | [API health](https://smart-rag-platform.onrender.com/health) | [Cloud deployment branch](https://github.com/mohamad-assaad/smart-rag-platform/tree/cloud-deployment)**

> Portfolio demo: use synthetic, non-confidential data only. The hosted version runs in local extractive mode, without a paid LLM API. Dynamics import is disabled in the public deployment. Cloud hosting is subject to provider free-tier limits and cold starts.

## Key Features

- React administrative workspace with customer management, document upload and question answering.
- JWT authentication, bcrypt password hashing and user-scoped access to customer records, documents and chunks.
- UTF-8 text ingestion, automatic chunking and embedding storage in PostgreSQL with pgvector.
- Keyword, vector and hybrid retrieval, with source excerpts and relevance scores.
- Local feature-hashing embeddings and extractive answers; optional OpenAI integration for configured environments.
- Redis answer caching, API rate limiting and resource quotas.
- Optional Dynamics 365 CRM import through Microsoft Entra ID and the Dataverse Web API.
- Docker Compose local development and GitHub-triggered cloud deployments.

## Technology Stack

| Layer | Technology |
| --- | --- |
| Frontend | React, TypeScript, Vite, CSS |
| Backend | Python, FastAPI, SQLAlchemy |
| Database and vectors | PostgreSQL, pgvector |
| Cache and rate limiting | Redis / Upstash |
| Authentication | JWT, bcrypt |
| Retrieval | Keyword scoring, cosine similarity, hybrid ranking |
| Answer engine | Local extractive mode; optional OpenAI |
| Enterprise integration | Dynamics 365, Dataverse Web API, Microsoft Entra ID |
| Infrastructure | Docker Compose, Render, Neon, Upstash, GitHub |

## Cloud Architecture

```mermaid
flowchart TD
    U[User browser] --> F[React / Render Static Site]
    F -->|HTTPS REST API / JWT| B[FastAPI / Render Web Service]
    B --> P[(Neon PostgreSQL + pgvector)]
    B --> R[(Upstash Redis)]
    B --> L[Local extractive answer engine]
    B -. Optional .-> O[OpenAI API]
    B -. Optional .-> D[Dynamics 365 / Dataverse]
```

The frontend and API are deployed separately on Render. Neon stores application records and embeddings; Upstash provides answer caching and request counters. The public demo does not require an OpenAI API key or CRM credentials.

## Retrieval Pipeline

1. Register or sign in and create a customer workspace.
2. Upload a UTF-8 `.txt` knowledge document.
3. The backend stores the document and splits its content into chunks.
4. Each chunk receives a 1,536-dimensional embedding when applicable, stored in pgvector.
5. Select an indexed document and enter a question.
6. Keyword and/or vector retrieval identifies relevant chunks; hybrid mode combines their scores.
7. The local answer engine extracts relevant passages from the retrieved content (or an optional configured LLM generates an answer).
8. The frontend displays the answer and its supporting sources. Redis can cache responses for repeated questions.

### Try the demo

Create a text file named `sample.txt` containing synthetic data:

```text
Customer: TechNova Solutions
Subscription: Enterprise Plan
Annual Contract Value: $24,000
Renewal Date: March 15, 2027
Support Level: Premium
```

Create a customer, upload and index the file, then select it in **Ask AI** and enter:

```text
What is the annual contract value?
```

The extractive response should include the relevant `$24,000` passage. Open **Show sources** to inspect the retrieved evidence. No fixed CRM-specific question list is required.

## Optional Dynamics 365 Integration

The connector is designed to authenticate using Microsoft Entra ID client credentials, retrieve customer profile records through the Dataverse Web API, convert CRM JSON into text, and index that text through the same retrieval pipeline.

The original example uses a custom Customer Profile table. Configuration depends on the target Dataverse environment and application user permissions. Keep all credentials server-side; use environment variables and least-privilege access.

**Public deployment:** `ENABLE_DYNAMICS_INTEGRATION=false`. The connector is retained for private, authorized environments. Do not enable it for unverified public accounts without reviewing authorization, quotas and data handling.

## Security and Resource Controls

The backend implements JWT authentication, ownership checks, configured CORS origins, Redis fixed-window request limits, and PostgreSQL-backed resource quotas. Transaction-scoped locks serialize relevant quota checks and writes on the protected creation paths.

### Default request limits

| Operation | Scope | Limit |
| --- | --- | --- |
| Registration | Client IP | 3/hour |
| Login | Client IP | 10/15 minutes |
| Customer creation | Account | 10/hour |
| Document creation and upload (combined) | Account | 10/hour |
| Chunk creation | Account | 10/hour |
| Chunk reads | Account | 60/hour |
| Vector indexing | Account | 10/hour |
| Keyword and vector search (combined) | Account | 30/hour |
| Ask AI | Account | 30/hour |
| Ask AI | Platform | 500/24 hours |

Rate-limited endpoints return HTTP 429 when a request exceeds its counter, and HTTP 503 if the rate limiter cannot access Redis. Client-IP handling behind the hosted reverse proxy still needs verification.

### Default resource quotas

| Resource | Per account | Platform |
| --- | ---: | ---: |
| Registered accounts | — | 100 |
| Customers | 5 | 200 |
| Documents | 10 | 300 |
| Original document content | 10 MiB | 30 MiB |
| Chunks | 1,000 | 5,000 |
| Stored vectors | 1,000 | 5,000 |

Additional limits: 2 MiB per document and 200 chunks per document. Storage quotas count original text bytes, not total database disk usage. These controls reduce resource abuse but are not a guarantee against service exhaustion or charges. They are not a substitute for a security audit.

## Local Development

### Prerequisites

- Git
- Docker Desktop or Docker Engine with Docker Compose
- Node.js and npm compatible with the frontend dependencies

### 1. Clone the cloud-ready branch

```bash
git clone -b cloud-deployment https://github.com/mohamad-assaad/smart-rag-platform.git
cd smart-rag-platform
```

### 2. Configure the environment

Use the repository's `.env.example` as a starting point for a local root `.env` file. Set a strong random `JWT_SECRET_KEY` of at least 32 characters and configure the local database password and connection settings consistently with Docker Compose. Never commit real credentials.

Relevant settings include:

| Variable | Purpose |
| --- | --- |
| `DATABASE_URL` | PostgreSQL connection string, using the psycopg driver when appropriate |
| `REDIS_URL` | Redis connection string; use TLS (`rediss://`) for the hosted Redis instance |
| `JWT_SECRET_KEY` | Server-only signing secret |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | JWT lifetime |
| `CORS_ORIGINS` | Comma-separated allowed frontend origins |
| `USE_OPENAI_EMBEDDINGS` | Set `false` for local embeddings |
| `OPENAI_API_KEY` | Leave unset for local extractive mode |
| `ENABLE_DYNAMICS_INTEGRATION` | Set `false` unless privately configuring the connector |

Set `VITE_API_BASE_URL=http://127.0.0.1:8000` in `frontend/.env` for local frontend development. Vite variables are public build-time configuration; never put secrets in them.

### 3. Start the backend services

```bash
docker compose up -d --build
```

The Compose services are `api`, `postgres` and `redis`.

### 4. Start the frontend

```bash
cd frontend
npm install
npm run dev
```

Open [http://localhost:5173](http://localhost:5173). The API runs at [http://127.0.0.1:8000](http://127.0.0.1:8000), with Swagger at `/docs` and a health endpoint at `/health`.

## API Overview

| Method | Endpoint | Purpose |
| --- | --- | --- |
| POST | `/auth/register` | Register an account |
| POST | `/auth/login` | Obtain an access token |
| GET | `/auth/me` | Retrieve current user |
| GET / POST | `/customers` | List or create customers |
| GET / POST | `/customers/{customer_id}/documents` | List or create documents |
| POST | `/customers/{customer_id}/documents/upload` | Upload text file |
| GET / POST | `/documents/{document_id}/chunks` | Read or create chunks |
| POST | `/documents/{document_id}/vectors` | Index embeddings |
| POST | `/rag/search` | Keyword retrieval |
| POST | `/rag/vector-search` | Vector retrieval |
| POST | `/rag/answer` | Retrieve context and answer |
| GET | `/health` | API and vector-store readiness |

Protected endpoints require a Bearer token. See Swagger for request and response schemas.

## Repository Structure

```text
smart-rag-platform/
├── backend/
│   ├── app/
│   │   ├── main.py
│   │   ├── auth.py
│   │   ├── database.py
│   │   ├── models.py
│   │   ├── cache.py
│   │   ├── rate_limiter.py
│   │   ├── global_limits.py
│   │   ├── vector_store.py
│   │   ├── customers/
│   │   ├── documents/
│   │   ├── rag/
│   │   └── integrations/
│   ├── Dockerfile
│   └── requirements.txt
├── frontend/
│   └── src/
│       ├── App.tsx
│       ├── App.css
│       └── index.css
├── docker-compose.yml
└── README.md
```

## Deployment and Validation Status

- Frontend and backend deployed on Render from `cloud-deployment`.
- Cloud registration/login, customer creation, text upload, indexing and answer retrieval demonstrated before the latest security release.
- Local access-isolation and cache behavior tested during development.
- Local backend health and login rate limiting verified after adding security controls.
- Security release `ba94c72` deployed successfully to Render; full cloud quota rejection, proxy behavior and post-release end-to-end security validation remain outstanding.

## Current Limitations and Roadmap

- The public answer engine extracts text rather than generating responses with a large language model. Local feature-hashing embeddings are not equivalent to learned semantic embeddings.
- Text files only; PDF, DOCX and other formats are planned.
- Uploaded document selection in the current frontend is session-based; persistent document discovery is a future improvement.
- Free hosting may sleep during inactivity, causing slow initial requests.
- Email verification, stronger anti-abuse controls, request-body limits, automated security tests and operational monitoring are future improvements.
- Future enterprise features include background indexing, workspace roles and permissions, additional connectors and improved analytics.

## Project Purpose

Built by Mohamad Assaad as a portfolio and educational project to demonstrate full-stack engineering, document retrieval, vector databases, cloud deployment, API security controls and enterprise integration design.

This is a demonstration application, not a production-certified service. No open-source license is asserted by this README.
