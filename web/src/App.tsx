import { AnimatePresence, MotionConfig, motion } from "framer-motion";
import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { About } from "./components/About";
import { ApiRef } from "./components/ApiRef";
import { Benchmark } from "./components/Benchmark";
import { Exports } from "./components/Exports";
import { Library } from "./components/Library";
import { Workspace } from "./components/Workspace";

type Toast = { id: number; text: string; tone?: "bad" };
const ToastCtx = createContext<(text: string, tone?: "bad") => void>(() => {});
export const useToast = () => useContext(ToastCtx);

function useHashRoute() {
  const [hash, setHash] = useState(() => window.location.hash || "#/");
  useEffect(() => {
    const on = () => setHash(window.location.hash || "#/");
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  return hash.replace(/^#/, "");
}

export function navigate(path: string) {
  window.location.hash = path;
}

function Logo() {
  return (
    <svg viewBox="0 0 32 32" aria-hidden="true">
      <rect width="32" height="32" rx="7" fill="var(--ink)" />
      <rect x="7" y="9" width="12" height="12" rx="1.5" fill="none" stroke="var(--accent)" strokeWidth="2.4" />
      <rect x="13" y="12" width="12" height="12" rx="1.5" fill="none" stroke="var(--ground)" strokeWidth="2.4" />
    </svg>
  );
}

function ThemeToggle() {
  const [theme, setTheme] = useState<string>(() => localStorage.getItem("parallax-theme") || "auto");
  useEffect(() => {
    const mq = window.matchMedia("(prefers-color-scheme: dark)");
    const apply = () => {
      const t = theme === "auto" ? (mq.matches ? "dark" : "light") : theme;
      document.documentElement.dataset.theme = t;
    };
    apply();
    mq.addEventListener("change", apply);
    localStorage.setItem("parallax-theme", theme);
    return () => mq.removeEventListener("change", apply);
  }, [theme]);
  const next = theme === "auto" ? "light" : theme === "light" ? "dark" : "auto";
  const label = theme === "auto" ? "Theme: match system" : theme === "light" ? "Theme: light" : "Theme: dark";
  return (
    <button className="btn ghost small" onClick={() => setTheme(next)} aria-label={`${label}. Switch to ${next}.`} title={label}>
      {theme === "auto" ? "Auto" : theme === "light" ? "Light" : "Dark"}
    </button>
  );
}

export function App() {
  const route = useHashRoute();
  const [toasts, setToasts] = useState<Toast[]>([]);
  const toast = useCallback((text: string, tone?: "bad") => {
    const id = Date.now() + Math.random();
    setToasts((t) => [...t.slice(-3), { id, text, tone }]);
    setTimeout(() => setToasts((t) => t.filter((x) => x.id !== id)), tone === "bad" ? 9000 : 4500);
  }, []);

  const page = useMemo(() => {
    const m = route.match(/^\/clip\/([A-Za-z0-9_-]+)/);
    if (m) return { key: "clip", el: <Workspace videoId={m[1]} /> };
    if (route.startsWith("/benchmark")) return { key: "bench", el: <Benchmark /> };
    if (route.startsWith("/exports")) return { key: "exports", el: <Exports /> };
    if (route.startsWith("/about")) return { key: "about", el: <About /> };
    if (route.startsWith("/api")) return { key: "api", el: <ApiRef /> };
    return { key: "home", el: <Library /> };
  }, [route]);

  useEffect(() => {
    const titles: Record<string, string> = { home: "Clips", bench: "Tracker benchmark", exports: "Exports", about: "What the lab refuses", clip: "Clip", api: "API" };
    document.title = `${titles[page.key]} · parallax-lab`;
  }, [page.key]);

  const current = (k: string) => (page.key === k || (k === "home" && page.key === "clip") ? "page" : undefined);

  return (
    <MotionConfig reducedMotion="user">
      <ToastCtx.Provider value={toast}>
        <a className="skip" href="#main">Skip to content</a>
        <header className="topbar">
          <a className="brand" href="#/" aria-label="parallax-lab, home">
            <Logo />
            parallax-lab
          </a>
          <nav className="nav" aria-label="Main">
            <a href="#/" aria-current={current("home")}>Clips</a>
            <a href="#/benchmark" aria-current={current("bench")}>Benchmark</a>
            <a href="#/exports" aria-current={current("exports")}>Exports</a>
            <a href="#/about" aria-current={current("about")}>Privacy</a>
          </nav>
          <span className="spacer" />
          <ThemeToggle />
        </header>
        <main id="main" tabIndex={-1}>
          {page.el}
        </main>
        <footer className="footer">
          <span>Runs on this computer. Nothing is uploaded anywhere.</span>
          <a href="#/about">What the lab refuses to do</a>
          <a href="#/api">API</a>
        </footer>
        <div className="toast-wrap" role="status" aria-live="polite">
          <AnimatePresence initial={false}>
            {toasts.map((t) => (
              <motion.div
                key={t.id}
                className={`toast ${t.tone || ""}`}
                initial={{ opacity: 0, y: 8 }}
                animate={{ opacity: 1, y: 0 }}
                exit={{ opacity: 0, y: 4 }}
                transition={{ duration: 0.18, ease: "easeOut" }}
              >
                {t.text}
              </motion.div>
            ))}
          </AnimatePresence>
        </div>
      </ToastCtx.Provider>
    </MotionConfig>
  );
}
