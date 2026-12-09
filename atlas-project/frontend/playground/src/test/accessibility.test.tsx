import { describe, it, expect } from "vitest";
import { render, screen } from "@testing-library/react";
import { axe } from "vitest-axe";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createMemoryRouter, RouterProvider } from "react-router-dom";
import { routeObjects } from "../router";

describe("basic accessibility", () => {
  it("provides a skip link and page heading on home", async () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const memory = createMemoryRouter(routeObjects, { initialEntries: ["/"] });
    const { container } = render(<QueryClientProvider client={client}><RouterProvider router={memory} /></QueryClientProvider>);
    expect(screen.getByRole("link", { name: "Skip to content" })).toBeInTheDocument();
    expect(await screen.findByRole("heading", { name: "Atlas workspace" })).toBeInTheDocument();
    expect(await axe(container)).toHaveNoViolations();
  });
});

it("checks the documents page with axe", async () => {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const memory = createMemoryRouter(routeObjects, { initialEntries: ["/documents"] });
  const { container } = render(<QueryClientProvider client={client}><RouterProvider router={memory} /></QueryClientProvider>);
  expect(await screen.findByRole("heading", { name: "Documents" })).toBeInTheDocument();
  expect(await axe(container)).toHaveNoViolations();
});
