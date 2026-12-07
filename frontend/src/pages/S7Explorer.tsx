import { useCallback, useEffect, useMemo, useState } from "react";
import { api, describeError } from "../api";
import { Empty, Filter, Message } from "../components";
import type { MappingView, S7Check, S7CheckReport, S7SymbolView, S7SymbolsView, Signal, SignalMapping } from "../types";

/**
 * Explorador S7: S7comm no deja leer los nombres de las variables del PLC, así que el árbol sale
 * de lo exportado de TIA Portal (tablas de variables y fuentes de DB). Aquí solo se muestra y se
 * construye el mapping; el backend interpreta los ficheros, calcula los offsets y valida al guardar.
 */

const STATUS_TEXT: Record<S7Check["status"], string> = {
  ok: "Correcto",
  not_in_import: "Sin variable",
  type_mismatch: "Tipo distinto",
  optimized_db: "DB optimizada",
  read_error: "No se lee",
};

const PLC_TEXT: Record<S7CheckReport["plc"], string> = {
  read: "leído del PLC",
  not_configured: "sin conexión S7 configurada",
  unreachable: "PLC sin conexión",
  unavailable: "lectura no disponible",
};

const MAX_FILTERED = 500;

interface TreeNode {
  key: string;
  label: string;
  children: TreeNode[];
  symbol?: S7SymbolView;
}

function buildTree(symbols: S7SymbolView[]): TreeNode[] {
  const root: TreeNode = { key: "", label: "", children: [] };
  const index = new Map<string, TreeNode>([["", root]]);
  for (const s of symbols) {
    let parent = root;
    s.path.forEach((label, i) => {
      const key = s.path.slice(0, i + 1).join("\u0000");
      const leaf = i === s.path.length - 1;
      let node = leaf ? undefined : index.get(key);
      if (!node) {
        node = { key: leaf ? `${key}\u0001${s.source}` : key, label, children: [], symbol: leaf ? s : undefined };
        if (!leaf) index.set(key, node);
        parent.children.push(node);
      }
      parent = node;
    });
  }
  return root.children;
}

async function toBase64(file: File): Promise<string> {
  const bytes = new Uint8Array(await file.arrayBuffer());
  let binary = "";
  for (let i = 0; i < bytes.length; i += 0x8000) binary += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(binary);
}

function show(v: S7Check["value"]): string {
  if (v === null) return "";
  if (typeof v === "number") return Number.isInteger(v) ? String(v) : v.toPrecision(6);
  return String(v);
}

/** Mapping S7 de ``signal`` en la dirección de ``sym``; conserva lo configurado (escalado, tag…). */
function linkedMapping(signal: Signal, current: SignalMapping | undefined, sym: S7SymbolView): SignalMapping | string {
  if (!sym.linkable || sym.area === null || sym.byte_offset === null) return sym.reason ?? "Variable sin dirección";
  const isBool = signal.data_type === "bool";
  if (isBool !== sym.plc_types.includes("BOOL")) {
    return `${signal.id} es ${isBool ? "BOOL" : "analógica"} y ${sym.name} es ${sym.data_type}: elige otra señal u otra variable`;
  }
  const plcType = current && sym.plc_types.includes(current.plc_type) ? current.plc_type : sym.plc_types[0];
  const keep: SignalMapping = { ...(current ?? ({} as SignalMapping)) };
  for (const k of ["node_id", "symbol", "area", "db_number", "byte_offset", "bit_offset"] as const) delete keep[k];
  const out: SignalMapping = {
    ...keep,
    signal_id: signal.id,
    transport: "s7",
    direction: signal.direction === "command" ? "plc_to_twin" : "twin_to_plc",
    plc_type: plcType as SignalMapping["plc_type"],
    enabled: current?.enabled ?? true,
    access: current?.access ?? "read_only",
    plc_tag: current?.plc_tag || sym.name.slice(0, 120),
    area: sym.area as "M" | "DB",
    byte_offset: sym.byte_offset,
  };
  if (sym.area === "DB" && sym.db_number !== null) out.db_number = sym.db_number;
  if (plcType === "BOOL" && sym.bit_offset !== null) out.bit_offset = sym.bit_offset;
  return out;
}

function s7Address(m: SignalMapping): string {
  if (m.transport !== "s7") return m.transport;
  const where = m.area === "DB" ? `DB${m.db_number}.` : "M";
  return `${where}${m.byte_offset}${m.bit_offset !== undefined && m.bit_offset !== null ? `.${m.bit_offset}` : ""}`;
}

export function S7ExplorerPage() {
  const [data, setData] = useState<S7SymbolsView | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [open, setOpen] = useState<Set<string>>(new Set());
  const [filter, setFilter] = useState("");
  const [selected, setSelected] = useState<S7SymbolView | null>(null);
  const [signals, setSignals] = useState<Signal[]>([]);
  const [view, setView] = useState<MappingView | null>(null);
  const [signalId, setSignalId] = useState("");
  const [linkMsg, setLinkMsg] = useState<{ kind: "okmsg" | "err"; text: string } | null>(null);
  const [report, setReport] = useState<S7CheckReport | null>(null);
  const [checkError, setCheckError] = useState<string | null>(null);
  const [checking, setChecking] = useState(false);
  const [numbers, setNumbers] = useState<Record<string, string>>({});
  const [server, setServer] = useState("");

  const reloadMapping = useCallback(async () => {
    const [m, s] = await Promise.all([api.mapping(), api.signals()]);
    setView(m);
    setSignals(s);
  }, []);

  const runCheck = useCallback(async () => {
    setChecking(true);
    try {
      setReport(await api.s7Check());
      setCheckError(null);
    } catch (e) {
      setCheckError(describeError(e));
    } finally {
      setChecking(false);
    }
  }, []);

  const apply = useCallback((d: S7SymbolsView) => {
    setData(d);
    setNumbers({});
    // la selección se renueva (puede haber cambiado el número de DB y la dirección)
    setSelected((cur) => (cur ? d.symbols.find((s) => s.name === cur.name && s.source === cur.source) ?? null : null));
  }, []);

  useEffect(() => {
    api.s7Symbols().then(apply).catch((e) => setError(describeError(e)));
    reloadMapping().catch((e) => setError(describeError(e)));
    api
      .plcConfig()
      .then((c) => setServer(c.s7 ? `${c.s7.host} · rack ${c.s7.rack} · slot ${c.s7.slot}` : ""))
      .catch(() => setServer(""));
  }, [apply, reloadMapping]);

  const tree = useMemo(() => buildTree(data?.symbols ?? []), [data]);
  const byId = useMemo(() => new Map((view?.mapping.mappings ?? []).map((m) => [m.signal_id, m])), [view]);
  const blocks = useMemo(() => new Map((data?.blocks ?? []).map((b) => [b.name, b])), [data]);

  async function importFiles(list: FileList | null) {
    if (!list || list.length === 0) return;
    setBusy(true);
    try {
      const files = await Promise.all(
        Array.from(list).map(async (f) => ({ name: f.name, content_base64: await toBase64(f) })),
      );
      apply(await api.s7Import(files));
      setError(null);
    } catch (e) {
      setError(describeError(e));
    } finally {
      setBusy(false);
    }
  }

  async function saveNumber(name: string) {
    const text = (numbers[name] ?? "").trim();
    const number = text === "" ? null : Number(text);
    if (number !== null && (!Number.isInteger(number) || number < 1 || number > 65535)) {
      return setError(`Número de DB no válido: ${text}`);
    }
    try {
      apply(await api.s7BlockNumber(name, number));
      setError(null);
      if (report) void runCheck();
    } catch (e) {
      setError(describeError(e));
    }
  }

  async function clear(source?: string) {
    try {
      apply(await api.s7Clear(source));
      setSelected(null);
    } catch (e) {
      setError(describeError(e));
    }
  }

  function toggle(key: string) {
    const next = new Set(open);
    if (next.has(key)) next.delete(key);
    else next.add(key);
    setOpen(next);
  }

  // filas visibles: árbol plegable, o lista plana de coincidencias si hay filtro
  const rows: { node: TreeNode; depth: number }[] = [];
  const needle = filter.trim().toLowerCase();
  let truncated = false;
  if (needle) {
    for (const s of data?.symbols ?? []) {
      if (`${s.name} ${s.address} ${s.comment ?? ""}`.toLowerCase().includes(needle)) {
        if (rows.length >= MAX_FILTERED) {
          truncated = true;
          break;
        }
        rows.push({ node: { key: `${s.name}\u0001${s.source}`, label: s.name, children: [], symbol: s }, depth: 0 });
      }
    }
  } else {
    const walk = (nodes: TreeNode[], depth: number) => {
      for (const node of nodes) {
        rows.push({ node, depth });
        if (!node.symbol && open.has(node.key)) walk(node.children, depth + 1);
      }
    };
    walk(tree, 0);
  }

  const candidates = selected
    ? signals.filter((s) => (s.data_type === "bool") === selected.plc_types.includes("BOOL") && selected.plc_types.length > 0)
    : [];
  const linkedTo = selected?.linkable
    ? (view?.mapping.mappings ?? []).filter(
        (m) =>
          m.transport === "s7" &&
          m.area === selected.area &&
          (m.area !== "DB" || m.db_number === selected.db_number) &&
          m.byte_offset === selected.byte_offset &&
          (selected.bit_offset === null || m.bit_offset === selected.bit_offset),
      )
    : [];

  async function link() {
    const signal = signals.find((s) => s.id === signalId);
    if (!selected || !signal) return;
    const built = linkedMapping(signal, byId.get(signal.id), selected);
    if (typeof built === "string") return setLinkMsg({ kind: "err", text: built });
    try {
      await api.saveMapping(built);
      await reloadMapping();
      setLinkMsg({ kind: "okmsg", text: `${signal.id} → ${selected.address} (${built.plc_type}). Guardado en el mapping.` });
      if (report) void runCheck();
    } catch (e) {
      setLinkMsg({ kind: "err", text: `${describeError(e)}. Si falta el escalado u otro dato, termínalo en Mapping PLC.` });
    }
  }

  const bad = (report?.items ?? []).filter((c) => c.status !== "ok").length;

  return (
    <div className="page">
      <section className="main">
        <div className="detail-title">Explorador S7</div>
        <p className="hint" style={{ margin: "4px 12px" }}>
          S7comm no permite leer los nombres de las variables del PLC: importa lo exportado de TIA Portal (tabla de
          variables en .xlsx o fuente de las DB en .db/.udt), elige una variable y enlázala con una señal. «Comprobar
          mapping» cruza cada dirección S7 con lo importado y, si hay conexión S7 configurada, la lee del PLC.
        </p>
        {error && <Message kind="err">{error}</Message>}
        <div className="cols">
          <div className="card" style={{ gridColumn: "1 / -1" }}>
            <h4>
              Importado de TIA Portal{data ? ` · ${data.symbols.length} variables` : ""}
              <span style={{ float: "right", display: "flex", gap: 6 }}>
                <label className={`btn primary${busy ? " disabled" : ""}`}>
                  {busy ? "Importando…" : "Importar ficheros…"}
                  <input
                    type="file"
                    multiple
                    accept=".xlsx,.csv,.txt,.db,.udt,.scl"
                    style={{ display: "none" }}
                    disabled={busy}
                    onChange={(e) => { void importFiles(e.target.files); e.target.value = ""; }}
                  />
                </label>
                <button className="btn" disabled={!data?.sources.length} onClick={() => void clear()}>
                  Borrar todo
                </button>
              </span>
            </h4>
            {(data?.warnings ?? []).map((w) => (
              <Message key={w} kind="warnmsg">{w}</Message>
            ))}
            <div className="grid-wrap">
              <table className="grid">
                <thead>
                  <tr><th>DB</th><th>Número</th><th>Acceso</th><th>Variables</th><th>Fichero</th></tr>
                </thead>
                <tbody>
                  {(data?.blocks ?? []).map((b) => (
                    <tr key={b.name}>
                      <td className="mono">{b.name}</td>
                      <td>
                        <input
                          className="mono"
                          style={{ width: 80 }}
                          inputMode="numeric"
                          placeholder="DB nº"
                          value={numbers[b.name] ?? (b.number === null ? "" : String(b.number))}
                          onChange={(e) => setNumbers({ ...numbers, [b.name]: e.target.value })}
                          onBlur={() => { if (numbers[b.name] !== undefined) void saveNumber(b.name); }}
                          onKeyDown={(e) => { if (e.key === "Enter") void saveNumber(b.name); }}
                        />
                        {b.number === null && !b.optimized && <span className="hint err-text"> falta</span>}
                      </td>
                      <td className="c">
                        <span className={`chip ${b.optimized ? "bad" : "ok"}`}>{b.optimized ? "Optimizado" : "Estándar"}</span>
                      </td>
                      <td className="c">{b.symbols}</td>
                      <td className="mono">{b.source}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {data && data.blocks.length === 0 && (
                <Empty>Sin DB importadas. En TIA Portal: clic derecho en las DB → «Generar fuente a partir de bloques».</Empty>
              )}
            </div>
            {(data?.sources.length ?? 0) > 0 && (
              <p className="hint" style={{ margin: "6px 10px" }}>
                Ficheros:{" "}
                {data?.sources.map((s) => (
                  <span key={s} style={{ marginRight: 10 }}>
                    <span className="mono">{s}</span>{" "}
                    <button className="btn" title="Quitar lo importado de este fichero" onClick={() => void clear(s)}>✕</button>
                  </span>
                ))}
              </p>
            )}
          </div>
          <div className="card">
            <h4>
              Variables
              <input
                style={{ float: "right", minWidth: 200 }}
                placeholder="Buscar nombre, dirección o comentario"
                value={filter}
                onChange={(e) => setFilter(e.target.value)}
              />
            </h4>
            <div className="grid-wrap">
              <table className="grid">
                <thead>
                  <tr><th>Variable</th><th>Tipo</th><th>Dirección</th><th>Comentario</th></tr>
                </thead>
                <tbody>
                  {rows.map(({ node, depth }) => {
                    const s = node.symbol;
                    const block = !s && depth === 0 ? blocks.get(node.label) : undefined;
                    return (
                      <tr
                        key={`${depth}:${node.key}`}
                        className={`tree-row click${s && selected === s ? " sel" : ""}`}
                        onClick={() => { if (s) { setSelected(s); setLinkMsg(null); } else toggle(node.key); }}
                        title={s?.reason ?? undefined}
                      >
                        <td style={{ paddingLeft: 4 + depth * 16 }}>
                          <span className="tree-tog">{s ? "" : open.has(node.key) ? "▾" : "▸"}</span>
                          <span className={s && !s.linkable ? "hint" : ""}>{needle ? s?.name : node.label}</span>
                        </td>
                        <td className="c">{s?.data_type ?? (block ? (block.number ? `DB${block.number}` : "DB ?") : "")}</td>
                        <td className="mono">{s?.address ?? (block?.optimized ? "optimizada" : "")}</td>
                        <td>{s?.comment ?? ""}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
              {truncated && <Empty>Se muestran las primeras {MAX_FILTERED} coincidencias: afina la búsqueda.</Empty>}
              {data && data.symbols.length === 0 && <Empty>Importa una tabla de variables o la fuente de tus DB.</Empty>}
            </div>
          </div>
          <div className="card">
            <h4>Enlazar con una señal</h4>
            <div className="link-panel">
              {!selected && <p className="hint">Elige una variable del árbol.</p>}
              {selected && (
                <>
                  <Filter label="Variable"><input readOnly className="mono" value={selected.name} /></Filter>
                  <Filter label="Dirección"><input readOnly className="mono" value={selected.address || "—"} /></Filter>
                  <Filter label="Tipo">
                    <input
                      readOnly
                      value={`${selected.data_type} → ${selected.plc_types.join(" / ") || "sin tipo de PLC equivalente"}`}
                    />
                  </Filter>
                  {linkedTo.length > 0 && <p className="hint">Ya enlazada con: {linkedTo.map((m) => m.signal_id).join(", ")}</p>}
                  {!selected.linkable && <p className="hint err-text">{selected.reason}</p>}
                  {selected.linkable && (
                    <>
                      <Filter label="Señal">
                        <select value={signalId} onChange={(e) => { setSignalId(e.target.value); setLinkMsg(null); }}>
                          <option value="">— elige una señal —</option>
                          {candidates.map((s) => {
                            const m = byId.get(s.id);
                            const where = m ? ` · ahora: ${s7Address(m)}` : " · sin mapping";
                            return (
                              <option key={s.id} value={s.id}>
                                {s.id} ({s.direction === "command" ? "PLC → gemelo" : "gemelo → PLC"}){where}
                              </option>
                            );
                          })}
                        </select>
                      </Filter>
                      <div className="tab-actions" style={{ justifyContent: "flex-start" }}>
                        <button className="btn primary" disabled={!signalId} onClick={() => void link()}>
                          Enlazar
                        </button>
                      </div>
                    </>
                  )}
                  {linkMsg && <Message kind={linkMsg.kind}>{linkMsg.text}</Message>}
                </>
              )}
            </div>
          </div>
          <div className="card" style={{ gridColumn: "1 / -1" }}>
            <h4>
              Direcciones S7 del mapping
              {report ? ` · ${report.items.length} señales, ${bad} con problemas · ${PLC_TEXT[report.plc]}` : ""}
              {server && <span className="hint"> {server}</span>}{" "}
              <button className="btn" style={{ float: "right" }} disabled={checking} onClick={() => void runCheck()}>
                {checking ? "Comprobando…" : "Comprobar mapping"}
              </button>
            </h4>
            {checkError && <Message kind="err">{checkError}</Message>}
            {report?.plc_message && <Message kind="warnmsg">{report.plc_message}</Message>}
            <div className="grid-wrap">
              <table className="grid">
                <thead>
                  <tr><th>Señal</th><th>Dirección</th><th>Tipo PLC</th><th>Variable importada</th><th>Valor</th><th>Estado</th><th>Detalle</th></tr>
                </thead>
                <tbody>
                  {(report?.items ?? []).map((c) => (
                    <tr key={c.signal_id}>
                      <td className="mono">{c.signal_id}{c.enabled ? "" : " (deshabilitada)"}</td>
                      <td className="mono">{c.address}</td>
                      <td className="c">{c.plc_type}</td>
                      <td className="mono">{c.symbol ? `${c.symbol} (${c.symbol_type})` : ""}</td>
                      <td className="mono">{c.read ? show(c.value) : ""}</td>
                      <td className="c">
                        <span className={`chip ${c.status === "ok" ? "ok" : c.status === "not_in_import" ? "warn" : "bad"}`}>
                          {STATUS_TEXT[c.status]}
                        </span>
                      </td>
                      <td>{c.status === "ok" && !c.message.startsWith("Leído") ? "" : c.message}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {report === null && <Empty>Pulsa «Comprobar mapping» para revisar las direcciones S7.</Empty>}
              {report?.items.length === 0 && <Empty>No hay señales con transporte S7comm en el mapping.</Empty>}
            </div>
          </div>
        </div>
      </section>
    </div>
  );
}
