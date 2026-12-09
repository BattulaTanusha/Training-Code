import { useState } from "react";
import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { AuthProvider, useAuth } from "../auth/AuthProvider";
import { clearTokens, setTokens } from "../auth/token";
import { http, HttpResponse } from "msw";
import { server } from "./server";

function AuthHarness() {
  const { token, signIn, signOut } = useAuth();
  const [error, setError] = useState("");
  return <div>
    <output>{token ?? "signed out"}</output>
    <button onClick={() => void signIn("atlas", "secret").catch((cause: Error) => setError(cause.message))}>Sign in</button>
    <button onClick={() => void signOut()}>Sign out</button>
    {error && <p role="alert">{error}</p>}
  </div>;
}

function renderAuth() {
  return render(<AuthProvider><AuthHarness /></AuthProvider>);
}

describe("AuthProvider", () => {
  it("signs in and stores the access token", async () => {
    clearTokens();
    server.use(http.post("/api/auth/login", () => HttpResponse.json({
      access_token: "access-1",
      refresh_token: "refresh-1",
      token_type: "bearer",
      expires_in: 300,
      refresh_expires_in: 600,
      username: "atlas",
    })));
    const user = userEvent.setup();
    renderAuth();

    await user.click(screen.getByRole("button", { name: "Sign in" }));

    expect(await screen.findByText("access-1")).toBeInTheDocument();
  });

  it("shows the API detail when sign-in is rejected", async () => {
    clearTokens();
    server.use(http.post("/api/auth/login", () => HttpResponse.json({ detail: "Account is disabled." }, { status: 401 })));
    const user = userEvent.setup();
    renderAuth();

    await user.click(screen.getByRole("button", { name: "Sign in" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Account is disabled.");
  });

  it("uses the generic message when the API error has no detail", async () => {
    clearTokens();
    server.use(http.post("/api/auth/login", () => HttpResponse.json({}, { status: 401 })));
    const user = userEvent.setup();
    renderAuth();

    await user.click(screen.getByRole("button", { name: "Sign in" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Sign-in failed. Check your username and password.");
  });

  it("uses the generic sign-in message for a non-JSON error", async () => {
    clearTokens();
    server.use(http.post("/api/auth/login", () => new HttpResponse("unavailable", { status: 503 })));
    const user = userEvent.setup();
    renderAuth();

    await user.click(screen.getByRole("button", { name: "Sign in" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Sign-in failed. Check your username and password.");
  });

  it("clears tokens after sign-out even if the request fails", async () => {
    setTokens({ access_token: "access-1", refresh_token: "refresh-1" });
    server.use(http.post("/api/auth/logout", () => new HttpResponse(null, { status: 500 })));
    const user = userEvent.setup();
    renderAuth();

    await user.click(screen.getByRole("button", { name: "Sign out" }));

    expect(await screen.findByText("signed out")).toBeInTheDocument();
  });

  it("synchronizes token updates and expiry events", async () => {
    clearTokens();
    renderAuth();

    setTokens({ access_token: "updated-token", refresh_token: "refresh-1" });
    window.dispatchEvent(new Event("auth:tokens-updated"));
    expect(await screen.findByText("updated-token")).toBeInTheDocument();

    clearTokens();
    window.dispatchEvent(new Event("auth:expired"));
    expect(await screen.findByText("signed out")).toBeInTheDocument();
  });
});
