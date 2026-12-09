import { useParams, Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { authorizedFetch } from "../auth/token";
type Doc = { id: string; title: string; text: string };
export default function DocumentPage() {
  const { docId = "" } = useParams();
  const query = useQuery({ queryKey: ["document", docId], queryFn: async ({ signal }) => { const timeout = AbortSignal.timeout(3000); const combined = AbortSignal.any([signal, timeout]); const response = await authorizedFetch(`/api/documents/${encodeURIComponent(docId)}`, { signal: combined }); if (!response.ok) throw new Error(`Document request failed (${response.status}).`); return await response.json() as Doc; }, retry: false });
  return <section className="route-card"><p><Link to="/documents">← All documents</Link></p>{query.isPending && <p role="status">Loading document…</p>}{query.isError && <div role="alert"><p>{query.error.message}</p><button onClick={() => void query.refetch()}>Retry</button></div>}{query.data && <article><p>{query.data.id}</p><h2>{query.data.title}</h2><p>{query.data.text}</p></article>}</section>;
}
