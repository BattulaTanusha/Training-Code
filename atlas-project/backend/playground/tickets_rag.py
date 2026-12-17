"""Ticket RAG with Chroma retrieval and a Hugging Face cross-encoder reranker.

Run from the backend directory with `uv run --group rag python playground/tickets_rag.py "VPN drops every hour"`.
Set OPENAI_API_KEY (or ATLAS_LLM_API_KEY) before asking a question. On first run,
the embedding and reranker models are downloaded from Hugging Face.
"""

from __future__ import annotations

import argparse
import csv
import os
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from langchain_chroma import Chroma
from langchain_core.documents import Document
from langchain_core.prompts import ChatPromptTemplate
from langchain_huggingface import HuggingFaceEmbeddings
from langchain_openai import ChatOpenAI
from sentence_transformers import CrossEncoder

DATA_PATH = Path(__file__).resolve().parents[2] / "data" / "tickets.csv"
CHROMA_PATH = Path(__file__).resolve().parents[1] / ".chroma_tickets_rag"
COLLECTION_NAME = "support_tickets"
EMBEDDING_MODEL = "sentence-transformers/all-MiniLM-L6-v2"
RERANKER_MODEL = "cross-encoder/ms-marco-MiniLM-L-6-v2"


def load_tickets() -> list[Document]:
    """Convert every CSV row into a searchable ticket document."""
    documents: list[Document] = []
    with DATA_PATH.open(encoding="utf-8-sig", newline="") as csv_file:
        for row_number, row in enumerate(csv.DictReader(csv_file), start=1):
            ticket_id = row.get("id", "").strip()
            title = row.get("title", "").strip()
            if not ticket_id or not title:
                continue

            metadata = {
                key: value.strip()
                for key, value in row.items()
                if key != "title" and value is not None
            }
            content = "\n".join(
                [f"Ticket: {ticket_id}", f"Issue: {title}"]
                + [f"{key.replace('_', ' ').title()}: {value}" for key, value in metadata.items()]
            )
            documents.append(
                Document(
                    page_content=content,
                    metadata=metadata
                    | {"id": ticket_id, "record_id": f"{ticket_id}-{row_number}"},
                )
            )
    if not documents:
        raise ValueError(f"No valid tickets found in {DATA_PATH}")
    return documents


def sync_vector_store(
    documents: list[Document], embeddings: HuggingFaceEmbeddings
) -> Chroma:
    """Upsert current CSV rows and remove tickets no longer present in the CSV."""
    store = Chroma(
        collection_name=COLLECTION_NAME,
        embedding_function=embeddings,
        persist_directory=str(CHROMA_PATH),
        collection_metadata={"hnsw:space": "cosine"},
    )
    current_ids = [document.metadata["record_id"] for document in documents]
    existing = store.get(include=[])["ids"]
    stale_ids = sorted(set(existing) - set(current_ids))
    if stale_ids:
        store.delete(ids=stale_ids)
    existing_ids = set(existing) - set(stale_ids)
    existing_documents = [
        (document, ticket_id)
        for document, ticket_id in zip(documents, current_ids, strict=True)
        if ticket_id in existing_ids
    ]
    new_documents = [
        (document, ticket_id)
        for document, ticket_id in zip(documents, current_ids, strict=True)
        if ticket_id not in existing_ids
    ]
    if existing_documents:
        store.update_documents(
            ids=[ticket_id for _, ticket_id in existing_documents],
            documents=[document for document, _ in existing_documents],
        )
    if new_documents:
        store.add_documents(
            ids=[ticket_id for _, ticket_id in new_documents],
            documents=[document for document, _ in new_documents],
        )
    print(f"Indexed {len(documents)} tickets in {CHROMA_PATH}")
    return store


def answer_query(query: str, store: Chroma, reranker: CrossEncoder) -> str:
    candidates = store.similarity_search(query, k=20)
    if not candidates:
        return "No matching tickets were found."

    pairs = [(query, document.page_content) for document in candidates]
    scores = reranker.predict(pairs)
    ranked: list[tuple[float, Document]] = sorted(
        zip(scores, candidates, strict=True), key=lambda result: float(result[0]), reverse=True
    )
    context = "\n\n".join(
        f"[Relevance {float(score):.3f}]\n{document.page_content}"
        for score, document in ranked[:5]
    )

    load_dotenv(Path(__file__).resolve().parents[1] / ".env", override=False)
    api_key = os.getenv("OPENAI_API_KEY") or os.getenv("ATLAS_LLM_API_KEY")
    if not api_key:
        raise RuntimeError("Set OPENAI_API_KEY or ATLAS_LLM_API_KEY to generate an answer.")

    model_options: dict[str, Any] = {
        "model": os.getenv("ATLAS_LLM_MODEL", "gpt-4o-mini"),
        "api_key": api_key,
        "temperature": 0,
    }
    base_url = os.getenv("ATLAS_LLM_BASE_URL")
    if base_url:
        model_options["base_url"] = base_url
    llm = ChatOpenAI(**model_options)
    prompt = ChatPromptTemplate.from_messages(
        [
            (
                "system",
                "Answer the user's question using only the supplied support-ticket records. "
                "Summarize relevant patterns and cite ticket IDs. If the records do not "
                "contain enough information, say so; do not invent troubleshooting details.",
            ),
            ("human", "Question: {question}\n\nTicket records:\n{context}"),
        ]
    )
    response = (prompt | llm).invoke({"question": query, "context": context})
    return str(response.content)


def main() -> None:
    parser = argparse.ArgumentParser(description="Ask questions about support tickets.")
    parser.add_argument("query", help="Question to answer from the ticket CSV")
    args = parser.parse_args()

    embeddings = HuggingFaceEmbeddings(
        model_name=EMBEDDING_MODEL,
        encode_kwargs={"normalize_embeddings": True},
    )
    store = sync_vector_store(load_tickets(), embeddings)
    reranker = CrossEncoder(RERANKER_MODEL)
    print(answer_query(args.query, store, reranker))


if __name__ == "__main__":
    main()