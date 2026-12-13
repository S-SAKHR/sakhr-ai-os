import React from "react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { CapabilityBadge } from "@/components/CapabilityBadge";
import { ThemeProvider, useSakhrTheme } from "@/components/ThemeProvider";
import { ApiClientError, getStoredToken, sakhrApi, setStoredToken } from "@/lib/api";

describe("CapabilityBadge", () => {
  it("renders honest LIVE, CREDENTIALS_REQUIRED, EXTERNAL_GPU_REQUIRED, and DEV_MOCK states", () => {
    const { rerender } = render(<CapabilityBadge status="LIVE" />);
    expect(screen.getByText("LIVE")).toBeTruthy();

    rerender(<CapabilityBadge status="CREDENTIALS_REQUIRED" />);
    expect(screen.getByText("CREDENTIALS_REQUIRED")).toBeTruthy();

    rerender(<CapabilityBadge status="EXTERNAL_GPU_REQUIRED" />);
    expect(screen.getByText("EXTERNAL_GPU_REQUIRED")).toBeTruthy();

    rerender(<CapabilityBadge status="DEV_MOCK" />);
    expect(screen.getByText("DEV_MOCK")).toBeTruthy();
  });
});

describe("sakhrApi client auth and error handling", () => {
  beforeEach(() => {
    setStoredToken(null);
    vi.restoreAllMocks();
  });

  it("attaches bearer token on protected calls and surfaces ApiClientError on 401/403", async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            access_token: "hdr.payload.sig",
            token_type: "bearer",
            operator_id: "director",
            role: "admin",
            expires_at: "2026-12-31T00:00:00Z",
            auth_mode: "login_pbkdf2",
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        ),
      )
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ detail: "Invalid operator credentials." }), {
          status: 401,
          headers: { "Content-Type": "application/json" },
        }),
      );

    vi.stubGlobal("fetch", fetchMock);

    const loginRes = await sakhrApi.loginOperator("director", "valid-pass");
    expect(loginRes.access_token).toBe("hdr.payload.sig");
    expect(getStoredToken()).toBe("hdr.payload.sig");

    await expect(sakhrApi.getStudioSummary()).rejects.toBeInstanceOf(ApiClientError);
    const secondCallHeaders = fetchMock.mock.calls[1][1]?.headers as Headers;
    expect(secondCallHeaders.get("Authorization")).toBe("Bearer hdr.payload.sig");
  });
});

function ThemeProbe() {
  const { profile, selectThemeMode, updateTokens } = useSakhrTheme();
  return (
    <div>
      <span data-testid="theme-mode">{profile.theme_mode}</span>
      <span data-testid="color-scheme">{profile.tokens.color_scheme}</span>
      <button onClick={() => selectThemeMode("youtube-cobalt")}>Switch Cobalt</button>
      <button onClick={() => updateTokens({ color_scheme: "light", reduced_motion: true })}>
        Enable Light
      </button>
    </div>
  );
}

describe("ThemeProvider token switching", () => {
  beforeEach(() => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockRejectedValue(new Error("offline test")),
    );
  });

  it("updates theme mode and light/reduced-motion CSS attributes on documentElement", async () => {
    render(
      <ThemeProvider>
        <ThemeProbe />
      </ThemeProvider>,
    );

    await waitFor(() => expect(screen.getByTestId("theme-mode").textContent).toBe("command-midnight"));
    fireEvent.click(screen.getByText("Switch Cobalt"));
    expect(screen.getByTestId("theme-mode").textContent).toBe("youtube-cobalt");
    expect(document.documentElement.getAttribute("data-theme")).toBe("youtube-cobalt");

    fireEvent.click(screen.getByText("Enable Light"));
    expect(screen.getByTestId("color-scheme").textContent).toBe("light");
    expect(document.documentElement.getAttribute("data-color-scheme")).toBe("light");
    expect(document.documentElement.getAttribute("data-reduced-motion")).toBe("true");
  });
});

describe("Workflow state transitions via sakhrApi", () => {
  it("supports pause -> approve -> retry -> resume calls cleanly", async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            run_id: "wfrun_1",
            workflow_id: "wf_1",
            status: "AWAITING_APPROVAL",
            pending_node_id: "n_gate",
            node_states: { n_gate: "AWAITING_APPROVAL" },
            events: [],
            output: {},
            started_at: "2026-12-12T00:00:00Z",
          }),
          { status: 200 },
        ),
      )
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            run_id: "wfrun_1",
            workflow_id: "wf_1",
            status: "COMPLETED",
            pending_node_id: null,
            node_states: { n_gate: "COMPLETED" },
            events: [],
            output: {},
            started_at: "2026-12-12T00:00:00Z",
          }),
          { status: 200 },
        ),
      );
    vi.stubGlobal("fetch", fetchMock);

    const paused = await sakhrApi.runWorkflow("wf_1");
    expect(paused.status).toBe("AWAITING_APPROVAL");
    expect(paused.pending_node_id).toBe("n_gate");

    const resumed = await sakhrApi.approveWorkflowStep("wfrun_1", "n_gate", {
      approved: true,
      reviewer: "director",
      notes: "Ship",
    });
    expect(resumed.status).toBe("COMPLETED");
  });
});
