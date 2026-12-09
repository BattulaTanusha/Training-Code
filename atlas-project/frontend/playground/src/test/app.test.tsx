import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import App from "../App";

describe("App", () => {
  it("mounts the application router and query client", async () => {
    render(<App />);

    expect(await screen.findByRole("heading", { name: "Atlas workspace" })).toBeInTheDocument();
  });
});
