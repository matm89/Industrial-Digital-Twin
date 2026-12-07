import type { ReactNode } from "react";

export function SearchIcon() {
  return (
    <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
      <circle cx="6.5" cy="6.5" r="4.5" />
      <path d="M10 10l4.5 4.5" strokeLinecap="round" />
    </svg>
  );
}

export function StateIcon({ state }: { state: "ok" | "warn" | "bad" }) {
  const map = { ok: ["✔", "Sin problemas"], warn: ["⚠", "Con avisos"], bad: ["✖", "Con errores"] } as const;
  return (
    <span className={`state-ic ${state}`} title={map[state][1]}>
      {map[state][0]}
    </span>
  );
}

export function Filter({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flt">
      <label>{label}</label>
      {children}
    </div>
  );
}

export function HeadField({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="hf">
      <div className="l">{label}</div>
      <div className="v">{children ?? "—"}</div>
    </div>
  );
}

export function Tabs<T extends string>(props: {
  tabs: { id: T; label: string }[];
  active: T;
  onChange: (id: T) => void;
}) {
  return (
    <div className="tabs">
      {props.tabs.map((t) => (
        <div
          key={t.id}
          className={`tab${t.id === props.active ? " active" : ""}`}
          onClick={() => props.onChange(t.id)}
        >
          {t.label}
        </div>
      ))}
    </div>
  );
}

export function Modal(props: {
  title: string;
  children: ReactNode;
  onClose: () => void;
  footer: ReactNode;
  wide?: boolean;
}) {
  return (
    <div className="overlay" onMouseDown={props.onClose}>
      <div className={`modal${props.wide ? " wide" : ""}`} onMouseDown={(e) => e.stopPropagation()}>
        <h3>{props.title}</h3>
        <div className="body">{props.children}</div>
        <div className="foot">{props.footer}</div>
      </div>
    </div>
  );
}

export function Message(props: { kind: "err" | "okmsg" | "warnmsg"; children: ReactNode }) {
  return <div className={`msg ${props.kind}`}>{props.children}</div>;
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="empty">{children}</div>;
}
