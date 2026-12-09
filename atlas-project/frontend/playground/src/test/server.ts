import { setupServer } from "msw/node";
import { http, HttpResponse } from "msw";
export const server = setupServer(
  http.get("/api/documents", () => HttpResponse.json({ items: [{ id: "kb-42", title: "VPN guide", text: "Connect to VPN" }], total: 1, limit: 100, offset: 0 })),
  http.get("/api/documents/:docId", ({ params }) => HttpResponse.json({ id: String(params.docId), title: "VPN guide", text: "Connect to VPN" })),
);
