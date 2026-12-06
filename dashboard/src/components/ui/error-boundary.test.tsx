import { act, type ReactNode } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ErrorBoundary } from "./error-boundary";

function Crash(): never {
  throw new Error("boom");
}

afterEach(() => vi.restoreAllMocks());

async function render(node: ReactNode): Promise<HTMLElement> {
  const host = document.createElement("div");
  await act(async () => createRoot(host).render(node));
  return host;
}

describe("ErrorBoundary", () => {
  it("renders its children when nothing throws", async () => {
    const host = await render(<ErrorBoundary><p>fine</p></ErrorBoundary>);
    expect(host.textContent).toBe("fine");
  });

  it("shows a reload screen instead of a blank page when a child crashes", async () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    const host = await render(<ErrorBoundary><Crash /></ErrorBoundary>);
    expect(host.querySelector("h1")?.textContent).toBe("Something broke on this page");
    expect(host.querySelector("button")?.textContent).toBe("Reload");
  });
});
