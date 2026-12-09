import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { useRef } from "react";
import { useVirtualizer } from "@tanstack/react-virtual";
import { authorizedFetch } from "../auth/token";
type Doc = { id: string; title: string; text: string };
async function fetchDocs(signal: AbortSignal): Promise<Doc[]> {
  const response = await authorizedFetch("/api/documents?limit=100", { signal });
  if (!response.ok) throw new Error(`Could not load documents (${response.status}).`);
  const payload = await response.json() as { items?: Doc[] };
  return payload.items ?? [];
}
export default function DocumentsPage() {
  const query = useQuery({ queryKey: ["documents", "route"], queryFn: ({ signal }) => fetchDocs(signal), staleTime: 30_000 });
  const parentRef = useRef<HTMLDivElement>(null);
  const sampleRows = Array.from({ length: 10_000 }, (_, index) => ({ id: index + 1, title: `Virtual row ${index + 1}` }));
  const virtualizer = useVirtualizer({ count: sampleRows.length, getScrollElement: () => parentRef.current, estimateSize: () => 42, overscan: 8 });
  return <div className="route-grid">
    <section className="route-card"><h2>Documents from Atlas API</h2>{query.isPending && <p role="status">Loading documents…</p>}{query.isError && <p role="alert">{query.error.message}</p>}
      {query.data?.length === 0 && <p>No documents found.</p>}
      <ul className="document-links">{query.data?.map((doc) => <li key={doc.id}><Link to={`/documents/${encodeURIComponent(doc.id)}`}><strong>{doc.title}</strong><span>{doc.id}</span></Link></li>)}</ul>
    </section>
    <section className="route-card"><h2>10,000-row virtualization exercise</h2><p>Only visible rows are mounted in the DOM.</p><div ref={parentRef} className="virtual-list" aria-label="Virtualized sample rows"><div style={{ height: virtualizer.getTotalSize(), position: "relative" }}>{virtualizer.getVirtualItems().map((row) => <div className="virtual-row" key={row.key} style={{ position: "absolute", top: 0, transform: `translateY(${row.start}px)`, height: row.size }}>{sampleRows[row.index].title}</div>)}</div></div></section>
  </div>;
}
