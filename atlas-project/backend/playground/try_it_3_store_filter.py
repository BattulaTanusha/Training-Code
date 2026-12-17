"""Day 11, Try it 3: compare Chroma metrics and metadata filtering.

Run from the backend directory after `uv sync --group rag`:
    uv run --group rag python playground/try_it_3_store_filter.py

This uses the eleven-article corpus and heading chunker from the Day 11 reference.
Its persistent Chroma data lives in .chroma_day11_try3, separate from app data.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import chromadb
import numpy as np
from sentence_transformers import SentenceTransformer

MODEL_NAME = "sentence-transformers/all-MiniLM-L6-v2"
CHROMA_PATH = Path(__file__).resolve().parents[1] / ".chroma_day11_try3"
QUESTION = "VPN keeps dropping at home"

HELP = (
    "## Need more help?\nContact the Acme service desk on extension 4000, "
    "or raise a ticket in the portal. Include your asset tag and a screenshot "
    "of any error."
)


def article(
    doc_id: str,
    title: str,
    team: str,
    status: str,
    updated: int,
    sections: list[tuple[str, str]],
    footer: bool = True,
) -> dict[str, Any]:
    text = f"# {title}\n\n" + "\n\n".join(
        f"## {heading}\n{body}" for heading, body in sections
    )
    if footer:
        text += "\n\n" + HELP
    return {
        "id": doc_id,
        "title": title,
        "team": team,
        "status": status,
        "updated": updated,
        "url": f"https://help.acme.example/{doc_id}",
        "text": text,
    }


# The corpus below is the Atlas help corpus from the Day 11 reference notebook.
CORPUS = [
    article(
        "kb-42", "Fix VPN drops on home Wi-Fi", "network", "published", 20260312,
        [
            ("Symptoms", "The Acme VPN client, version 2.4 or later, disconnects every few minutes on home Wi-Fi and then reconnects on its own. Video calls freeze and large file transfers restart from the beginning. The office network is not affected, and colleagues on a cable connection usually see no drops at all."),
            ("Check your connection first", "Before changing any settings, run Acme Network Check from the Start menu. If it reports packet loss above 2 percent, restart your home router and test again. If you can, connect with a network cable for ten minutes to rule out weak Wi-Fi as the cause."),
            ("Lower the MTU", "Most drops on home Wi-Fi come from packets that are too large for the home router, which then fragments or silently drops them. The fix is to lower the maximum transmission unit, or MTU, of the VPN adapter. Open the Acme VPN client and go to Settings, then Advanced, then Network adapter, and find the field labelled MTU. The default value is 1500. Set it to 1400. Save, disconnect and connect again. If the drops continue, try 1380."),
            ("Still dropping?", "Export the client log from Help, then Export logs, and raise a ticket for the network team with the log attached. Mention your router model and your internet provider."),
        ],
    ),
    article(
        "kb-05", "VPN disconnects every few minutes (client 1.x)", "network", "archived", 20220310,
        [("Fix", "VPN disconnects every few minutes with the old 1.x client. Uninstall the client, reinstall version 1.9, and set the MTU to 1500. Do not change any other adapter settings.")],
        footer=False,
    ),
    article(
        "kb-08", "Install the Acme VPN client", "network", "published", 20260105,
        [
            ("Download", "Open the Software Center on your Acme laptop and search for Acme VPN. Choose version 2.4 or later. Home computers are not supported."),
            ("Install", "Click Install and wait for the progress bar to finish. Restart the laptop when asked. The client appears in the system tray as a grey shield."),
            ("Sign in", "Click the shield, choose Connect, and sign in with your Acme email and password. Approve the MFA prompt on your phone. The shield turns green when you are connected."),
        ],
    ),
    article(
        "kb-61", "Connect to office Wi-Fi", "network", "published", 20251120,
        [
            ("Staff network", "Join the AcmeCorp network and sign in with your Acme email and password. The laptop remembers the network after the first time."),
            ("Guests", "Visitors join AcmeGuest. The reception desk prints a daily code. Guest access lasts eight hours and cannot reach internal systems."),
        ],
    ),
    article(
        "kb-70", "Acme network acceptable use policy", "network", "published", 20250601,
        [
            ("Purpose", "This policy sets out how Acme staff may use the corporate network, the VPN, office Wi-Fi and internet access. It applies to all employees, contractors and visitors who connect to any Acme network, at the office, at home or while travelling."),
            ("Acceptable use", "The network and the VPN are provided for business purposes. Limited personal use is allowed when it does not affect performance, security or other users. Streaming video, large downloads and peer-to-peer software over the VPN are not allowed, because they slow the tunnel for everyone."),
            ("Security responsibilities", "Keep the VPN client and the operating system up to date. Never share your password or MFA codes. Lock your screen when you leave your desk. Report lost laptops and phones to the service desk within one hour. Do not connect personal routers, switches or access points to the office network."),
            ("Monitoring", "Acme monitors network and VPN traffic to protect its systems and data. Monitoring follows applicable law and the Acme privacy notice. Logs are kept for ninety days and are only reviewed by the security team."),
            ("Remote work", "Staff working from home must connect through the VPN to reach internal systems. Home networks should use WPA2 or WPA3 encryption and a strong router password. Public Wi-Fi may be used only with the VPN connected for the whole session."),
            ("Breaches", "Breaking this policy can lead to the loss of network access and to disciplinary action. Questions about the policy go to the security team through the service desk."),
        ],
        footer=False,
    ),
    article(
        "kb-17", "Reset your password", "identity", "published", 20260210,
        [
            ("Self-service reset", "Go to the Acme password portal and choose Forgot password. Enter your Acme email, approve the MFA prompt, and choose a new password. The new password works on your laptop, email and the VPN within five minutes."),
            ("If the reset link expired", "Reset links expire after 15 minutes. If yours expired, start again from the portal and use the new link straight away. After three expired links in one hour the portal locks for 30 minutes; the service desk can unlock it sooner."),
            ("Password rules", "Passwords need at least 14 characters and cannot reuse any of your last five passwords. A passphrase of four unrelated words is easiest to remember."),
        ],
    ),
    article(
        "kb-51", "Set up multi-factor authentication", "identity", "published", 20251015,
        [
            ("Install the app", "Install Acme Authenticator from your phone's app store. Personal and company phones are both supported."),
            ("Register your phone", "Sign in to the Acme account page, choose Security, then Add device, and scan the QR code with the app. Approve the test prompt to finish."),
            ("Lost or new phone", "If you lose your phone, call the service desk to reset MFA. Bring photo ID if you are in the office. Register the new phone the same day."),
        ],
    ),
    article(
        "kb-33", "Request access to a shared drive", "identity", "published", 20250918,
        [
            ("How to request", "Open the access portal, search for the drive by name, and choose Request access. Say what you need it for and for how long."),
            ("Approval times", "The drive owner approves requests, usually within one working day. Access to Finance and HR drives also needs your manager's approval."),
        ],
    ),
    article(
        "kb-23", "Fix printer jams and faded prints", "hardware", "published", 20250722,
        [
            ("Paper jams", "Open the front door, pull jammed paper out slowly in the direction of the paper path, and close the door. Use only 80 gsm paper; thicker paper jams on double-sided jobs."),
            ("Faded prints", "Faded pages mean the toner is low. Replacement toner is in the supply cupboard on each floor; the printer shows which colour is low."),
            ("Printer offline", "If the printer shows as offline, check that it is on and connected to AcmeCorp Wi-Fi, then remove and add it again from Settings, Printers."),
        ],
    ),
    article(
        "kb-30", "Set an out-of-office reply in Outlook", "software", "published", 20251201,
        [
            ("Turn it on", "In Outlook, open Settings, then Automatic replies. Turn on automatic replies, set the start and end dates, and write separate messages for people inside and outside Acme."),
            ("On your phone", "In the Outlook mobile app, open Settings, tap your account, then Automatic replies."),
        ],
    ),
    article(
        "kb-45", "Laptop will not power on", "hardware", "published", 20260120,
        [
            ("First checks", "Plug in the Acme charger and wait 15 minutes; a fully drained battery shows no lights at first. Then hold the power button for 20 seconds to reset the power controller."),
            ("Still nothing", "Raise a ticket for the hardware team with your asset tag. A loan laptop can be collected from the IT bar the same day."),
        ],
    ),
]


@dataclass(frozen=True)
class Chunk:
    id: str
    text: str
    meta: dict[str, Any]


def chunk(doc: dict[str, Any], size: int = 180, overlap: int = 30) -> list[Chunk]:
    metadata = {
        "doc_id": doc["id"],
        "title": doc["title"],
        "team": doc["team"],
        "status": doc["status"],
        "updated": doc["updated"],
        "url": doc["url"],
    }
    chunks: list[Chunk] = []
    for block in re.split(r"^## ", doc["text"], flags=re.M)[1:]:
        heading, _, body = block.partition("\n")
        words = body.split()
        for start in range(0, max(len(words) - overlap, 1), size - overlap):
            chunks.append(
                Chunk(
                    id=f"{doc['id']}:{len(chunks)}",
                    text=f"{doc['title']} > {heading.strip()}\n"
                    + " ".join(words[start : start + size]),
                    meta=metadata,
                )
            )
    return chunks


def create_collections(
    client: chromadb.ClientAPI,
) -> tuple[Any, Any, Any]:
    cosine = get_metric_collection(client, "atlas_kb", "cosine")
    l2 = get_metric_collection(client, "atlas_kb_l2", "l2")
    inner_product = get_metric_collection(client, "atlas_kb_unnormalised", "ip")
    return cosine, l2, inner_product


def get_metric_collection(client: chromadb.ClientAPI, name: str, metric: str) -> Any:
    try:
        collection = client.get_collection(name)
    except Exception as error:
        message = str(error).lower()
        if not any(phrase in message for phrase in ("does not exist", "not found")):
            raise
        metadata = {"hnsw:space": metric} if metric != "l2" else None
        return client.create_collection(name, metadata=metadata)

    actual_metric = (collection.metadata or {}).get("hnsw:space", "l2")
    if actual_metric == metric:
        return collection

    client.delete_collection(name)
    metadata = {"hnsw:space": metric} if metric != "l2" else None
    replacement = client.create_collection(name, metadata=metadata)
    print(
        f"Recreated {name}: existing metric {actual_metric!r} did not match "
        f"required metric {metric!r}. This exercise uses its own Chroma path."
    )
    return replacement


def load_chunks(
    collections: tuple[Any, Any, Any], chunks: list[Chunk], model: SentenceTransformer
) -> None:
    texts = [item.text for item in chunks]
    normalized = model.encode(texts, normalize_embeddings=True)
    raw = model.encode(texts, normalize_embeddings=False)
    lengths = np.sqrt(np.array([len(item.text.split()) for item in chunks]))[:, None]
    vectors = (normalized, raw, normalized * lengths)
    keep_ids = {item.id for item in chunks}
    for collection, embeddings in zip(collections, vectors):
        stale_ids = set(collection.get(include=[])["ids"]) - keep_ids
        if stale_ids:
            collection.delete(ids=list(stale_ids))
        collection.upsert(
            ids=[item.id for item in chunks],
            documents=texts,
            embeddings=embeddings.tolist(),
            metadatas=[item.meta for item in chunks],
        )


def query_collection(
    collection: Any,
    query_vector: np.ndarray,
    n_results: int = 4,
    where: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    options: dict[str, Any] = {
        "query_embeddings": [query_vector.tolist()],
        "n_results": n_results,
        "include": ["documents", "metadatas", "distances"],
    }
    if where is not None:
        options["where"] = where
    result = collection.query(**options)
    return [
        {"id": item_id, "document": document, "metadata": metadata, "distance": distance}
        for item_id, document, metadata, distance in zip(
            result["ids"][0],
            result["documents"][0],
            result["metadatas"][0],
            result["distances"][0],
        )
    ]


def print_metric_comparison(
    cosine_results: list[dict[str, Any]], l2_results: list[dict[str, Any]]
) -> None:
    print("\nCosine vs L2 (L2 column is squared Euclidean distance):")
    print(f"{'Cosine ID':<12} {'Cosine score (1 - distance)':>29}  {'L2 ID':<12} {'L2 squared distance':>21}")
    for cosine, l2 in zip(cosine_results, l2_results):
        print(
            f"{cosine['id']:<12} {1 - cosine['distance']:>29.4f}  "
            f"{l2['id']:<12} {l2['distance']:>21.4f}"
        )
    cosine_ids = [item["id"] for item in cosine_results]
    l2_ids = [item["id"] for item in l2_results]
    print(f"Cosine ranking: {cosine_ids}")
    print(f"L2 ranking:     {l2_ids}")
    print(f"Ranking changed: {cosine_ids != l2_ids}")
    scores_changed = any(
        not np.isclose(1 - cosine["distance"], 1 - l2["distance"])
        for cosine, l2 in zip(cosine_results, l2_results)
    )
    print(f"Displayed scores changed: {scores_changed}")


def compare_metrics(
    cosine: Any, l2: Any, query_vector: np.ndarray
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    cosine_results = query_collection(cosine, query_vector, n_results=4)
    l2_results = query_collection(l2, query_vector, n_results=4)
    print_metric_comparison(cosine_results, l2_results)
    return cosine_results, l2_results


def print_search_results(label: str, results: list[dict[str, Any]]) -> None:
    print(f"\n{label}")
    print(f"{'Chunk ID':<12} {'Cosine score':>13} {'Team':<12} {'Title'}")
    for result in results:
        print(
            f"{result['id']:<12} {1 - result['distance']:>13.4f} "
            f"{result['metadata']['team']:<12} {result['metadata']['title']}"
        )


def search_with_filter(
    collection: Any,
    query_vector: np.ndarray,
    team: str | None = None,
    k: int = 5,
) -> list[dict[str, Any]]:
    where = {"team": team} if team else None
    return query_collection(collection, query_vector, n_results=k, where=where)


def demonstrate_filter_order(
    collection: Any, query_vector: np.ndarray, team: str = "hardware"
) -> None:
    global_top_five = query_collection(collection, query_vector, n_results=5)
    after_filter = [
        result for result in global_top_five if result["metadata"].get("team") == team
    ]
    before_filter = search_with_filter(collection, query_vector, team=team, k=5)
    print(f"\n8. Filter-after-top-5 demonstration (team={team!r}):")
    print(f"Incorrect approach results: {len(after_filter)} { [item['id'] for item in after_filter] }")
    print(f"Correct approach results:   {len(before_filter)} { [item['id'] for item in before_filter] }")
    print(
        "Filtering after global top-5 can discard other teams' hits and leave fewer "
        "results, even when matching-team chunks exist. Filtering in Chroma first "
        "ranks only that team's chunks."
    )


def main() -> None:
    chunks = [item for doc in CORPUS for item in chunk(doc)]
    client = chromadb.PersistentClient(path=str(CHROMA_PATH))
    cosine, l2, inner_product = create_collections(client)

    print("1. Collections")
    for collection in (cosine, l2, inner_product):
        metric = (collection.metadata or {}).get("hnsw:space", "l2 (Chroma default)")
        print(f"{collection.name}: metric={metric}")

    model = SentenceTransformer(MODEL_NAME)
    collections = (cosine, l2, inner_product)
    load_chunks(collections, chunks, model)
    load_chunks(collections, chunks, model)
    cosine_ids = set(cosine.get(include=[])["ids"])
    l2_ids = set(l2.get(include=[])["ids"])
    assert cosine.count() == l2.count() == len(chunks)
    assert cosine_ids == l2_ids == {item.id for item in chunks}
    cosine_records = cosine.get(include=["documents", "metadatas"])
    l2_records = l2.get(include=["documents", "metadatas"])
    cosine_content = {
        item_id: (document, metadata)
        for item_id, document, metadata in zip(
            cosine_records["ids"], cosine_records["documents"], cosine_records["metadatas"]
        )
    }
    l2_content = {
        item_id: (document, metadata)
        for item_id, document, metadata in zip(
            l2_records["ids"], l2_records["documents"], l2_records["metadatas"]
        )
    }
    assert cosine_content == l2_content
    print(
        f"\n2. Chunks loaded: {len(chunks)} per collection; IDs, documents, and "
        f"metadata match: {cosine_content == l2_content}"
    )
    print(f"Idempotent upsert check: {cosine.count()} chunks after two loads")

    raw_sample = model.encode(
        [item.text for item in chunks[:5]], normalize_embeddings=False
    )
    norms = np.linalg.norm(raw_sample, axis=1)
    print(f"\n3. Vector norms without explicit normalization (first 5 chunks): {np.round(norms, 4)}")
    print(f"Unit length within tolerance: {bool(np.allclose(norms, 1.0, atol=1e-3))}")

    query_vector = model.encode([QUESTION], normalize_embeddings=True)[0]
    print("\n4. Metric comparison for:", QUESTION)
    cosine_results, l2_results = compare_metrics(cosine, l2, query_vector)
    print("Collection metrics:", cosine.metadata, "and", l2.metadata or {"hnsw:space": "l2 (default)"})
    if np.allclose(norms, 1.0, atol=1e-3):
        print(
            "MiniLM returns unit-length vectors here even when normalization was not "
            "requested. Cosine and L2 can therefore rank the same chunks, while the "
            "numeric scores still differ because L2 reports squared distance."
        )

    print("\n5. Length-scaled inner-product simulation (not the L2 collection)")
    ip_results = query_collection(inner_product, query_vector, n_results=4)
    print(f"{'Chunk ID':<12} {'Inner-product distance':>23} {'Words':>8} {'Title'}")
    for result in ip_results:
        words = len(result["document"].split())
        print(
            f"{result['id']:<12} {result['distance']:>23.4f} {words:>8} "
            f"{result['metadata']['title']}"
        )
    print("The IP vectors were scaled by sqrt(chunk word count) to simulate varying vector lengths.")
    print("Top cosine IDs:", [item["id"] for item in cosine_results])
    print("Top simulated-IP IDs:", [item["id"] for item in ip_results])

    no_filter = search_with_filter(cosine, query_vector, k=4)
    network_filter = search_with_filter(cosine, query_vector, team="network", k=4)
    print_search_results("6. Search without filters", no_filter)
    print_search_results('7. Search with where={"team": "network"}', network_filter)

    reset_query = "How do I reset it?"
    reset_vector = model.encode([reset_query], normalize_embeddings=True)[0]
    reset_global = search_with_filter(cosine, reset_vector, k=4)
    reset_hardware = search_with_filter(cosine, reset_vector, team="hardware", k=4)
    print_search_results(f"7b. Another query without filter: {reset_query}", reset_global)
    print_search_results('7b. Same query filtered with where={"team": "hardware"}', reset_hardware)

    hardware_query = model.encode(["how do I reset it"], normalize_embeddings=True)[0]
    demonstrate_filter_order(cosine, hardware_query, team="hardware")

    print("\n9. Conclusion")
    print(
        "Collections are separate vector indexes. Cosine compares vector direction; "
        "L2 compares Euclidean distance. A where filter limits candidates before "
        "ranking, so top-k results come from the requested team."
    )


if __name__ == "__main__":
    main()