PermitRAG

A permission-aware internal knowledge assistant built on the public GitLab Handbook. Employees ask questions and get cited answers only from documents their role (HR, Finance, Engineering, Intern) is allowed to see.

Main goal is to learn the internal working of these concepts.

What It Does

Access Control: Role filters from the user's login token are applied during Qdrant retrieval (target: 0 unauthorized chunks).

Hybrid Retrieval: Combines BM25 + dense vectors (BGE/E5) with Reciprocal Rank Fusion, then reranks the top 50 down to 5 with a cross-encoder.

Query Rewriting: Resolves follow-up questions and splits multi-part queries before searching.

Incremental Ingestion: Re-embeds only documents that change. Compares fixed-size, heading-aware, and parent-child chunkers.

Evaluation & Security in CI: A 150-question eval set fails the build if Recall@10 drops. Includes automated leak tests (cross-role queries, cache isolation, revoked permissions, and prompt injection).

Stack

Python, FastAPI, Qdrant, PostgreSQL, React, Docker Compose

Benchmarks

Metric

Result

Best Chunker (Recall@10)

—%

Vector-only → Hybrid → +Rerank (Recall@10)

—% → —% → —%

Filtered HNSW Recall (100% / 10% / 1% visible)

—% / —% / —%

p95 Latency

— ms

Unauthorized Retrievals (Leak Tests)

0

Run Locally

git clone https://github.com/AVPiyush/permitrag.git
cd permitrag
cp .env.example .env
docker compose up --build

UI: http://localhost:3000

API Docs: http://localhost:8000/docs

Run Tests & Benchmarks

docker compose exec api python -m scripts.ingest
docker compose exec api pytest tests/eval/
docker compose exec api pytest tests/security/
docker compose exec api python -m scripts.benchmark_hnsw

License

MIT
