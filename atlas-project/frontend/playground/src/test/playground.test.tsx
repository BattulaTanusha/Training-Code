import { describe, it, expect } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { http, HttpResponse } from "msw";
import AskPanePlayground from "../../ask_pane";
import { server } from "./server";

describe("Ask Pane streaming", () => {
  it("renders streamed tokens as they arrive", async () => {
    const encoder = new TextEncoder();
    server.use(http.post("/api/chat/stream", () => new HttpResponse(new ReadableStream({ start(controller) { controller.enqueue(encoder.encode('event: token\ndata: {"text":"The VPN"}\n\n')); controller.enqueue(encoder.encode('event: token\ndata: {"text":" drops"}\n\n')); controller.enqueue(encoder.encode('event: done\ndata: {}\n\n')); controller.close(); } }), { headers: { "Content-Type": "text/event-stream" } })));
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const user = userEvent.setup();
    render(<QueryClientProvider client={client}><AskPanePlayground /></QueryClientProvider>);
    await user.click(await screen.findByRole("button", { name: "Stream answer" }));
    expect(await screen.findByText("The VPN drops")).toBeInTheDocument();
  });
});
