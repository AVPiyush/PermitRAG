PermitRAG

A permission-aware internal knowledge assistant with benchmarked hybrid retrieval, cross-encoder reranking, and automated leak testing.

PermitRAG answers employee questions over the public GitLab Handbook with strict, token-driven role-based access control (RBAC). Users only ever receive cited answers from documents their role (HR, Finance, Engineering, Intern) is authorized to see.

Unlike toy RAG demos, this project treats retrieval as a measurable engineering system: every chunking strategy, index parameter, and ranking stage is benchmarked for quality vs. latency, gated in CI, and stress-tested against data-leak scenarios.

Architecture & Data Flow

User Query + Auth Token (JWT)
       │
       ▼
┌─────────────────────┐
│   Query Rewriter    │  Resolves follow-ups & splits multi-part queries
└──────────┬──────────┘
           │
           ▼
┌──────────────────────────────────────────────────────────┐
│                  Hybrid Retrieval (Qdrant)               │
│  • Hard RBAC filter injected from JWT (pre-retrieval)    │
│  • Dense vectors (BGE / E5) + Sparse BM25                │
│  • Merged via Reciprocal Rank Fusion (RRF) -> Top 50     │
└──────────┬───────────────────────────────────────────────┘
           │
           ▼
┌─────────────────────┐
│ Cross-Encoder Rerank│  Reranks Top 50 -> Top 5 chunks
└──────────┬──────────┘
           │
           ▼
┌─────────────────────┐
│    LLM Synthesis    │  Generates grounded answer with inline citations
└─────────────────────┘

Core Stack

Backend: Python, FastAPI

Vector Database: Qdrant (HNSW with payload-based RBAC filtering)

Relational Database: PostgreSQL (users, roles, document permissions, ingestion hashes)

Retrieval & ML: BGE/E5 embeddings, BM25, Reciprocal Rank Fusion, Cross-Encoder reranker

Frontend: Lightweight React UI (role switcher, chat interface, citation & latency inspector)

Infrastructure: Docker Compose, GitHub Actions CI

Key Features

Incremental Ingestion: Parses Markdown sections from the GitLab Handbook, maps sections to synthetic departments/roles in PostgreSQL, and re-embeds only changed documents via content hashing.

Three Chunking Strategies: Side-by-side implementations of fixed-size, heading-aware, and parent-child chunkers.

Zero-Trust Retrieval Filtering: Role filters are extracted from the verified login token and applied during Qdrant retrieval—never as a post-filter.

Query Rewriting: Resolves conversational follow-ups and decomposes multi-part questions before retrieval.

Evaluation in CI: A 150-question golden test suite runs on every pull request; any change that degrades Recall@10 below the baseline threshold fails the build.

Adversarial Leak Suite: Automated security tests verifying zero cross-role leakage across four attack vectors:

Direct unauthorized query (e.g., Intern requesting Finance docs)

Cache poisoning / cross-role cached response reuse

Immediate permission revocation on previously indexed documents

Prompt injection embedded inside accessible documents

Benchmarks & Results

Note: Replace the placeholder values below with your measured numbers after running the benchmark scripts.

1. Chunking Strategy Comparison

Chunker

Avg. Chunk Size (tokens)

Index Size (MB)

Recall@10

Fixed-Size

—

—

—%

Heading-Aware

—

—

—%

Parent-Child

—

—

—%

2. Retrieval & Reranking Pipeline (Quality vs. Latency)

Stage

Recall@10

nDCG@5

p95 Latency (ms)

Notes

Dense Vector Only

—%

—

— ms

Baseline

Hybrid (BM25 + Dense + RRF)

—%

—

— ms

+—% Recall@10 over dense

Hybrid + Cross-Encoder (Top 50 → 5)

—%

—

— ms

+— nDCG@5, +— ms latency

3. Filtered HNSW Selectivity Benchmark

Strict RBAC filters can degrade HNSW recall or spike latency depending on graph connectivity. Below are results comparing search performance across three visibility tiers (using tuned M, ef_construction, and ef_search):

User Visibility (% of Corpus)

Recall vs. Exact Search

p95 Latency (ms)

Strategy / Notes

100%

—%

— ms

Full corpus

10%

—%

— ms

Department-scoped filter

1%

—%

— ms

Highly restricted filter

4. Security & Leak Tests

Adversarial tests run: —

Unauthorized chunks retrieved: 0 (Target: 0)

Quickstart

Prerequisites

Docker & Docker Compose

Python 3.11+ (for local benchmark scripts)

An LLM API key (set in .env)

Run Locally

# 1. Clone the repository
git clone https://github.com/<your-username>/permitrag.git
cd permitrag

# 2. Configure environment variables
cp .env.example .env

# 3. Start PostgreSQL, Qdrant, FastAPI backend, and React UI
docker compose up --build

Once running:

UI: http://localhost:3000

API Docs (Swagger): http://localhost:8000/docs

Qdrant Dashboard: http://localhost:6333/dashboard

Ingest Data & Run Evaluation

# Ingest GitLab Handbook subset and assign role permissions
docker compose exec api python -m scripts.ingest

# Run the 150-question retrieval evaluation suite
docker compose exec api pytest tests/eval/

# Run RBAC & prompt-injection leak tests
docker compose exec api pytest tests/security/

# Run HNSW filtered selectivity benchmarks
docker compose exec api python -m scripts.benchmark_hnsw

Project Structure

permitrag/
├── backend/
│   ├── app/
│   │   ├── api/            # FastAPI routes (auth, chat, admin/ingest)
│   │   ├── auth/           # JWT handling & RBAC filter builders
│   │   ├── ingestion/      # Parsers, hash tracking, chunkers
│   │   ├── retrieval/      # Qdrant hybrid search, RRF, reranker, rewriter
│   │   └── db/             # PostgreSQL models & migrations
│   ├── scripts/            # Ingestion & HNSW benchmark scripts
│   └── tests/
│       ├── eval/           # 150-question golden dataset & CI gate
│       └── security/       # Leak, cache-isolation, revocation & injection tests
├── frontend/               # Minimal React UI (role switcher + citation viewer)
├── .github/workflows/      # CI pipeline (unit, security, & eval regression gate)
├── docker-compose.yml
└── README.md

License

MIT
