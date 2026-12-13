"use client";

import React, { useCallback, useEffect, useState } from "react";
import { Activity, KeyRound, RefreshCw, Server, Shield } from "lucide-react";
import {
  STUDIO_API_BASE,
  YOUTUBE_API_BASE,
  getStoredToken,
  sakhrApi,
  setStoredToken,
} from "@/lib/api";
import type { ProviderHealthResult, SystemCapabilitiesResponse } from "@/lib/types";
import { CapabilityBadge } from "@/components/CapabilityBadge";
import { useSakhrTheme } from "@/components/ThemeProvider";

export default function SettingsCapabilitiesPage() {
  const { pushToast } = useSakhrTheme();
  const [studioCaps, setStudioCaps] = useState<SystemCapabilitiesResponse | null>(null);
  const [ytCaps, setYtCaps] = useState<SystemCapabilitiesResponse | null>(null);
  const [providers, setProviders] = useState<ProviderHealthResult[]>([]);
  const [testingProviderId, setTestingProviderId] = useState<string | null>(null);
  const [username, setUsername] = useState("operator");
  const [password, setPassword] = useState("");
  const [bootstrapSecret, setBootstrapSecret] = useState("");
  const [hasToken, setHasToken] = useState(false);
  const [loading, setLoading] = useState(true);

  const loadCaps = useCallback(async () => {
    setLoading(true);
    setHasToken(Boolean(getStoredToken()));
    const [sRes, yRes] = await Promise.allSettled([
      sakhrApi.getStudioCapabilities(),
      sakhrApi.getYoutubeCapabilities(),
    ]);
    if (sRes.status === "fulfilled") {
      setStudioCaps(sRes.value);
      setProviders(sRes.value.providers ?? []);
    }
    if (yRes.status === "fulfilled") setYtCaps(yRes.value);
    setLoading(false);
  }, []);

  useEffect(() => {
    loadCaps();
  }, [loadCaps]);

  const handleTestProvider = async (providerId: string) => {
    setTestingProviderId(providerId);
    try {
      const result = await sakhrApi.testProviderHealth(providerId, true);
      setProviders((prev) =>
        prev.map((p) => (p.provider_id === providerId ? result : p)),
      );
      pushToast({
        kind:
          result.status === "LIVE" && result.reachable !== false
            ? "success"
            : result.status === "DEV_MOCK"
              ? "info"
              : "warning",
        title: `${result.display_name}: ${result.status}`,
        detail: result.detail,
      });
    } catch (err) {
      pushToast({
        kind: "error",
        title: "Provider Health Check Failed",
        detail: err instanceof Error ? err.message : "Error",
      });
    } finally {
      setTestingProviderId(null);
    }
  };

  const handleLogin = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      const res = await sakhrApi.loginOperator(username, password);
      setHasToken(true);
      setPassword("");
      pushToast({
        kind: "success",
        title: "Operator Authenticated",
        detail: `${res.operator_id} (${res.auth_mode})`,
      });
    } catch (err) {
      pushToast({
        kind: "error",
        title: "Login Failed",
        detail: err instanceof Error ? err.message : "Invalid credentials",
      });
    }
  };

  const handleBootstrap = async () => {
    try {
      const res = await sakhrApi.bootstrapOperatorToken(username, bootstrapSecret || undefined);
      setHasToken(true);
      pushToast({
        kind: "success",
        title: "Operator JWT Issued",
        detail: `Signed for ${res.operator_id} (${res.role})`,
      });
    } catch (err) {
      pushToast({
        kind: "error",
        title: "Bootstrap Failed",
        detail: err instanceof Error ? err.message : "Error",
      });
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="flex items-center gap-2 text-2xl font-bold text-white">
            <Shield className="h-6 w-6 text-emerald-400" /> Provider Readiness & Operator Security
          </h1>
          <p className="text-sm text-slate-400">
            Honest runtime diagnostics across AI adapters, databases, object storage, and GPU workers.
          </p>
        </div>
        <button
          onClick={loadCaps}
          className="inline-flex items-center gap-1.5 rounded-xl border border-sky-500/40 bg-sky-500/15 px-3.5 py-2 text-xs font-medium text-sky-200"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} /> Re-probe
        </button>
      </div>

      {/* Operator Auth Login & Bootstrap */}
      <section className="sakhr-panel space-y-4 p-5">
        <div className="flex items-center justify-between">
          <h2 className="flex items-center gap-2 text-sm font-semibold text-white">
            <KeyRound className="h-4 w-4 text-sky-400" /> Operator Bearer JWT Session
          </h2>
          <span
            className={`font-mono text-xs ${hasToken ? "text-emerald-300" : "text-slate-400"}`}
          >
            {hasToken ? "TOKEN ACTIVE IN BROWSER" : "NO TOKEN STORED"}
          </span>
        </div>

        <form onSubmit={handleLogin} className="flex flex-wrap items-center gap-2.5">
          <input
            value={username}
            onChange={(e) => setUsername(e.target.value)}
            placeholder="Username"
            required
            className="rounded-xl border border-slate-700 bg-canvas px-3 py-2 text-xs text-white"
          />
          <input
            type="password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            placeholder="Password (PBKDF2 login)"
            required
            className="rounded-xl border border-slate-700 bg-canvas px-3 py-2 text-xs text-white"
          />
          <button className="rounded-xl bg-sky-500/25 px-4 py-2 text-xs font-semibold text-sky-100 hover:bg-sky-500/35">
            Sign In (/auth/login)
          </button>
          <input
            type="password"
            value={bootstrapSecret}
            onChange={(e) => setBootstrapSecret(e.target.value)}
            placeholder="X-Bootstrap-Secret (dev/admin)"
            className="rounded-xl border border-slate-700 bg-canvas px-3 py-2 text-xs text-white"
          />
          <button
            type="button"
            onClick={handleBootstrap}
            className="rounded-xl border border-violet-500/40 bg-violet-500/15 px-3 py-2 text-xs font-medium text-violet-200"
          >
            Dev Bootstrap
          </button>
          {hasToken && (
            <button
              type="button"
              onClick={() => {
                setStoredToken(null);
                setHasToken(false);
                pushToast({ kind: "info", title: "Session Token Cleared" });
              }}
              className="rounded-xl border border-rose-500/40 px-3 py-2 text-xs text-rose-300"
            >
              Clear Token
            </button>
          )}
        </form>
      </section>

      {/* AI Provider Adapter Health Matrix */}
      <section className="sakhr-panel space-y-3 p-5">
        <div className="flex items-center justify-between">
          <h2 className="flex items-center gap-2 text-base font-semibold text-white">
            <Activity className="h-4 w-4 text-cyan-400" /> AI Provider Adapters (`AIProviderRegistry`)
          </h2>
          <span className="font-mono text-xs text-slate-400">{providers.length} adapters</span>
        </div>

        <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
          {providers.map((p) => (
            <div key={p.provider_id} className="sakhr-elevated flex flex-col justify-between gap-2 p-3.5">
              <div>
                <div className="flex items-center justify-between gap-2">
                  <span className="text-xs font-semibold text-white">{p.display_name}</span>
                  <CapabilityBadge status={p.status} compact />
                </div>
                <div className="mt-1 font-mono text-[10px] text-slate-400">
                  {p.provider_id} · {p.modality} {p.model ? `· ${p.model}` : ""}
                </div>
                <p className="mt-1.5 text-xs text-slate-300">{p.detail}</p>
              </div>
              <div className="flex items-center justify-between border-t border-slate-800 pt-2">
                <div className="flex flex-wrap gap-1">
                  {p.env_vars_required.map((env) => (
                    <code
                      key={env}
                      className="rounded bg-canvas px-1.5 py-0.5 font-mono text-[10px] text-amber-300"
                    >
                      {env}
                    </code>
                  ))}
                </div>
                <button
                  disabled={testingProviderId === p.provider_id}
                  onClick={() => handleTestProvider(p.provider_id)}
                  className="shrink-0 rounded-lg border border-sky-500/40 bg-sky-500/15 px-2.5 py-1 text-[11px] font-medium text-sky-200 hover:bg-sky-500/25 disabled:opacity-50"
                >
                  {testingProviderId === p.provider_id ? "Probing..." : "Test Connection"}
                </button>
              </div>
            </div>
          ))}
        </div>
      </section>

      {/* Service Infrastructure Capabilities */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        {[
          { title: "SAKHR Sci-Fi Studio", base: STUDIO_API_BASE, data: studioCaps },
          { title: "SAKHR YouTube Manager", base: YOUTUBE_API_BASE, data: ytCaps },
        ].map((svc) => (
          <section key={svc.title} className="sakhr-panel space-y-3 p-5">
            <div className="flex items-center justify-between">
              <div>
                <h2 className="flex items-center gap-2 text-base font-semibold text-white">
                  <Server className="h-4 w-4 text-violet-400" /> {svc.title}
                </h2>
                <div className="font-mono text-[11px] text-slate-400">{svc.base}</div>
              </div>
              {svc.data && (
                <span className="rounded-lg bg-slate-800 px-2.5 py-1 font-mono text-[10px] text-slate-300">
                  {svc.data.environment} · {svc.data.storage_backend}
                </span>
              )}
            </div>

            {!svc.data ? (
              <div className="sakhr-elevated p-4 text-xs text-rose-300">
                Service offline or unreachable at {svc.base}.
              </div>
            ) : (
              <div className="space-y-2.5">
                {svc.data.capabilities.map((cap) => (
                  <div key={cap.id} className="sakhr-elevated p-3">
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-xs font-semibold text-white">{cap.name}</span>
                      <CapabilityBadge status={cap.status} compact />
                    </div>
                    <p className="mt-1 text-xs text-slate-400">{cap.detail}</p>
                  </div>
                ))}
              </div>
            )}
          </section>
        ))}
      </div>
    </div>
  );
}
