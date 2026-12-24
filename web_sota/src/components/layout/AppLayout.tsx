import { AnimatePresence, motion } from "framer-motion";
import {
  BookMarked,
  BookOpen,
  Bot,
  ChevronLeft,
  FileCode,
  FileSearch,
  Heart,
  HelpCircle,
  Home,
  Inbox,
  LayoutGrid,
  Library,
  Menu,
  MessageSquare,
  Moon,
  Newspaper,
  ScrollText,
  Search,
  Settings,
  Sun,
  Tags,
  Terminal,
} from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { NavLink, Outlet, useLocation } from "react-router-dom";
import { waitForBackend } from "@/api/client";
import { LoggerPanel } from "@/components/layout/LoggerPanel";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

const ZOOM_LEVELS = [0.8, 1.0, 1.25, 1.5, 2.0, 3.0];

// EXPERIMENTAL light mode (invert hack). Not fleet standard — see index.css.
// Toggling `.dark` off the root flips the invert filter; persisted so the
// choice survives reloads. Delete this + the CSS block to revert.
const THEME_KEY = "arxiv-light-mode";

function useExperimentalTheme() {
  const [light, setLight] = useState(() => {
    try {
      return localStorage.getItem(THEME_KEY) === "1";
    } catch {
      return false;
    }
  });

  useEffect(() => {
    document.documentElement.classList.toggle("dark", !light);
    try {
      localStorage.setItem(THEME_KEY, light ? "1" : "0");
    } catch {
      // ignore storage errors
    }
  }, [light]);

  return { light, toggle: () => setLight((v) => !v) };
}

function useZoom() {
  const [, setZoomIndex] = useState(() => {
    try {
      const saved = localStorage.getItem("tauri-zoom");
      return saved ? ZOOM_LEVELS.indexOf(Number.parseFloat(saved)) : 0;
    } catch {
      return 0;
    }
  });

  const applyZoom = useCallback(async (level: number) => {
    localStorage.setItem("tauri-zoom", String(level));
    try {
      const w = (await import(
        "@tauri-apps/api/window"
      )) as typeof import("@tauri-apps/api/window");
      await (
        w.getCurrentWindow() as unknown as {
          setZoom: (z: number) => Promise<void>;
        }
      ).setZoom(level);
      return;
    } catch {
      /* dev browser — fall through to CSS zoom */
    }
    document.documentElement.style.zoom = String(level);
  }, []);

  useEffect(() => {
    const handler = (e: WheelEvent) => {
      if (!e.ctrlKey) return;
      e.preventDefault();
      setZoomIndex((prev) => {
        const next =
          e.deltaY < 0
            ? Math.min(prev + 1, ZOOM_LEVELS.length - 1)
            : Math.max(prev - 1, 0);
        if (next !== prev) applyZoom(ZOOM_LEVELS[next]);
        return next;
      });
    };
    window.addEventListener("wheel", handler, { passive: false });
    const saved = localStorage.getItem("tauri-zoom");
    if (saved) applyZoom(Number.parseFloat(saved));
    return () => window.removeEventListener("wheel", handler);
  }, [applyZoom]);
}

const nav = [
  { to: "/dashboard", label: "Home", icon: Home },
  { to: "/inbox", label: "Inbox", icon: Inbox },
  { to: "/search", label: "Search arXiv", icon: Search },
  { to: "/categories", label: "Categories", icon: Tags },
  { to: "/sweeps", label: "Sweeps", icon: BookMarked },
  { to: "/semantic", label: "Search library", icon: FileSearch },
  { to: "/depot", label: "Your library", icon: Library },
  { to: "/favorites", label: "Favorites", icon: Heart },
  { to: "/tools", label: "Tools & Prompts", icon: Terminal },
  { to: "/chat", label: "Chat", icon: MessageSquare },
  { to: "/skills", label: "Skills", icon: BookOpen },
  { to: "/swagger", label: "API docs", icon: FileCode },
  { to: "/logs", label: "Logs", icon: ScrollText },
  { to: "/anthropic", label: "Lab Blogs", icon: Newspaper },
  { to: "/apps", label: "Fleet apps", icon: LayoutGrid },
  { to: "/settings", label: "Settings", icon: Settings },
  { to: "/ai-settings", label: "AI settings", icon: Bot },
  { to: "/help", label: "Help", icon: HelpCircle },
] as const;

export function AppLayout() {
  useZoom();
  const { light, toggle } = useExperimentalTheme();
  const [open, setOpen] = useState(true);
  const [mobile, setMobile] = useState(false);
  const loc = useLocation();
  const [backendUp, setBackendUp] = useState(import.meta.env.DEV);
  useEffect(() => {
    void waitForBackend().then(() => setBackendUp(true));
  }, []);

  return (
    <div className="min-h-screen flex text-foreground">
      <aside
        className={cn(
          "hidden md:flex flex-col border-r border-border bg-card/40 backdrop-blur-xl h-screen pb-10 sticky top-0 z-30 transition-all duration-300",
          open ? "w-64" : "w-[4.5rem]",
        )}
      >
        <div className="h-14 flex items-center gap-2 px-4 border-b border-border/60">
          <BookMarked className="h-8 w-8 text-primary shrink-0" />
          {open && (
            <div>
              <div className="font-bold leading-tight">arxiv-mcp</div>
              <div className="text-xs text-muted-foreground">
                {import.meta.env.DEV ? "Vite · 10771" : "arxiv-mcp"}
              </div>
            </div>
          )}
          <button
            type="button"
            onClick={() => setOpen(!open)}
            className="ml-auto p-1 rounded-md hover:bg-accent text-muted-foreground hover:text-foreground transition-colors"
            title={open ? "Collapse sidebar" : "Expand sidebar"}
          >
            {open ? (
              <ChevronLeft className="h-4 w-4" />
            ) : (
              <Menu className="h-4 w-4" />
            )}
          </button>
        </div>
        <nav className="flex-1 py-4 px-2 space-y-1 overflow-y-auto">
          {nav.map(({ to, label, icon: Icon }) => (
            <NavLink
              key={to}
              to={to}
              className={({ isActive }) =>
                cn(
                  "flex items-center gap-3 rounded-lg px-3 py-2 text-sm transition-colors",
                  isActive
                    ? "bg-secondary text-secondary-foreground"
                    : "hover:bg-muted/50",
                  !open && "justify-center px-2",
                )
              }
              title={!open ? label : undefined}
            >
              <Icon className="h-5 w-5 shrink-0" />
              {open && label}
            </NavLink>
          ))}
        </nav>
      </aside>

      {/* Mobile header */}
      <div className="md:hidden fixed top-0 left-0 right-0 z-50 h-12 border-b border-border bg-background/90 backdrop-blur flex items-center px-3 gap-2">
        <Button variant="ghost" size="icon" onClick={() => setMobile(!mobile)}>
          <Menu className="h-5 w-5" />
        </Button>
        <span className="font-semibold text-sm">arxiv-mcp</span>
      </div>
      {mobile && (
        <div className="md:hidden fixed inset-0 z-40 bg-background/95 pt-14 px-3 pb-6 overflow-y-auto">
          {nav.map(({ to, label, icon: Icon }) => (
            <NavLink
              key={to}
              to={to}
              onClick={() => setMobile(false)}
              className={cn(
                "flex items-center gap-3 rounded-lg px-3 py-3 text-sm mb-1",
                loc.pathname === to ? "bg-secondary" : "hover:bg-muted/50",
              )}
            >
              <Icon className="h-5 w-5" />
              {label}
            </NavLink>
          ))}
        </div>
      )}

      <div className="flex-1 flex flex-col min-w-0 min-h-screen pt-12 md:pt-0 pb-24 md:pb-28">
        <header className="hidden md:flex h-14 items-center border-b border-border/60 px-6 bg-background/40 backdrop-blur-sm sticky top-0 z-20">
          <div className="text-sm text-muted-foreground">
            MCP HTTP proxied at <code className="text-primary">/mcp</code> · API{" "}
            <code className="text-primary">/api</code>
          </div>
          <div className="ml-auto flex items-center gap-2">
            <button
              type="button"
              onClick={toggle}
              className="p-2 rounded-md hover:bg-muted/50 text-muted-foreground hover:text-foreground transition-colors"
              title={
                light
                  ? "Switch to dark (experimental light mode)"
                  : "Switch to light (experimental, ugly)"
              }
              aria-label="Toggle light mode (experimental)"
            >
              {light ? (
                <Moon className="h-4 w-4" />
              ) : (
                <Sun className="h-4 w-4" />
              )}
            </button>
          </div>
        </header>
        <main className="flex-1 p-4 md:p-6 max-w-6xl w-full mx-auto">
          {!backendUp && (
            <p
              role="status"
              className="mb-4 rounded-md border border-amber-500/40 bg-amber-500/10 px-3 py-2 text-sm"
            >
              Starting the backend. The first start can take a minute; pages
              fill in when it is ready.
            </p>
          )}
          <AnimatePresence mode="wait">
            <motion.div
              key={loc.pathname}
              initial={{ opacity: 0, y: 8 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: -8 }}
              transition={{ duration: 0.18 }}
            >
              <Outlet />
            </motion.div>
          </AnimatePresence>
        </main>
      </div>

      <LoggerPanel />
    </div>
  );
}
