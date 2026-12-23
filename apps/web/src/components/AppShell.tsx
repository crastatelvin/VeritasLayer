import {
  Activity,
  AlertTriangle,
  Bot,
  Building2,
  CheckCircle2,
  ChevronDown,
  Database,
  Download,
  Fingerprint,
  Gauge,
  GitBranch,
  History,
  Landmark,
  LayoutDashboard,
  Menu,
  Palette,
  Plug,
  ScrollText,
  LogOut,
  Search,
  Settings,
  ShieldCheck,
  X,
  type LucideIcon,
} from "lucide-react";
import { useQuery } from "@tanstack/react-query";
import { Link, Outlet, useNavigate, useRouterState } from "@tanstack/react-router";
import { useEffect, useState } from "react";

import { cn } from "../lib/cn";
import { logout, sessionQueryOptions } from "../lib/session";
import { BrandMark } from "./BrandMark";
import { ThemeToggle } from "./ThemeToggle";

type AppPath =
  | "/"
  | "/decisions"
  | "/policies"
  | "/approvals"
  | "/incidents"
  | "/compliance"
  | "/data"
  | "/exports"
  | "/search"
  | "/audit"
  | "/live"
  | "/usage"
  | "/sso"
  | "/integrity"
  | "/design/tokens";

interface PrimaryNavItem {
  label: string;
  to: AppPath;
  icon: LucideIcon;
}

const PRIMARY_NAV: PrimaryNavItem[] = [
  { label: "Overview", to: "/", icon: LayoutDashboard },
  { label: "Decisions", to: "/decisions", icon: ScrollText },
  { label: "Policies", to: "/policies", icon: ShieldCheck },
  { label: "Approvals", to: "/approvals", icon: CheckCircle2 },
  { label: "Incidents", to: "/incidents", icon: AlertTriangle },
  { label: "Compliance", to: "/compliance", icon: Landmark },
  { label: "Data", to: "/data", icon: Database },
  { label: "Exports", to: "/exports", icon: Download },
  { label: "Search", to: "/search", icon: Search },
  { label: "Audit log", to: "/audit", icon: History },
  { label: "Live tail", to: "/live", icon: Activity },
  { label: "Usage", to: "/usage", icon: Gauge },
  { label: "SSO", to: "/sso", icon: Building2 },
  { label: "Integrity", to: "/integrity", icon: Fingerprint },
  { label: "Design tokens", to: "/design/tokens", icon: Palette },
];

interface PlannedNavItem {
  label: string;
  icon: LucideIcon;
  milestone: string;
}

const PLANNED_NAV: PlannedNavItem[] = [
  { label: "Traces", icon: GitBranch, milestone: "M2" },
  { label: "Agents", icon: Bot, milestone: "M2" },
  { label: "Integrations", icon: Plug, milestone: "M3" },
  { label: "Settings", icon: Settings, milestone: "M4" },
];

function routeTitle(pathname: string): string {
  if (pathname === "/") {
    return "Overview";
  }
  if (pathname === "/design/tokens") {
    return "Design tokens";
  }
  if (pathname === "/decisions") {
    return "Decisions";
  }
  if (pathname.startsWith("/decisions/")) {
    return "Decision detail";
  }
  if (pathname === "/compliance") {
    return "Compliance";
  }
  if (pathname === "/data") {
    return "Data lifecycle";
  }
  if (pathname === "/exports") {
    return "Exports";
  }
  if (pathname === "/search") {
    return "Search";
  }
  if (pathname === "/audit") {
    return "Audit log";
  }
  if (pathname === "/live") {
    return "Live tail";
  }
  if (pathname === "/usage") {
    return "Usage";
  }
  if (pathname === "/sso") {
    return "Single sign-on";
  }
  if (pathname === "/integrity") {
    return "Integrity";
  }
  if (pathname === "/policies") {
    return "Policies";
  }
  if (pathname.startsWith("/policies/")) {
    return "Policy Studio";
  }
  if (pathname === "/approvals") {
    return "Approvals";
  }
  if (pathname.startsWith("/approvals/")) {
    return "Approval detail";
  }
  if (pathname === "/incidents") {
    return "Incidents";
  }
  if (pathname.startsWith("/incidents/")) {
    return "Incident detail";
  }
  return "Console";
}

function initials(name: string): string {
  const parts = name.trim().split(/\s+/).filter(Boolean);
  const first = parts[0]?.[0] ?? "";
  const second = parts.length > 1 ? (parts[parts.length - 1]?.[0] ?? "") : "";
  return (first + second).toUpperCase() || "VL";
}

export function AppShell() {
  const [mobileOpen, setMobileOpen] = useState(false);
  const pathname = useRouterState({ select: (state) => state.location.pathname });
  const navigate = useNavigate();
  const session = useQuery(sessionQueryOptions());
  const org = session.data?.org;
  const user = session.data?.user;

  async function signOut() {
    await logout();
    await navigate({ to: "/login", search: {} });
  }

  useEffect(() => {
    setMobileOpen(false);
  }, [pathname]);

  useEffect(() => {
    if (!mobileOpen) {
      return;
    }
    function onKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") {
        setMobileOpen(false);
      }
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [mobileOpen]);

  return (
    <div className="min-h-screen bg-paper lg:grid lg:grid-cols-[264px_minmax(0,1fr)]">
      <a
        href="#main-content"
        className="sr-only focus:not-sr-only focus:fixed focus:top-3 focus:left-3 focus:z-50 focus:rounded-md focus:bg-surface focus:px-3 focus:py-2 focus:text-sm focus:text-ink focus:shadow-elev-2"
      >
        Skip to content
      </a>

      {mobileOpen ? (
        <div
          className="fixed inset-0 z-30 bg-overlay lg:hidden"
          aria-hidden="true"
          onClick={() => setMobileOpen(false)}
        />
      ) : null}

      <aside
        id="app-sidebar"
        aria-label="Sidebar"
        className={cn(
          "fixed inset-y-0 left-0 z-40 w-[264px] flex-col border-r border-hairline bg-surface lg:sticky lg:top-0 lg:z-auto lg:flex lg:h-screen lg:self-start",
          mobileOpen ? "flex" : "hidden lg:flex",
        )}
      >
        <div className="flex h-14 shrink-0 items-center justify-between gap-2 border-b border-hairline px-4">
          <Link
            to="/"
            className="flex items-center gap-2.5 rounded-md"
            aria-label="VeritasLayer home"
          >
            <BrandMark className="size-7" />
            <span className="text-[15px] font-semibold tracking-tight text-ink">VeritasLayer</span>
          </Link>
          <button
            type="button"
            onClick={() => setMobileOpen(false)}
            className="vl-transition inline-flex size-8 items-center justify-center rounded-md text-muted hover:bg-raised hover:text-ink lg:hidden"
            aria-label="Close navigation"
          >
            <X className="size-4" aria-hidden="true" />
          </button>
        </div>

        <div className="shrink-0 border-b border-hairline px-4 py-3">
          <div className="rounded-md border border-hairline bg-paper px-3 py-2">
            <div className="flex items-center justify-between gap-2">
              <span className="text-xs font-medium text-muted">Workspace</span>
              <ChevronDown className="size-3.5 text-muted" aria-hidden="true" />
            </div>
            <p className="mt-1 truncate text-[13px] font-medium text-ink">
              {org?.name ?? "Loading…"}
            </p>
            <p className="text-xs text-muted">
              {org?.role ? `${org.role} · ${org.slug}` : "No active session"}
            </p>
          </div>
        </div>

        <nav aria-label="Primary" className="vl-scrollbar flex-1 overflow-y-auto px-3 py-4">
          <ul className="flex flex-col gap-0.5">
            {PRIMARY_NAV.map((item) => (
              <li key={item.to}>
                <Link
                  to={item.to}
                  activeOptions={{ exact: true }}
                  className="vl-transition flex items-center gap-2.5 rounded-md px-2.5 py-2 text-sm text-muted hover:bg-raised hover:text-ink data-[status=active]:bg-verdict-bg data-[status=active]:font-medium data-[status=active]:text-verdict"
                >
                  <item.icon className="size-4 shrink-0" aria-hidden="true" />
                  {item.label}
                </Link>
              </li>
            ))}
          </ul>

          <div className="mt-6">
            <h2 className="px-2.5 text-xs font-medium tracking-wide text-muted uppercase">
              Planned modules
            </h2>
            <ul className="mt-2 flex flex-col gap-0.5">
              {PLANNED_NAV.map((item) => (
                <li
                  key={item.label}
                  aria-disabled="true"
                  title={`${item.label} arrives in ${item.milestone}`}
                  className="flex items-center justify-between gap-2 rounded-md px-2.5 py-2 text-sm text-muted opacity-70"
                >
                  <span className="inline-flex items-center gap-2.5">
                    <item.icon className="size-4 shrink-0" aria-hidden="true" />
                    {item.label}
                  </span>
                  <span className="font-mono text-xs">{item.milestone}</span>
                </li>
              ))}
            </ul>
          </div>
        </nav>

        <div className="flex shrink-0 items-center justify-between gap-2 border-t border-hairline px-4 py-3">
          <p className="text-xs text-muted">VeritasLayer v2 · Apache-2.0</p>
          <button
            type="button"
            onClick={() => void signOut()}
            className="vl-transition inline-flex items-center gap-1 rounded-sm px-1.5 py-1 text-xs text-muted hover:bg-raised hover:text-ink"
            title="Sign out"
          >
            <LogOut className="size-3.5" aria-hidden="true" />
            Sign out
          </button>
        </div>
      </aside>

      <div className="flex min-h-screen min-w-0 flex-col">
        <header className="sticky top-0 z-20 flex h-14 shrink-0 items-center gap-3 border-b border-hairline bg-paper px-4 sm:px-6">
          <button
            type="button"
            onClick={() => setMobileOpen(true)}
            className="vl-transition inline-flex size-8 items-center justify-center rounded-md text-muted hover:bg-raised hover:text-ink lg:hidden"
            aria-label="Open navigation"
            aria-controls="app-sidebar"
            aria-expanded={mobileOpen}
          >
            <Menu className="size-4" aria-hidden="true" />
          </button>

          <Link to="/" className="flex items-center gap-2 rounded-md lg:hidden">
            <BrandMark className="size-6" />
            <span className="text-sm font-semibold tracking-tight text-ink">VeritasLayer</span>
          </Link>

          <div className="hidden min-w-0 items-center gap-2 text-sm lg:flex">
            <span className="text-muted">Console</span>
            <span className="text-muted" aria-hidden="true">
              /
            </span>
            <span className="truncate font-medium text-ink">{routeTitle(pathname)}</span>
          </div>

          <div className="ml-auto flex items-center gap-1.5 sm:gap-2">
            <Link
              to="/search"
              className="vl-transition hidden h-8 items-center gap-2 rounded-md border border-hairline bg-surface px-2.5 text-[13px] text-muted hover:border-hairline-strong hover:text-ink sm:inline-flex"
            >
              <Search className="size-3.5" aria-hidden="true" />
              <span>Search</span>
            </Link>
            <span
              className="hidden items-center gap-1.5 rounded-md border border-hairline bg-surface px-2 py-1 text-xs text-muted md:inline-flex"
              title="Live tail is not connected yet (M1.7, M3.11)"
            >
              <span className="size-1.5 rounded-full bg-muted" aria-hidden="true" />
              Idle
            </span>
            <ThemeToggle />
            <span
              className="ml-1 inline-flex size-8 items-center justify-center rounded-full border border-hairline bg-surface font-mono text-xs font-medium text-ink"
              title={user ? `${user.name} <${user.email}>` : "Session"}
            >
              <span aria-hidden="true">{user ? initials(user.name) : "VL"}</span>
              <span className="sr-only">{user ? `Signed in as ${user.name}` : "Session"}</span>
            </span>
          </div>
        </header>

        <main id="main-content" tabIndex={-1} className="flex-1 px-4 py-6 sm:px-6 lg:px-8">
          <div className="mx-auto w-full max-w-6xl">
            <Outlet />
          </div>
        </main>

        <footer className="border-t border-hairline px-4 py-4 text-xs text-muted sm:px-6 lg:px-8">
          <div className="mx-auto max-w-6xl">
            VeritasLayer v2 console · Apache-2.0 · no telemetry
          </div>
        </footer>
      </div>
    </div>
  );
}
