import {
  createContext, useCallback, useContext, useEffect, useId, useMemo, useRef, useState, type KeyboardEvent as ReactKeyboardEvent, type ReactNode,
} from "react";
import type { Severity } from "../api/types";

/* ------------------------------------------------------------------ icons */
const PATHS: Record<string, string> = {
  dashboard: "M3 3h8v8H3zM13 3h8v5h-8zM13 10h8v11h-8zM3 13h8v8H3z",
  alert: "M12 3l10 18H2L12 3zM12 10v5M12 18v.5",
  plan: "M4 6h16M4 12h10M4 18h16M18 10l3 2-3 2",
  wrench: "M14.7 6.3a4 4 0 0 0-5.4 5.2L3 17.8 6.2 21l6.3-6.3a4 4 0 0 0 5.2-5.4l-2.6 2.6-2.5-.5-.5-2.5 2.6-2.6z",
  map: "M9 4L3 6v14l6-2 6 2 6-2V4l-6 2-6-2zM9 4v14M15 6v14",
  mail: "M3 6h18v12H3zM3 7l9 7 9-7",
  user: "M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM4 21a8 8 0 0 1 16 0",
  agents: "M12 3v3M12 18v3M3 12h3M18 12h3M7 7l2 2M15 15l2 2M17 7l-2 2M9 15l-2 2M12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6z",
  audit: "M7 3h8l4 4v14H7zM15 3v4h4M10 12h6M10 16h6",
  sim: "M5 3l14 9-14 9V3z",
  search: "M11 4a7 7 0 1 0 0 14 7 7 0 0 0 0-14zM21 21l-5-5",
  check: "M5 12l5 5 9-10",
  x: "M6 6l12 12M18 6L6 18",
  menu: "M4 6h16M4 12h16M4 18h16",
  plane: "M2 14l8-2 4-8 2 1-2 8 6 1 2 2-2 1-6-1-3 6-2-1 1-6-8-1z",
  train: "M7 3h10a2 2 0 0 1 2 2v10a3 3 0 0 1-3 3l2 3M5 21l2-3M8 18a3 3 0 0 1-3-3V5a2 2 0 0 1 2-2M5 11h14M9 15h.5M14.5 15h.5",
  bus: "M4 4h16v13H4zM4 11h16M7 17v3M17 17v3M7.5 14h.5M16 14h.5",
  pause: "M8 5v14M16 5v14",
  play: "M7 4l13 8-13 8z",
  forward: "M5 5l7 7-7 7M13 5l7 7-7 7",
  reset: "M4 12a8 8 0 1 0 3-6.2M4 4v5h5",
  lightning: "M13 2L4 14h7l-1 8 9-12h-7l1-8z",
  signal: "M12 3v18M8 7h8M8 12h8M8 17h8",
  runway: "M9 3l-3 18M15 3l3 18M12 5v2M12 11v2M12 17v2",
  aircraft: "M2 14l8-2 4-8 2 1-2 8 6 1 2 2-2 1-6-1-3 6-2-1 1-6-8-1z",
  cascade: "M5 4h6v4H5zM9 10h6v4H9zM13 16h6v4h-6zM8 8v4M12 14v4",
  info: "M12 8v.5M12 11v6M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18z",
  shield: "M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6l8-3z",
  filter: "M3 5h18l-7 8v6l-4 2v-8L3 5z",
  chevron: "M9 6l6 6-6 6",
  sort: "M8 9l4-4 4 4M8 15l4 4 4-4",
  globe: "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM3 12h18M12 3c3 3 3 15 0 18M12 3c-3 3-3 15 0 18",
  users: "M9 11a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM3 20a6 6 0 0 1 12 0M17 11a3 3 0 1 0 0-6M21 20a5 5 0 0 0-4-5",
};

export function Icon({ name, size = 18, className }: { name: string; size?: number; className?: string }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" className={className}>
      <path d={PATHS[name] ?? PATHS.info} />
    </svg>
  );
}

export const ModeIcon = ({ mode, size = 15 }: { mode: string; size?: number }) => <Icon name={mode === "flight" ? "plane" : mode === "train" ? "train" : "bus"} size={size} />;

/* ----------------------------------------------------------------- badges */
export type Tone = "ok" | "warn" | "danger" | "crit" | "info" | "neutral";
export function Badge({ tone = "neutral", children, dot, pulse, title }: { tone?: Tone; children: ReactNode; dot?: boolean; pulse?: boolean; title?: string }) {
  return (
    <span className={`badge tone-${tone}${pulse ? " pulse" : ""}`} title={title}>
      {dot && <span className="dot" />}
      {children}
    </span>
  );
}
export function SeverityBadge({ severity, score }: { severity: Severity; score?: number }) {
  return (
    <span className={`badge sev-${severity}`}>
      <span className="dot" />
      {severity[0].toUpperCase() + severity.slice(1)}
      {score !== undefined && <span style={{ opacity: 0.75 }}>· {score}</span>}
    </span>
  );
}

/* ----------------------------------------------------------------- layout */
export function Card({ title, sub, actions, children, flush, className }: { title?: ReactNode; sub?: ReactNode; actions?: ReactNode; children: ReactNode; flush?: boolean; className?: string }) {
  return (
    <section className={`card${flush ? " flush" : ""} ${className ?? ""}`}>
      {(title || actions) && (
        <div className="card-head">
          <div className="grow">
            {title && <h2>{title}</h2>}
            {sub && <div className="sub">{sub}</div>}
          </div>
          {actions}
        </div>
      )}
      <div className="card-body">{children}</div>
    </section>
  );
}

export function Kpi({ label, value, foot, tone }: { label: string; value: ReactNode; foot?: ReactNode; tone?: "danger" | "warn" | "ok" | "accent" }) {
  return (
    <div className={`kpi${tone ? ` tone-${tone}` : ""}`}>
      <div className="kpi-label">{label}</div>
      <div className="kpi-value">{value}</div>
      {foot && <div className="kpi-foot">{foot}</div>}
    </div>
  );
}

export function PageHead({ title, sub, children }: { title: string; sub?: string; children?: ReactNode }) {
  return (
    <div className="page-head">
      <div className="grow">
        <h1>{title}</h1>
        {sub && <p>{sub}</p>}
      </div>
      {children}
    </div>
  );
}

export function Empty({ icon = "info", title, children }: { icon?: string; title: string; children?: ReactNode }) {
  return (
    <div className="empty" role="status">
      <div className="ico"><Icon name={icon} /></div>
      <h3>{title}</h3>
      {children && <p style={{ maxWidth: 420 }}>{children}</p>}
    </div>
  );
}

export function Skeleton({ h = 16, w = "100%" }: { h?: number; w?: number | string }) {
  return <div className="skeleton" style={{ height: h, width: w }} aria-hidden="true" />;
}
export function SkeletonBlock({ rows = 4 }: { rows?: number }) {
  return (
    <div className="col" style={{ gap: 12 }} role="status" aria-label="Loading">
      {Array.from({ length: rows }).map((_, i) => <Skeleton key={i} h={18} w={`${95 - i * 9}%`} />)}
    </div>
  );
}
export function ErrorBanner({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <div className="banner danger" role="alert">
      <Icon name="alert" size={16} />
      <div className="grow">{message}</div>
      {onRetry && <button className="btn sm" onClick={onRetry}>Retry</button>}
    </div>
  );
}

export function Meter({ value, tone, label }: { value: number; tone?: "ok" | "warn" | "danger"; label?: string }) {
  const v = Math.max(0, Math.min(100, value));
  const t = tone ?? (v >= 75 ? "ok" : v >= 50 ? "warn" : "danger");
  return (
    <div className={`meter ${t}`} role="meter" aria-valuenow={Math.round(v)} aria-valuemin={0} aria-valuemax={100} aria-label={label}>
      <span style={{ width: `${v}%` }} />
    </div>
  );
}

export function Gauge({ value, label }: { value: number; label: string }) {
  const pct = Math.round(value * 100);
  const color = pct >= 80 ? "var(--ok)" : pct >= 60 ? "var(--accent)" : pct >= 45 ? "var(--warn)" : "var(--danger)";
  const r = 30, c = 2 * Math.PI * r;
  return (
    <div className="gauge" role="img" aria-label={`${label}: ${pct}%`}>
      <svg viewBox="0 0 72 72" width="72" height="72">
        <circle cx="36" cy="36" r={r} fill="none" stroke="var(--surface-3)" strokeWidth="7" />
        <circle cx="36" cy="36" r={r} fill="none" stroke={color} strokeWidth="7" strokeLinecap="round" strokeDasharray={`${(c * pct) / 100} ${c}`} transform="rotate(-90 36 36)" />
      </svg>
      <span>{pct}</span>
    </div>
  );
}

export function Sparkline({ data, color = "var(--accent)", w = 120, h = 30 }: { data: number[]; color?: string; w?: number; h?: number }) {
  if (data.length < 2) return <svg className="spark" width={w} height={h} />;
  const max = Math.max(100, ...data), min = 0;
  const pts = data.map((v, i) => `${(i / (data.length - 1)) * (w - 2) + 1},${h - 2 - ((v - min) / (max - min)) * (h - 4)}`).join(" ");
  return (
    <svg className="spark" width={w} height={h} role="img" aria-label={`Trend ${data.join(", ")}`}>
      <polyline points={pts} fill="none" stroke={color} strokeWidth="1.8" strokeLinejoin="round" strokeLinecap="round" />
    </svg>
  );
}

export function Tabs<T extends string>({ tabs, value, onChange }: { tabs: { id: T; label: string; count?: number }[]; value: T; onChange: (t: T) => void }) {
  const move = (e: ReactKeyboardEvent<HTMLButtonElement>, index: number) => {
    let next = index;
    if (e.key === "ArrowRight") next = (index + 1) % tabs.length;
    else if (e.key === "ArrowLeft") next = (index - 1 + tabs.length) % tabs.length;
    else if (e.key === "Home") next = 0;
    else if (e.key === "End") next = tabs.length - 1;
    else return;
    e.preventDefault();
    onChange(tabs[next].id);
    e.currentTarget.parentElement?.querySelectorAll<HTMLButtonElement>('[role="tab"]')[next]?.focus();
  };
  return (
    <div className="tabs" role="tablist">
      {tabs.map((t, index) => (
        <button key={t.id} role="tab" aria-selected={value === t.id} tabIndex={value === t.id ? 0 : -1}
          className="tab" onKeyDown={(e) => move(e, index)} onClick={() => onChange(t.id)}>
          {t.label}
          {t.count !== undefined && <span className="count">{t.count}</span>}
        </button>
      ))}
    </div>
  );
}

export function Switch({ checked, onChange, label }: { checked: boolean; onChange: (v: boolean) => void; label: string }) {
  const id = useId();
  return (
    <label className="switch" htmlFor={id}>
      <input id={id} type="checkbox" checked={checked} onChange={(e) => onChange(e.target.checked)} />
      <span>{label}</span>
    </label>
  );
}

export function Spinner() { return <span className="spinner" role="status" aria-label="Working" />; }

/* ------------------------------------------------------------------ modal */
export function Modal({ title, onClose, children, footer, wide, labelledBy, dismissible = true }: { title: ReactNode; onClose: () => void; children: ReactNode; footer?: ReactNode; wide?: boolean; labelledBy?: string; dismissible?: boolean }) {
  const ref = useRef<HTMLDivElement>(null);
  const dismissRef = useRef(dismissible);
  dismissRef.current = dismissible;
  const titleId = useId();
  useEffect(() => {
    const prev = document.activeElement as HTMLElement | null;
    const node = ref.current;
    const focusables = () => Array.from(node?.querySelectorAll<HTMLElement>('button, [href], input, select, textarea, [tabindex]:not([tabindex="-1"])') ?? []).filter((e) => !e.hasAttribute("disabled"));
    (focusables().find((e) => e.dataset.autofocus !== undefined) ?? focusables()[0] ?? node)?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape" && dismissRef.current) { e.stopPropagation(); onClose(); }
      if (e.key === "Tab") {
        const f = focusables();
        if (!f.length) return;
        const first = f[0], last = f[f.length - 1];
        if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
        else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
      }
    };
    document.addEventListener("keydown", onKey);
    const overflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => { document.removeEventListener("keydown", onKey); document.body.style.overflow = overflow; prev?.focus?.(); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  return (
    <div className="modal-back" onMouseDown={(e) => e.target === e.currentTarget && dismissible && onClose()}>
      <div className={`modal${wide ? " wide" : ""}`} role="dialog" aria-modal="true" aria-labelledby={labelledBy ?? titleId} ref={ref} tabIndex={-1}>
        <div className="modal-head">
          <h2 id={titleId} className="grow" style={{ fontSize: 18 }}>{title}</h2>
          <button className="btn ghost icon sm" onClick={onClose} disabled={!dismissible} aria-label="Close dialog"><Icon name="x" size={16} /></button>
        </div>
        <div className="modal-body">{children}</div>
        {footer && <div className="modal-foot">{footer}</div>}
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ toast */
interface Toast { id: number; kind: "ok" | "error" | "info"; text: string }
const ToastCtx = createContext<(kind: Toast["kind"], text: string) => void>(() => {});
export const useToast = () => useContext(ToastCtx);

export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<Toast[]>([]);
  const push = useCallback((kind: Toast["kind"], text: string) => {
    const id = Date.now() + Math.random();
    setToasts((t) => [...t.slice(-3), { id, kind, text }]);
    window.setTimeout(() => setToasts((t) => t.filter((x) => x.id !== id)), kind === "error" ? 8000 : 5000);
  }, []);
  return (
    <ToastCtx.Provider value={push}>
      {children}
      <div className="toasts" aria-live="polite" aria-atomic="false">
        {toasts.map((t) => (
          <div key={t.id} className={`toast ${t.kind}`} role={t.kind === "error" ? "alert" : "status"}>
            <div className="grow">{t.text}</div>
            <button className="btn ghost icon sm" aria-label="Dismiss" onClick={() => setToasts((x) => x.filter((y) => y.id !== t.id))}><Icon name="x" size={14} /></button>
          </div>
        ))}
      </div>
    </ToastCtx.Provider>
  );
}

/* ------------------------------------------------------------- data table */
export interface Column<T> {
  key: string;
  header: string;
  render?: (row: T) => ReactNode;
  sortValue?: (row: T) => string | number;
  searchText?: (row: T) => string;
  align?: "right";
  hideSm?: boolean;
}

export function DataTable<T>({
  rows, columns, rowKey, searchPlaceholder = "Search...", pageSize = 10, initialSort, onRowClick, empty, tools, label, searchable = true,
}: {
  rows: T[]; columns: Column<T>[]; rowKey: (r: T) => string; searchPlaceholder?: string; pageSize?: number; initialSort?: { key: string; dir: "asc" | "desc" };
  onRowClick?: (r: T) => void; empty?: ReactNode; tools?: ReactNode; label: string; searchable?: boolean;
}) {
  const [q, setQ] = useState("");
  const [sort, setSort] = useState(initialSort);
  const [page, setPage] = useState(0);

  const filtered = useMemo(() => {
    const ql = q.trim().toLowerCase();
    let out = rows;
    if (ql) {
      out = rows.filter((r) => columns.some((c) => (c.searchText ? c.searchText(r) : String(c.sortValue?.(r) ?? "")).toLowerCase().includes(ql)));
    }
    if (sort) {
      const col = columns.find((c) => c.key === sort.key);
      if (col?.sortValue) {
        const f = col.sortValue;
        out = [...out].sort((a, b) => {
          const x = f(a), y = f(b);
          const r = typeof x === "number" && typeof y === "number" ? x - y : String(x).localeCompare(String(y));
          return sort.dir === "asc" ? r : -r;
        });
      }
    }
    return out;
  }, [rows, columns, q, sort]);

  useEffect(() => setPage(0), [q, sort, rows.length]);
  const pages = Math.max(1, Math.ceil(filtered.length / pageSize));
  const cur = Math.min(page, pages - 1);
  const slice = filtered.slice(cur * pageSize, cur * pageSize + pageSize);

  return (
    <div>
      {(searchable || tools) && (
        <div className="table-tools">
          {searchable && (
            <div className="search" style={{ width: 260, maxWidth: "100%" }}>
              <Icon name="search" size={15} />
              <input className="input" type="search" placeholder={searchPlaceholder} value={q} onChange={(e) => setQ(e.target.value)} aria-label={`Search ${label}`} />
            </div>
          )}
          {tools}
          <span className="muted right" aria-live="polite">{filtered.length} of {rows.length}</span>
        </div>
      )}
      <div className="table-wrap">
        <table className="tbl" aria-label={label}>
          <thead>
            <tr>
              {columns.map((c) => (
                <th key={c.key} className={`${c.align === "right" ? "num" : ""}${c.hideSm ? " hide-sm" : ""}`} aria-sort={sort?.key === c.key ? (sort.dir === "asc" ? "ascending" : "descending") : undefined}>
                  {c.sortValue ? (
                    <button onClick={() => setSort((s) => (s?.key === c.key ? { key: c.key, dir: s.dir === "asc" ? "desc" : "asc" } : { key: c.key, dir: "asc" }))}>
                      {c.header}
                      <span aria-hidden="true" style={{ opacity: sort?.key === c.key ? 1 : 0.35, fontSize: 10 }}>{sort?.key === c.key ? (sort.dir === "asc" ? "▲" : "▼") : "↕"}</span>
                    </button>
                  ) : c.header}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {slice.map((r) => (
              <tr
                key={rowKey(r)}
                className={onRowClick ? "clickable" : undefined}
                onClick={onRowClick ? () => onRowClick(r) : undefined}
                tabIndex={onRowClick ? 0 : undefined}
                onKeyDown={onRowClick ? (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); onRowClick(r); } } : undefined}
              >
                {columns.map((c) => (
                  <td key={c.key} className={`${c.align === "right" ? "num" : ""}${c.hideSm ? " hide-sm" : ""}`}>
                    {c.render ? c.render(r) : String(c.sortValue?.(r) ?? "")}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {filtered.length === 0 && (empty ?? <Empty icon="search" title="No matching records">Try a different search term or clear a filter.</Empty>)}
      {filtered.length > pageSize && (
        <div className="table-foot">
          <span>Page {cur + 1} of {pages}</span>
          <div className="row right">
            <button className="btn sm" disabled={cur === 0} onClick={() => setPage(cur - 1)}>Previous</button>
            <button className="btn sm" disabled={cur >= pages - 1} onClick={() => setPage(cur + 1)}>Next</button>
          </div>
        </div>
      )}
    </div>
  );
}

export function delayClass(min: number) {
  return min >= 60 ? "delay-2" : min >= 15 ? "delay-1" : "delay-0";
}
