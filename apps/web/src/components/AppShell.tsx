"use client";

import React, { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import {
  Activity,
  Bot,
  ChevronLeft,
  ChevronRight,
  Command,
  Film,
  FolderKanban,
  KeyRound,
  LogOut,
  Microscope,
  Palette,
  Search,
  Settings,
  Youtube,
  Menu,
  X,
} from "lucide-react";
import { getStoredToken, sakhrApi, setStoredToken } from "@/lib/api";
import type { OperatorPrincipal, SystemCapabilitiesResponse } from "@/lib/types";
import { useSakhrTheme } from "@/components/ThemeProvider";

const NAV_ITEMS = [
  { href: "/command-center", label: "Command Center", short: "Command", icon: Activity, shortcut: "G C" },
  { href: "/studio", label: "Sci-Fi Studio", short: "Studio", icon: Film, shortcut: "G S" },
  { href: "/youtube", label: "YouTube Ops", short: "YouTube", icon: Youtube, shortcut: "G Y" },
  { href: "/agents", label: "Agents & Workflows", short: "Agents", icon: Bot, shortcut: "G A" },
  { href: "/research", label: "Research Radar", short: "Research", icon: Microscope, shortcut: "G R" },
  { href: "/library", label: "Media Library", short: "Library", icon: FolderKanban, shortcut: "G L" },
  { href: "/design-studio", label: "Design Studio", short: "Design", icon: Palette, shortcut: "G D" },
  { href: "/settings", label: "System & Secrets", short: "Settings", icon: Settings, shortcut: "G X" },
];

export function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const { pushToast } = useSakhrTheme();
  const [collapsed, setCollapsed] = useState(false);
  const [mobileDrawerOpen, setMobileDrawerOpen] = useState(false);
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [paletteQuery, setPaletteQuery] = useState("");
  const [studioCaps, setStudioCaps] = useState<SystemCapabilitiesResponse | null>(null);
  const [studioOnline, setStudioOnline] = useState<boolean | null>(null);
  const [operator, setOperator] = useState<OperatorPrincipal | null>(null);
  const [authModalOpen, setAuthModalOpen] = useState(false);
  const [authModeTab, setAuthModeTab] = useState<"login" | "bootstrap">("login");
  const [username, setUsername] = useState("operator");
  const [password, setPassword] = useState("");
  const [bootstrapSecret, setBootstrapSecret] = useState("");
  const [authBusy, setAuthBusy] = useState(false);

  const refreshStatus = () => {
    sakhrApi
      .getStudioCapabilities()
      .then((res) => {
        setStudioCaps(res);
        setStudioOnline(true);
      })
      .catch(() => {
        setStudioOnline(false);
      });
    sakhrApi
      .getAuthMe()
      .then((me) => setOperator(me))
      .catch(() => setOperator(null));
  };

  useEffect(() => {
    refreshStatus();
  }, []);

  const handleSignIn = async (e: React.FormEvent) => {
    e.preventDefault();
    setAuthBusy(true);
    try {
      if (authModeTab === "login") {
        const res = await sakhrApi.loginOperator(username, password);
        pushToast({ kind: "success", title: "Signed In", detail: `${res.operator_id} (${res.role})` });
      } else {
        const res = await sakhrApi.bootstrapOperatorToken(username, bootstrapSecret || undefined);
        pushToast({ kind: "success", title: "Session Bootstrapped", detail: `${res.operator_id} (${res.role})` });
      }
      setPassword("");
      setAuthModalOpen(false);
      refreshStatus();
    } catch (err) {
      pushToast({
        kind: "error",
        title: "Authentication Failed",
        detail: err instanceof Error ? err.message : "Invalid credentials",
      });
    } finally {
      setAuthBusy(false);
    }
  };

  const handleSignOut = () => {
    setStoredToken(null);
    pushToast({ kind: "info", title: "Signed Out", detail: "Cleared bearer JWT from browser." });
    refreshStatus();
  };

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setPaletteOpen((prev) => !prev);
      } else if (e.key === "Escape") {
        setPaletteOpen(false);
        setMobileDrawerOpen(false);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  const filteredNav = useMemo(() => {
    const q = paletteQuery.trim().toLowerCase();
    if (!q) return NAV_ITEMS;
    return NAV_ITEMS.filter(
      (item) => item.label.toLowerCase().includes(q) || item.href.toLowerCase().includes(q),
    );
  }, [paletteQuery]);

  return (
    <div className="sakhr-grid-bg flex min-h-screen w-full text-slate-100">
      {/* Desktop Collapsible Sidebar */}
      <aside
        className={`hidden md:flex flex-col border-r border-slate-800/80 bg-surface/85 backdrop-blur-xl transition-all duration-200 ${
          collapsed ? "w-20" : "w-64"
        }`}
      >
        <div className="flex items-center justify-between border-b border-slate-800/80 px-4 py-4">
          {!collapsed && (
            <Link href="/command-center" className="flex items-center gap-2.5">
              <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-gradient-to-br from-sky-400 to-violet-600 font-mono text-xs font-bold text-slate-950 shadow-lg">
                SK
              </div>
              <div>
                <div className="text-sm font-bold tracking-wide text-slate-100">SAKHR OS</div>
                <div className="text-[10px] font-mono uppercase tracking-widest text-sky-400">
                  Creative Cloud
                </div>
              </div>
            </Link>
          )}
          <button
            onClick={() => setCollapsed((c) => !c)}
            className="rounded-lg border border-slate-700/70 p-1.5 text-slate-400 hover:border-sky-500/50 hover:text-slate-100"
            title={collapsed ? "Expand sidebar" : "Collapse sidebar"}
          >
            {collapsed ? <ChevronRight className="h-4 w-4" /> : <ChevronLeft className="h-4 w-4" />}
          </button>
        </div>

        <nav className="flex-1 space-y-1 p-3">
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            const active = pathname === item.href || pathname?.startsWith(`${item.href}/`);
            return (
              <Link
                key={item.href}
                href={item.href}
                className={`flex items-center gap-3 rounded-xl px-3 py-2.5 text-sm font-medium transition-all ${
                  active
                    ? "border border-sky-400/40 bg-gradient-to-r from-sky-500/20 to-violet-500/20 text-white sakhr-glow-primary"
                    : "border border-transparent text-slate-400 hover:bg-slate-800/60 hover:text-slate-100"
                }`}
              >
                <Icon className={`h-4 w-4 shrink-0 ${active ? "text-sky-400" : ""}`} />
                {!collapsed && <span className="truncate">{item.label}</span>}
              </Link>
            );
          })}
        </nav>

        <div className="border-t border-slate-800/80 p-3 text-xs">
          {!collapsed ? (
            <div className="sakhr-elevated p-3">
              <div className="flex items-center justify-between">
                <span className="font-mono text-[10px] uppercase tracking-wider text-slate-400">
                  Studio Kernel
                </span>
                <span
                  className={`inline-flex items-center gap-1 font-mono text-[10px] ${
                    studioOnline === true
                      ? "text-emerald-400"
                      : studioOnline === false
                        ? "text-rose-400"
                        : "text-slate-400"
                  }`}
                >
                  <span
                    className={`h-1.5 w-1.5 rounded-full ${
                      studioOnline === true
                        ? "bg-emerald-400"
                        : studioOnline === false
                          ? "bg-rose-400"
                          : "bg-slate-400"
                    }`}
                  />
                  {studioOnline === true ? "ONLINE" : studioOnline === false ? "OFFLINE" : "PROBING"}
                </span>
              </div>
              {studioCaps && (
                <div className="mt-2 flex items-center justify-between font-mono text-[10px] text-slate-400">
                  <span className="text-emerald-300">{studioCaps.summary.live} LIVE</span>
                  <span className="text-amber-300">{studioCaps.summary.credentials_required} CREDS</span>
                  <span className="text-fuchsia-300">{studioCaps.summary.external_gpu_required} GPU</span>
                </div>
              )}
            </div>
          ) : (
            <div className="flex justify-center">
              <span
                className={`h-2.5 w-2.5 rounded-full ${
                  studioOnline ? "bg-emerald-400" : "bg-rose-400"
                }`}
                title={studioOnline ? "Studio Kernel Online" : "Studio Kernel Offline"}
              />
            </div>
          )}
        </div>
      </aside>

      {/* Main Column */}
      <div className="flex min-w-0 flex-1 flex-col pb-16 md:pb-0">
        {/* Top Command Bar */}
        <header className="sticky top-0 z-30 flex items-center justify-between border-b border-slate-800/80 bg-canvas/80 px-4 py-3 backdrop-blur-xl md:px-6">
          <div className="flex items-center gap-3">
            <button
              onClick={() => setMobileDrawerOpen(true)}
              className="rounded-lg border border-slate-700/70 p-2 text-slate-300 md:hidden"
              aria-label="Open navigation"
            >
              <Menu className="h-4 w-4" />
            </button>
            <div className="hidden sm:flex items-center gap-2 text-xs text-slate-400">
              <span className="font-mono uppercase tracking-wider text-sky-400">SAKHR AI OS</span>
              <span>/</span>
              <span className="font-medium text-slate-200">
                {NAV_ITEMS.find((i) => pathname?.startsWith(i.href))?.label || "Workspace"}
              </span>
            </div>
          </div>

          <div className="flex items-center gap-2.5">
            <button
              onClick={() => setPaletteOpen(true)}
              className="flex items-center gap-2 rounded-xl border border-slate-700/80 bg-surface/90 px-3 py-1.5 text-xs text-slate-300 transition hover:border-sky-400/50 hover:text-white"
            >
              <Search className="h-3.5 w-3.5 text-sky-400" />
              <span className="hidden sm:inline">Command Palette</span>
              <kbd className="rounded bg-slate-800 px-1.5 py-0.5 font-mono text-[10px] text-slate-400">
                ⌘K
              </kbd>
            </button>
            <button
              onClick={() => setAuthModalOpen(true)}
              className="inline-flex items-center gap-1.5 rounded-xl border border-slate-700/80 bg-surface/90 px-3 py-1.5 font-mono text-[11px] text-slate-200 hover:border-sky-400/60"
            >
              <KeyRound className="h-3.5 w-3.5 text-sky-400" />
              <span>
                {operator?.auth_mode === "jwt"
                  ? `${operator.operator_id}`
                  : getStoredToken()
                    ? "JWT Active"
                    : "Sign In"}
              </span>
            </button>
            <Link
              href="/settings"
              className="rounded-xl border border-slate-700/80 bg-surface/90 px-3 py-1.5 font-mono text-[11px] text-slate-300 hover:border-violet-400/60"
            >
              Readiness
            </Link>
          </div>
        </header>

        <main className="flex-1 p-4 md:p-6">{children}</main>
      </div>

      {/* Mobile Bottom Navigation */}
      <nav className="fixed bottom-0 left-0 right-0 z-30 flex items-center justify-around border-t border-slate-800 bg-surface/95 px-2 py-2 backdrop-blur-xl md:hidden">
        {NAV_ITEMS.slice(0, 5).map((item) => {
          const Icon = item.icon;
          const active = pathname?.startsWith(item.href);
          return (
            <Link
              key={item.href}
              href={item.href}
              className={`flex flex-col items-center gap-1 rounded-lg px-2 py-1 text-[10px] ${
                active ? "text-sky-400" : "text-slate-400"
              }`}
            >
              <Icon className="h-4 w-4" />
              <span>{item.short}</span>
            </Link>
          );
        })}
      </nav>

      {/* Mobile Drawer */}
      {mobileDrawerOpen && (
        <div className="fixed inset-0 z-50 flex md:hidden">
          <div className="w-72 border-r border-slate-800 bg-surface p-4 shadow-2xl">
            <div className="mb-4 flex items-center justify-between">
              <span className="font-mono text-sm font-bold text-sky-400">SAKHR OS</span>
              <button
                onClick={() => setMobileDrawerOpen(false)}
                className="rounded-lg p-1 text-slate-400 hover:text-white"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <div className="space-y-1">
              {NAV_ITEMS.map((item) => {
                const Icon = item.icon;
                const active = pathname?.startsWith(item.href);
                return (
                  <Link
                    key={item.href}
                    href={item.href}
                    onClick={() => setMobileDrawerOpen(false)}
                    className={`flex items-center gap-3 rounded-xl px-3 py-2.5 text-sm ${
                      active ? "bg-sky-500/20 text-white" : "text-slate-300"
                    }`}
                  >
                    <Icon className="h-4 w-4 text-sky-400" />
                    {item.label}
                  </Link>
                );
              })}
            </div>
          </div>
          <div className="flex-1 bg-black/60" onClick={() => setMobileDrawerOpen(false)} />
        </div>
      )}

      {/* Operator Sign-In Modal */}
      {authModalOpen && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 px-4 backdrop-blur-sm"
          onClick={() => setAuthModalOpen(false)}
        >
          <div
            className="sakhr-panel w-full max-w-md space-y-4 p-5 shadow-2xl"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2 text-sm font-semibold text-white">
                <KeyRound className="h-4 w-4 text-sky-400" /> Operator Authentication
              </div>
              <button
                onClick={() => setAuthModalOpen(false)}
                className="text-slate-400 hover:text-white"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <div className="flex gap-2 rounded-xl border border-slate-800 bg-canvas p-1 text-xs">
              <button
                type="button"
                onClick={() => setAuthModeTab("login")}
                className={`flex-1 rounded-lg py-1.5 font-medium ${
                  authModeTab === "login" ? "bg-sky-500/25 text-white" : "text-slate-400"
                }`}
              >
                Credential Login
              </button>
              <button
                type="button"
                onClick={() => setAuthModeTab("bootstrap")}
                className={`flex-1 rounded-lg py-1.5 font-medium ${
                  authModeTab === "bootstrap" ? "bg-violet-500/25 text-white" : "text-slate-400"
                }`}
              >
                Bootstrap Token
              </button>
            </div>

            <form onSubmit={handleSignIn} className="space-y-3">
              <input
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                placeholder="Operator Username"
                required
                className="w-full rounded-xl border border-slate-700 bg-canvas px-3 py-2 text-xs text-white"
              />
              {authModeTab === "login" ? (
                <input
                  type="password"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder="Operator Password"
                  required
                  className="w-full rounded-xl border border-slate-700 bg-canvas px-3 py-2 text-xs text-white"
                />
              ) : (
                <input
                  type="password"
                  value={bootstrapSecret}
                  onChange={(e) => setBootstrapSecret(e.target.value)}
                  placeholder="X-Bootstrap-Secret (required in production)"
                  className="w-full rounded-xl border border-slate-700 bg-canvas px-3 py-2 text-xs text-white"
                />
              )}
              <div className="flex items-center justify-between gap-2">
                {getStoredToken() && (
                  <button
                    type="button"
                    onClick={handleSignOut}
                    className="inline-flex items-center gap-1 rounded-xl border border-rose-500/40 px-3 py-2 text-xs text-rose-300"
                  >
                    <LogOut className="h-3.5 w-3.5" /> Sign Out
                  </button>
                )}
                <button
                  disabled={authBusy}
                  className="ml-auto rounded-xl bg-sky-500/25 px-4 py-2 text-xs font-semibold text-sky-100 hover:bg-sky-500/35 disabled:opacity-50"
                >
                  {authBusy ? "Authenticating..." : "Issue Session JWT"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Global Cmd/Ctrl+K Command Palette */}
      {paletteOpen && (
        <div
          className="fixed inset-0 z-50 flex items-start justify-center bg-black/70 px-4 pt-24 backdrop-blur-sm"
          onClick={() => setPaletteOpen(false)}
        >
          <div
            className="sakhr-panel w-full max-w-lg overflow-hidden shadow-2xl"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-center gap-3 border-b border-slate-800 px-4 py-3">
              <Command className="h-4 w-4 text-sky-400" />
              <input
                autoFocus
                value={paletteQuery}
                onChange={(e) => setPaletteQuery(e.target.value)}
                placeholder="Jump to workspace (Command Center, Studio, YouTube, Agents...)"
                className="w-full bg-transparent text-sm text-slate-100 placeholder-slate-500 focus:outline-none"
              />
              <kbd className="rounded bg-slate-800 px-1.5 py-0.5 font-mono text-[10px] text-slate-400">
                ESC
              </kbd>
            </div>
            <div className="max-h-72 overflow-y-auto p-2">
              {filteredNav.map((item) => {
                const Icon = item.icon;
                return (
                  <button
                    key={item.href}
                    onClick={() => {
                      setPaletteOpen(false);
                      setPaletteQuery("");
                      router.push(item.href);
                    }}
                    className="flex w-full items-center justify-between rounded-xl px-3 py-2.5 text-left text-sm text-slate-200 hover:bg-sky-500/15"
                  >
                    <span className="flex items-center gap-3">
                      <Icon className="h-4 w-4 text-sky-400" />
                      {item.label}
                    </span>
                    <span className="font-mono text-[10px] text-slate-500">{item.shortcut}</span>
                  </button>
                );
              })}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
