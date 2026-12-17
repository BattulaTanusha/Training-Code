
"""
TRY IT 2: CHUNK AND INSPECT
--------------------------
Three strategies:
1. Fixed 60 words, no overlap
2. Fixed 180 words, 30-word overlap
3. Split by Markdown heading + heading prefix

Search: 1400
Target document: kb-42
"""

from dataclasses import dataclass, field
import re


# --------------------------------------------------
# 1. DATA MODELS
# --------------------------------------------------

@dataclass
class Doc:
    id: str
    text: str


@dataclass
class Chunk:
    id: str
    text: str
    meta: dict = field(default_factory=dict)


# --------------------------------------------------
# 2. TEST KNOWLEDGE BASE
# --------------------------------------------------

def build_kb42():
    # We intentionally position "Set it to 1400"
    # across the 60-word boundary.
    prefix = (
        "# VPN troubleshooting guide\n\n"
        "## Lower the MTU\n\n"
    )

    filler = (
        "VPN connections require careful network "
        "troubleshooting and regular configuration "
        "checks to maintain stable connectivity "
        "across corporate networks and remote systems. "
    )

    words = prefix.split()

    while len(words) < 57:
        words.extend(filler.split())

    prefix = " ".join(words[:57])

    answer = """
    Set it to 1400. This value helps reduce packet
    fragmentation and can improve VPN connectivity.
    Restart the VPN client after changing the setting.
    Verify the connection and check whether packets
    are being transmitted successfully.

    ## Additional VPN checks

    Check the network adapter configuration.
    Update the VPN client to the latest version.
    Review firewall settings and network policies.
    Verify that the router supports the required MTU.
    Check packet loss using network diagnostic tools.
    Restart the router if connectivity remains unstable.
    Contact the network administrator if the problem
    continues after applying these troubleshooting steps.
    """ + (
        " Check network connectivity and VPN configuration."
        * 25
    )

    return prefix + " " + answer


DOCS = [
    Doc(
        "kb-42",
        build_kb42()
    ),

    Doc(
        "kb-08",
        """
        # VPN frequent disconnections

        ## Symptoms

        VPN disconnects every hour or loses connection
        during large file transfers.

        ## Troubleshooting

        Check internet stability and packet loss.
        Review VPN client logs and network firewall rules.
        Update the VPN client and restart the connection.
        Contact the network administrator if the problem
        continues after these checks.
        """
    ),

    Doc(
        "kb-05",
        """
        # VPN connection problems

        ## Connection troubleshooting

        If VPN is not connecting, verify your username
        and password. Check whether MFA authentication
        is successful. Verify network availability.

        ## Additional checks

        Restart the VPN application.
        Check firewall and proxy configuration.
        Verify that the VPN server is reachable.
        """
    )
]


# --------------------------------------------------
# 3. STRATEGY 1 AND 2: FIXED WORD CHUNKING
# --------------------------------------------------

def fixed(doc: Doc, size: int, overlap: int = 0):

    words = doc.text.split()

    step = size - overlap

    chunks = []

    for n, start in enumerate(
        range(0, len(words), step)
    ):

        chunk_words = words[start:start + size]

        if not chunk_words:
            continue

        chunks.append(
            Chunk(
                id=f"{doc.id}:{n}",
                text=" ".join(chunk_words),
                meta={"doc_id": doc.id}
            )
        )

    return chunks


# --------------------------------------------------
# 4. STRATEGY 3: HEADING-BASED CHUNKING
# --------------------------------------------------

def chunk_by_heading(doc: Doc):

    chunks = []

    current_heading = "Introduction"
    current_content = []

    def save_chunk():

        if not current_content:
            return

        prefix = f"Section: {current_heading}"

        chunks.append(
            Chunk(
                id=f"{doc.id}:{len(chunks)}",
                text=prefix + "\n" + "\n".join(current_content),
                meta={
                    "doc_id": doc.id,
                    "heading": current_heading
                }
            )
        )

    for line in doc.text.splitlines():

        heading_match = re.match(
            r"^(#{1,6})\s+(.+)$",
            line.strip()
        )

        if heading_match:

            save_chunk()

            current_heading = heading_match.group(2)
            current_content = []

        else:
            if line.strip():
                current_content.append(line.strip())

    save_chunk()

    return chunks


# --------------------------------------------------
# 5. DEFINE STRATEGIES
# --------------------------------------------------

STRATEGIES = {
    "Fixed 60 - No overlap":
        lambda d: fixed(d, 60, 0),

    "Fixed 180 - Overlap 30":
        lambda d: fixed(d, 180, 30),

    "Heading-based + Prefix":
        chunk_by_heading
}


# --------------------------------------------------
# 6. SEARCH AND INSPECT
# --------------------------------------------------

def inspect_chunks(name, chunks):

    print("\n" + "=" * 75)
    print(f"STRATEGY: {name}")
    print("=" * 75)

    doc_chunks = [
        c for c in chunks
        if c.meta["doc_id"] == "kb-42"
    ]

    matches = [
        i for i, c in enumerate(doc_chunks)
        if "1400" in c.text
    ]

    print("Total chunks:", len(chunks))
    print("Chunks in kb-42:", len(doc_chunks))

    if not matches:
        print("\nNo chunk contains 1400.")
        return

    for i in matches:

        current = doc_chunks[i]

        has_mtu = "MTU" in current.text.upper()
        has_instruction = "Set it to" in current.text

        print("\nMATCHING CHUNK:", current.id)
        print("Contains MTU:", has_mtu)
        print("Contains instruction:", has_instruction)

        print("\nMATCH CONTENT:")
        print(current.text)

        if i > 0:
            print("\nPREVIOUS CHUNK:")
            print(doc_chunks[i - 1].text[-200:])

        if i < len(doc_chunks) - 1:
            print("\nNEXT CHUNK:")
            print(doc_chunks[i + 1].text[:200])

        print("\nANSWER + CONTEXT TOGETHER:",
              has_mtu and has_instruction)


# --------------------------------------------------
# 7. RUN ALL EXPERIMENTS
# --------------------------------------------------

def main():

    print("DOCUMENTS LOADED:", len(DOCS))

    for doc in DOCS:
        print(doc.id, "Words:", len(doc.text.split()))

    print("\nSEARCH QUERY: 1400")

    results = {}

    for name, strategy in STRATEGIES.items():

        chunks = [
            c
            for doc in DOCS
            for c in strategy(doc)
        ]

        results[name] = chunks

        inspect_chunks(name, chunks)

    # --------------------------------------------------
    # 8. FINAL COMPARISON
    # --------------------------------------------------

    print("\n" + "=" * 75)
    print("FINAL COMPARISON")
    print("=" * 75)

    for name, chunks in results.items():

        matches = [
            c for c in chunks
            if c.meta["doc_id"] == "kb-42"
            and "1400" in c.text
        ]

        if matches:
            c = matches[0]

            context_ok = (
                "MTU" in c.text.upper()
                and "Set it to" in c.text
            )

            print(
                f"{name:30} | "
                f"Found: Yes | "
                f"Context preserved: {context_ok}"
            )

        else:
            print(
                f"{name:30} | "
                "Found: No"
            )


if __name__ == "__main__":
    main()
