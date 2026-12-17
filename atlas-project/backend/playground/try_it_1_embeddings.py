"""Compare ticket-title embeddings from any working directory.

Install the optional dependency with `pip install sentence-transformers`, then run
`python playground/try_it_1_embeddings.py` from the backend directory.
The first run downloads the all-MiniLM-L6-v2 model.
"""

import csv
import pickle
from itertools import islice
from pathlib import Path

import numpy as np


DATA_PATH = Path(__file__).resolve().parents[2] / "data" / "tickets.csv"
CACHE_PATH = Path(__file__).resolve().parent / ".cache" / "ticket_embeddings.pkl"
MODEL_NAME = "all-MiniLM-L6-v2"
NEGATION_TITLES = ["VPN works", "VPN does not work"]


def nearest_neighbors(vectors: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    similarities = vectors @ vectors.T
    np.fill_diagonal(similarities, -np.inf)
    indices = similarities.argmax(axis=1)
    return indices, similarities[np.arange(len(indices)), indices]


def print_table(titles: list[str], indices: np.ndarray, scores: np.ndarray, label: str) -> None:
    width = max(len("Title"), len("Nearest neighbor"), *(len(title) for title in titles))
    print(f"{'Title':<{width}} | {'Nearest neighbor':<{width}} | {label}")
    print(f"{'-' * width}-+-{'-' * width}-+-{'-' * len(label)}")
    for title, index, score in zip(titles, indices, scores):
        print(f"{title:<{width}} | {titles[index]:<{width}} | {score:.3f}")


def load_embeddings(titles: list[str]) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    if CACHE_PATH.exists():
        try:
            with CACHE_PATH.open("rb") as file:
                cache = pickle.load(file)
            if cache["model"] == MODEL_NAME and cache["titles"] == titles:
                print(f"Using cached embeddings from {CACHE_PATH}")
                return cache["vectors"], cache["raw"], cache["negation"]
        except (EOFError, KeyError, OSError, pickle.UnpicklingError, TypeError):
            pass

    from sentence_transformers import SentenceTransformer

    model = SentenceTransformer(MODEL_NAME)
    vectors = model.encode(titles, normalize_embeddings=True)
    raw = model.encode(titles, normalize_embeddings=False)
    negation = model.encode(NEGATION_TITLES, normalize_embeddings=True)
    CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
    with CACHE_PATH.open("wb") as file:
        pickle.dump({"model": MODEL_NAME, "titles": titles, "vectors": vectors,
                     "raw": raw, "negation": negation}, file)
    print(f"Saved embeddings to {CACHE_PATH}")
    return vectors, raw, negation


def main() -> None:
    with DATA_PATH.open(encoding="utf-8-sig", newline="") as file:
        rows = csv.DictReader(file)
        unique_titles = dict.fromkeys(row["title"].strip() for row in rows if row["title"].strip())
        titles = list(islice(unique_titles, 10))

    if len(titles) < 10:
        print(f"Found {len(titles)} unique titles (up to 10 requested).")
    if len(titles) < 2:
        raise ValueError("tickets.csv must contain at least two unique titles")

    vectors, raw, negation = load_embeddings(titles)
    indices, scores = nearest_neighbors(vectors)

    print("Nearest neighbors (normalized embeddings):")
    print_table(titles, indices, scores, "Cosine similarity")

    print(f"\nNegation similarity: {negation[0] @ negation[1]:.3f}")

    raw_indices, raw_scores = nearest_neighbors(raw)
    print("\nNearest neighbors (without requested normalization):")
    print_table(titles, raw_indices, raw_scores, "Dot product")
    print(f"Same rankings: {np.array_equal(indices, raw_indices)}")
    print(f"Raw vector norms: {np.round(np.linalg.norm(raw, axis=1), 3)}")


if __name__ == "__main__":
    main()