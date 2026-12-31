import hashlib
import os
import re
import sqlite3
import uuid
from pathlib import Path
from typing import Literal

from fastembed import SparseTextEmbedding, TextEmbedding
from qdrant_client import QdrantClient, models

DB_PATH = "permitrag.db"
QDRANT_PATH = "./qdrant_data"
COLLECTION_NAME = "gitlab_handbook"
DENSE_MODEL_NAME = "BAAI/bge-small-en-v1.5"
SPARSE_MODEL_NAME = "Qdrant/bm25"

# Map folder/path keywords to fake department roles
ROLE_MAP = {
    "finance": ["Finance"],
    "people-group": ["HR"],
    "hr": ["HR"],
    "engineering": ["Engineering"],
    "security": ["Engineering"],
    "onboarding": ["HR", "Finance", "Engineering", "Intern"],
    "company": ["HR", "Finance", "Engineering", "Intern"],
}

ChunkStrategy = Literal["fixed", "heading", "parent_child"]


def init_db(db_path: str = DB_PATH) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    cur = conn.cursor()
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            user_id TEXT PRIMARY KEY,
            role TEXT NOT NULL
        )
        """
    )
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS documents (
            doc_id TEXT PRIMARY KEY,
            file_path TEXT UNIQUE NOT NULL,
            content_hash TEXT NOT NULL,
            allowed_roles TEXT NOT NULL
        )
        """
    )
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS revoked_docs (
            doc_id TEXT PRIMARY KEY
        )
        """
    )
    # Seed demo users for each role
    demo_users = [
        ("u_hr", "HR"),
        ("u_fin", "Finance"),
        ("u_eng", "Engineering"),
        ("u_intern", "Intern"),
    ]
    cur.executemany(
        "INSERT OR IGNORE INTO users (user_id, role) VALUES (?, ?)", demo_users
    )
    conn.commit()
    return conn


def init_qdrant(collection_name: str = COLLECTION_NAME) -> QdrantClient:
    client = QdrantClient(path=QDRANT_PATH)
    if not client.collection_exists(collection_name):
        client.create_collection(
            collection_name=collection_name,
            vectors_config={
                "dense": models.VectorParams(
                    size=client.get_embedding_size(DENSE_MODEL_NAME),
                    distance=models.Distance.COSINE,
                )
            },
            sparse_vectors_config={
                "bm25": models.SparseVectorParams(
                    modifier=models.Modifier.IDF
                )
            },
        )
    return client


def infer_roles(file_path: Path) -> list[str]:
    lower = str(file_path).lower()
    for keyword, roles in ROLE_MAP.items():
        if keyword in lower:
            return roles
    # Default fallback: Engineering & HR can see general docs
    return ["Engineering", "HR"]


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# ---------- Chunking Strategies ----------

def chunk_fixed(text: str, size: int = 800, overlap: int = 120) -> list[dict]:
    chunks = []
    start = 0
    while start < len(text):
        end = start + size
        chunk_text = text[start:end].strip()
        if chunk_text:
            chunks.append({"text": chunk_text, "parent_text": chunk_text, "heading": ""})
        start += size - overlap
    return chunks


def chunk_heading_aware(text: str, max_chars: int = 1200) -> list[dict]:
    sections = re.split(r"(?m)^(#{1,4}\s+.+)$", text)
    chunks = []
    current_heading = "Root"
    buffer = ""

    for part in sections:
        part = part.strip()
        if not part:
            continue
        if re.match(r"^#{1,4}\s+", part):
            if buffer:
                chunks.append({"text": buffer.strip(), "parent_text": buffer.strip(), "heading": current_heading})
                buffer = ""
            current_heading = part.lstrip("#").strip()
        else:
            candidate = f"{buffer}\n{part}".strip() if buffer else part
            if len(candidate) <= max_chars:
                buffer = candidate
            else:
                if buffer:
                    chunks.append({"text": buffer.strip(), "parent_text": buffer.strip(), "heading": current_heading})
                for sub in chunk_fixed(part, size=max_chars, overlap=100):
                    chunks.append({"text": sub["text"], "parent_text": sub["text"], "heading": current_heading})
                buffer = ""

    if buffer:
        chunks.append({"text": buffer.strip(), "parent_text": buffer.strip(), "heading": current_heading})
    return chunks


def chunk_parent_child(text: str, child_size: int = 350, parent_size: int = 1400) -> list[dict]:
    parents = chunk_fixed(text, size=parent_size, overlap=150)
    chunks = []
    for p in parents:
        children = chunk_fixed(p["text"], size=child_size, overlap=50)
        for c in children:
            chunks.append({"text": c["text"], "parent_text": p["text"], "heading": ""})
    return chunks


def chunk_document(text: str, strategy: ChunkStrategy) -> list[dict]:
    if strategy == "fixed":
        return chunk_fixed(text)
    if strategy == "heading":
        return chunk_heading_aware(text)
    if strategy == "parent_child":
        return chunk_parent_child(text)
    raise ValueError(f"Unknown chunk strategy: {strategy}")


# ---------- Ingestion Pipeline ----------

def ingest_directory(
    docs_dir: str,
    strategy: ChunkStrategy = "heading",
    collection_name: str = COLLECTION_NAME,
) -> dict:
    conn = init_db()
    cur = conn.cursor()
    client = init_qdrant(collection_name)

    dense_model = TextEmbedding(model_name=DENSE_MODEL_NAME)
    sparse_model = SparseTextEmbedding(model_name=SPARSE_MODEL_NAME)

    md_files = list(Path(docs_dir).rglob("*.md"))
    stats = {"scanned": len(md_files), "ingested": 0, "skipped_unchanged": 0, "chunks_added": 0}

    for fp in md_files:
        text = fp.read_text(encoding="utf-8", errors="ignore").strip()
        if not text:
            continue

        file_str = str(fp.resolve())
        content_hash = sha256_text(text)

        cur.execute("SELECT doc_id, content_hash FROM documents WHERE file_path = ?", (file_str,))
        row = cur.fetchone()

        if row and row[1] == content_hash:
            stats["skipped_unchanged"] += 1
            continue

        doc_id = row[0] if row else str(uuid.uuid5(uuid.NAMESPACE_URL, file_str))
        allowed_roles = infer_roles(fp)

        # Remove old chunks if document was updated
        if row:
            client.delete(
                collection_name=collection_name,
                points_selector=models.FilterSelector(
                    filter=models.Filter(
                        must=[models.FieldCondition(key="doc_id", match=models.MatchValue(value=doc_id))]
                    )
                ),
            )

        chunks = chunk_document(text, strategy)
        if not chunks:
            continue

        texts = [c["text"] for c in chunks]
        dense_vecs = list(dense_model.embed(texts))
        sparse_vecs = list(sparse_model.embed(texts))

        points = []
        for idx, (chunk, d_vec, s_vec) in enumerate(zip(chunks, dense_vecs, sparse_vecs)):
            point_id = str(uuid.uuid5(uuid.NAMESPACE_OID, f"{doc_id}:{idx}:{strategy}"))
            points.append(
                models.PointStruct(
                    id=point_id,
                    vector={
                        "dense": d_vec.tolist(),
                        "bm25": models.SparseVector(
                            indices=s_vec.indices.tolist(),
                            values=s_vec.values.tolist(),
                        ),
                    },
                    payload={
                        "doc_id": doc_id,
                        "source": fp.name,
                        "heading": chunk["heading"],
                        "text": chunk["text"],
                        "parent_text": chunk["parent_text"],
                        "allowed_roles": allowed_roles,
                        "strategy": strategy,
                    },
                )
            )

        client.upsert(collection_name=collection_name, points=points)
        cur.execute(
            """
            INSERT INTO documents (doc_id, file_path, content_hash, allowed_roles)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(doc_id) DO UPDATE SET
                content_hash = excluded.content_hash,
                allowed_roles = excluded.allowed_roles
            """,
            (doc_id, file_str, content_hash, ",".join(allowed_roles)),
        )
        conn.commit()
        stats["ingested"] += 1
        stats["chunks_added"] += len(points)

    conn.close()
    return stats


if __name__ == "__main__":
    os.makedirs("./data", exist_ok=True)
    result = ingest_directory("./data", strategy="heading")
    print("Ingestion complete:", result)
