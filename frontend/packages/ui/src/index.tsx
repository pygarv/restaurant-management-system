import type { ReactNode, ButtonHTMLAttributes, InputHTMLAttributes } from "react";
import { useState } from "react";
import { NavLink, Link } from "react-router-dom";
import { Menu, X, type LucideIcon } from "lucide-react";
import { GlassFilter, ThemeToggle } from "./theme";
import "./styles/app.css";

export { GlassFilter, ThemeToggle, useTheme, setTheme, currentTheme, type Theme } from "./theme";

// Buttons

type ButtonProps = ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: "primary" | "secondary" | "ghost" | "danger";
  size?: "sm" | "md" | "lg";
  block?: boolean;
  icon?: LucideIcon;
};

export function Button({ variant = "secondary", size = "md", block, icon: Icon, className = "", children, type = "button", ...rest }: ButtonProps) {
  const cls = ["btn", variant !== "secondary" && `btn--${variant}`, size !== "md" && `btn--${size}`, block && "btn--block", className].filter(Boolean).join(" ");
  return (
    <button type={type} className={cls} {...rest}>
      {Icon && <Icon aria-hidden="true" />}
      {children}
    </button>
  );
}

export function LinkButton({ to, variant = "secondary", size = "md", block, icon: Icon, children }: { to: string; variant?: ButtonProps["variant"]; size?: ButtonProps["size"]; block?: boolean; icon?: LucideIcon; children: ReactNode }) {
  const cls = ["btn", variant !== "secondary" && `btn--${variant}`, size !== "md" && `btn--${size}`, block && "btn--block"].filter(Boolean).join(" ");
  return (
    <Link to={to} className={cls}>
      {Icon && <Icon aria-hidden="true" />}
      {children}
    </Link>
  );
}

// Surfaces

export function Panel({ title, meta, actions, children, className = "" }: { title?: ReactNode; meta?: ReactNode; actions?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section className={`panel ${className}`}>
      {(title || actions) && (
        <header className="panel__head">
          <div className="row">
            {title && <h2>{title}</h2>}
            {meta && <small>{meta}</small>}
          </div>
          {actions}
        </header>
      )}
      {children}
    </section>
  );
}

export function PageHead({ title, sub, actions }: { title: string; sub?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="page-head">
      <div>
        <h1>{title}</h1>
        {sub && <p>{sub}</p>}
      </div>
      {actions && <div className="page-head__actions">{actions}</div>}
    </div>
  );
}

export function Chip({ tone = "neutral", children }: { tone?: "neutral" | "amber" | "cool" | "ok" | "bad"; children: ReactNode }) {
  return <span className={`chip${tone !== "neutral" ? ` chip--${tone}` : ""}`}>{children}</span>;
}

export function Stat({ label, value, unit, size }: { label: string; value: ReactNode; unit?: string; size?: "xl" }) {
  return (
    <div className="stat">
      <span className="stat__label">{label}</span>
      <span className={`reading${size === "xl" ? " reading--xl" : ""}`}>
        {value}
        {unit && <span className="stat__unit">{unit}</span>}
      </span>
    </div>
  );
}

export function Measured({ children, tone }: { children: ReactNode; tone?: "person" | "instrument" }) {
  return <span className={`measured${tone ? ` ${tone}` : ""}`}>{children}</span>;
}

// Inputs

type FieldProps = InputHTMLAttributes<HTMLInputElement> & { label: string; help?: string };

export function Field({ label, help, id, ...rest }: FieldProps) {
  const fieldId = id ?? `f-${label.toLowerCase().replace(/\W+/g, "-")}`;
  return (
    <div className="field">
      <label className="field__label" htmlFor={fieldId}>{label}</label>
      <input id={fieldId} className="input" {...rest} />
      <span className="field__help">{help}</span>
    </div>
  );
}

export function Segmented<T extends string>({ options, value, onChange, label }: { options: { value: T; label: string }[]; value: T; onChange: (v: T) => void; label: string }) {
  return (
    <div className="segmented" role="group" aria-label={label}>
      {options.map((o) => (
        <button key={o.value} type="button" aria-pressed={o.value === value} onClick={() => onChange(o.value)}>{o.label}</button>
      ))}
    </div>
  );
}

export function Tabs<T extends string>({ tabs, value, onChange, label }: { tabs: { value: T; label: string }[]; value: T; onChange: (v: T) => void; label: string }) {
  return (
    <div className="tabs" role="tablist" aria-label={label}>
      {tabs.map((t) => (
        <button key={t.value} type="button" role="tab" aria-selected={t.value === value} onClick={() => onChange(t.value)}>{t.label}</button>
      ))}
    </div>
  );
}

// Data region states

export function EmptyState({ title, body, action }: { title: string; body?: string; action?: ReactNode }) {
  return (
    <div className="state" role="status">
      <h3>{title}</h3>
      {body && <p className="small">{body}</p>}
      {action}
    </div>
  );
}

export function ErrorState({ title, body, onRetry }: { title: string; body?: string; onRetry?: () => void }) {
  return (
    <div className="state state--error" role="alert">
      <h3>{title}</h3>
      {body && <p className="small">{body}</p>}
      {onRetry && <Button onClick={onRetry}>Try again</Button>}
    </div>
  );
}

export function Skeleton({ lines = 4 }: { lines?: number }) {
  return (
    <div className="skeleton" aria-busy="true" aria-label="Loading">
      {Array.from({ length: lines }, (_, i) => (
        <span key={i} className="skeleton__line" style={{ width: `${90 - (i % 3) * 18}%` }} />
      ))}
    </div>
  );
}

export type RegionState = "loading" | "empty" | "error" | "full";

/** Cycles a data region through its four states so a reviewer can see each one. */
export function useRegionState(initial: RegionState = "full"): [RegionState, () => void] {
  const [state, set] = useState<RegionState>(initial);
  const order: RegionState[] = ["full", "loading", "empty", "error"];
  return [state, () => set(order[(order.indexOf(state) + 1) % order.length])];
}

// Shell

export interface NavItem { to: string; label: string; icon: LucideIcon; group?: string }

export function Shell({ items, user, role, outletName, onSignOut, children }: { items: NavItem[]; user: string; role: string; outletName?: string; onSignOut?: () => void; children: ReactNode }) {
  const [open, setOpen] = useState(false);
  const groups = Array.from(new Set(items.map((i) => i.group ?? "")));
  return (
    <div className="shell">
      <GlassFilter />
      <aside className="shell__side lg" data-open={open} id="side-nav">
        <div className="spread">
          <Link to="/" className="brand" aria-label="Home">
            <span className="brand__mark" aria-hidden="true" />
            <span>{outletName ?? ""}<small>Restaurant</small></span>
          </Link>
          <Button variant="ghost" size="sm" className="menu-toggle icon-btn" aria-label="Close menu" icon={X} onClick={() => setOpen(false)} />
        </div>
        <nav className="nav" aria-label="Main">
          {groups.map((g) => (
            <div key={g} className="nav">
              {g && <span className="nav__group">{g}</span>}
              {items.filter((i) => (i.group ?? "") === g).map((i) => (
                <NavLink key={i.to} to={i.to} onClick={() => setOpen(false)}>
                  <i.icon aria-hidden="true" />
                  {i.label}
                </NavLink>
              ))}
            </div>
          ))}
        </nav>
        <div className="shell__user">
          <span className="avatar" aria-hidden="true">{user.split(" ").map((w) => w[0]).join("")}</span>
          <span className="shell__who">{user}<span className="muted xs">{role}</span></span>
          <ThemeToggle />
        </div>
        {onSignOut && <Button variant="ghost" size="sm" block onClick={onSignOut}>Sign out</Button>}
      </aside>
      {open && <button type="button" className="shell__scrim" aria-label="Close menu" onClick={() => setOpen(false)} />}
      <main className="shell__main">
        <div className="shell__top lg">
          <Button variant="ghost" size="sm" className="icon-btn" aria-label="Open menu" aria-controls="side-nav" aria-expanded={open} icon={Menu} onClick={() => setOpen(true)} />
          <span className="brand"><span className="brand__mark" aria-hidden="true" />{outletName ?? ""}</span>
          <ThemeToggle />
        </div>
        {children}
      </main>
    </div>
  );
}

export function Bars({ values, labels, label }: { values: number[]; labels: string[]; label: string }) {
  const max = Math.max(...values);
  return (
    <figure className="chart" aria-label={label} style={{ margin: 0 }}>
      <div className="bars">
        {values.map((v, i) => (
          <span key={i} style={{ height: `${(v / max) * 100}%` }} title={`${labels[i]}: ${v}`} />
        ))}
      </div>
      <div className="bars__labels">{labels.map((l) => <span key={l}>{l}</span>)}</div>
    </figure>
  );
}

// Live data regions

interface QueryLike<T> { data: T | undefined; isPending: boolean; isError: boolean; error: unknown; refetch: () => unknown }

/** Shows loading, error and empty states around live data, then the content. */
export function Async<T>({ query, isEmpty, emptyTitle = "Nothing here yet", emptyBody, children }: { query: QueryLike<T>; isEmpty?: (data: T) => boolean; emptyTitle?: string; emptyBody?: string; children: (data: T) => ReactNode }) {
  if (query.isPending) return <Skeleton />;
  if (query.isError || query.data === undefined) {
    const message = query.error instanceof Error ? query.error.message : "Please check the connection and try again.";
    return <ErrorState title="Could not load this" body={message} onRetry={() => void query.refetch()} />;
  }
  if (isEmpty?.(query.data)) return <EmptyState title={emptyTitle} body={emptyBody} />;
  return <>{children(query.data)}</>;
}

/** An inline message for the result of an action. */
export function Notice({ tone = "bad", children }: { tone?: "bad" | "ok"; children: ReactNode }) {
  if (!children) return null;
  return <p className={`notice notice--${tone}`} role={tone === "bad" ? "alert" : "status"}>{children}</p>;
}
