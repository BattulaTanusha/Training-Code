import { afterEach, describe, it, expect } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { RouterProvider, createMemoryRouter } from "react-router-dom";
import { http, HttpResponse } from "msw";
import { routeObjects } from "../router";
import { clearTokens } from "../auth/token";
import { server } from "./server";

afterEach(() => clearTokens());

function renderAt(path: string) {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const memoryRouter = createMemoryRouter(routeObjects, { initialEntries: [path] });
  return render(<QueryClientProvider client={queryClient}><RouterProvider router={memoryRouter} /></QueryClientProvider>);
}
describe("Atlas routes", () => {
  it("redirects a visitor from chat to sign in", async () => {
    renderAt("/chat");
    expect(await screen.findByRole("heading", { name: "Sign in" })).toBeInTheDocument();
  });
  it("loads the documents route from the mocked API", async () => {
    renderAt("/documents");
    expect(await screen.findByText("VPN guide")).toBeInTheDocument();
  });

  it("loads a document detail and retries a failed request", async () => {
    let attempts = 0;
    server.use(http.get("/api/documents/:docId", ({ params }) => {
      attempts += 1;
      if (attempts === 1) return HttpResponse.json({ detail: "Temporarily unavailable." }, { status: 503 });
      return HttpResponse.json({ id: String(params.docId), title: "VPN guide", text: "Connect securely." });
    }));
    const user = userEvent.setup();
    renderAt("/documents/kb-42");

    expect(await screen.findByRole("alert")).toHaveTextContent("Document request failed (503).");
    await user.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByRole("heading", { name: "VPN guide" })).toBeInTheDocument();
    expect(screen.getByText("Connect securely.")).toBeInTheDocument();
  });

  it("renders the home page and the not-found route", async () => {
    const home = renderAt("/");
    expect(await screen.findByRole("heading", { name: "Welcome to Atlas" })).toBeInTheDocument();
    home.unmount();

    renderAt("/missing");
    expect(await screen.findByRole("heading", { name: "Page not found" })).toBeInTheDocument();
  });

  it("signs in and returns a protected-route visitor to chat", async () => {
    server.use(http.post("/api/auth/login", () => HttpResponse.json({
      access_token: "access-1",
      refresh_token: "refresh-1",
      token_type: "bearer",
      expires_in: 300,
      refresh_expires_in: 600,
      username: "atlas",
    })));
    const user = userEvent.setup();
    renderAt("/chat");

    expect(await screen.findByRole("heading", { name: "Sign in" })).toBeInTheDocument();
    await user.type(screen.getByLabelText("Username"), "atlas");
    await user.type(screen.getByLabelText("Password"), "secret");
    await user.click(screen.getByRole("button", { name: "Sign in" }));

    expect(await screen.findByRole("heading", { name: "Atlas chat" })).toBeInTheDocument();
  });

  it("shows a sign-in error without navigating away", async () => {
    server.use(http.post("/api/auth/login", () => HttpResponse.json({ detail: "Invalid credentials." }, { status: 401 })));
    const user = userEvent.setup();
    renderAt("/login");

    await user.type(screen.getByLabelText("Username"), "atlas");
    await user.type(screen.getByLabelText("Password"), "wrong");
    await user.click(screen.getByRole("button", { name: "Sign in" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Invalid credentials.");
    expect(screen.getByRole("heading", { name: "Sign in" })).toBeInTheDocument();
  });
});
