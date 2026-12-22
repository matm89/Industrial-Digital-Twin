import { useCallback, useEffect, useMemo, useState, type MouseEvent } from "react";
import { api, describeError } from "../api";
import { AnalogInputDetail, type AnalogTab } from "../AnalogInputDetail";
import { DigitalInputDetail } from "../DigitalInputDetail";
import { DuplicateDialog } from "../DuplicateDialog";
import { ParamsEditor } from "../ParamsEditor";
import { SensorDialog } from "../SensorDialog";
import { HelpButton } from "../help";
import { EQUIPMENT_GUIDE } from "./Guides";
import { EquipmentImportDialog } from "./EquipmentImport";
import { fieldsOf, loadSchemas, schemaByKind, type Schemas } from "../schema";
import { UnitInput } from "../UnitInput";
import { formatIn, preferredUnit, quantityOfKey, QUANTITIES } from "../units";
import { optionLabel } from "../labels";
import { Empty, Filter, HeadField, Message, Modal, SearchIcon, StateIcon, Tabs } from "../components";
import type {
  Component,
  ComponentType,
  Issue,
  Json,
  Plant,
  Signal,
  Template,
} from "../types";

const FLUIDS: Record<string, string> = { water: "Agua", h2: "Hidrógeno (H2)", air: "Aire" };
// Las entradas de planta (sin equipo medido: valor o estado propio que lee el PLC)
// son componentes en sí y se listan junto a los equipos.
const AI_KIND = "analog_input";
const AI_LABEL = "Entrada analógica";
const aiKey = (id: string) => `ai:${id}`;
const DI_KIND = "digital_input";
const DI_LABEL = "Entrada digital";
const diKey = (id: string) => `di:${id}`;
type Row = { key: string; id: string; name: string; kind: string; typeLabel: string };
type DeleteTarget = { key: string; id: string; name: string; remove: () => Promise<unknown> };
type DetailTab = "signals" | "params" | "sensors" | "connections";
type State = "ok" | "warn" | "bad";

function fluidOf(c: Component): string {
  if (c.kind === "water_tank") return FLUIDS.water;
  const raw = (c.gas ?? c.fluid ?? c.fluid_type) as string | undefined;
  return raw ? (FLUIDS[raw] ?? raw) : "—";
}

function stateOf(id: string, issues: Issue[]): State {
  const own = issues.filter((i) => i.path.split(".").includes(id));
  if (own.some((i) => i.severity === "error")) return "bad";
  return own.length > 0 ? "warn" : "ok";
}

/** Parámetro con su unidad preferida (el valor SI va en el tooltip del navegador). */
function showParam(key: string, value: Json | undefined) {
  const q = quantityOfKey(key);
  if (!q || typeof value !== "number") return show(value);
  const u = preferredUnit(q);
  return <span title={`${value} ${q.units[0].label}`}>{formatIn(u, value)} {u.label}</span>;
}

function show(value: Json | undefined): string {
  if (value === undefined || value === null) return "—";
  return typeof value === "object" ? JSON.stringify(value) : String(value);
}

export function EquipmentPage() {
  const [plant, setPlant] = useState<Plant | null>(null);
  const [types, setTypes] = useState<ComponentType[]>([]);
  const [signals, setSignals] = useState<Signal[]>([]);
  const [issues, setIssues] = useState<Issue[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [fType, setFType] = useState("");
  const [fName, setFName] = useState("");
  const [fId, setFId] = useState("");
  const [fState, setFState] = useState("");
  const [applied, setApplied] = useState({ type: "", name: "", id: "", state: "" });
  const [adding, setAdding] = useState(false);
  const [importing, setImporting] = useState(false);
  // Selección de la lista (Ctrl/Mayús + clic añaden filas); `selected` es la fila cuya ficha se ve.
  const [picked, setPicked] = useState<string[]>([]);
  const [deleting, setDeleting] = useState(false);
  const [duplicating, setDuplicating] = useState(false);
  const [tab, setTab] = useState<DetailTab>("signals");
  const [aiTab, setAiTab] = useState<AnalogTab>("params");
  const [schemas, setSchemas] = useState<Schemas | null>(null);

  const reload = useCallback(async () => {
    try {
      const [p, t, s, v] = await Promise.all([
        api.plant(),
        api.componentTypes(),
        api.signals(),
        api.validation(),
      ]);
      setPlant(p);
      setTypes(t);
      setSignals(s);
      setIssues(v.issues);
      setError(null);
    } catch (e) {
      setError(describeError(e));
    }
  }, []);

  useEffect(() => {
    void reload();
    api.schemas().then(setSchemas).catch((e) => setError(describeError(e)));
  }, [reload]);

  const label = useCallback(
    (kind: string) => types.find((t) => t.kind === kind)?.label ?? kind,
    [types],
  );

  const rows = useMemo((): Row[] => {
    if (!plant) return [];
    const all: Row[] = [
      ...plant.components.map((c) => ({ key: c.id, id: c.id, name: c.name, kind: c.kind, typeLabel: label(c.kind) })),
      ...plant.sensors.filter((s) => !s.target).map((s) => ({
        key: aiKey(s.id), id: s.id, name: s.name, kind: AI_KIND,
        typeLabel: `${AI_LABEL} · ${optionLabel("kind", s.kind)}`,
      })),
      ...plant.digital_sensors.filter((s) => !s.target).map((s) => ({
        key: diKey(s.id), id: s.id, name: s.name, kind: DI_KIND,
        typeLabel: `${DI_LABEL} · ${optionLabel("kind", s.kind)}`,
      })),
    ];
    return all.filter(
      (r) =>
        (!applied.type || r.kind === applied.type) &&
        (!applied.name || r.name.toLowerCase().includes(applied.name.toLowerCase())) &&
        (!applied.id || r.id.toLowerCase().includes(applied.id.toLowerCase())) &&
        (!applied.state || stateOf(r.id, issues) === applied.state),
    );
  }, [plant, applied, issues, label]);

  const current = plant?.components.find((c) => c.id === selected) ?? null;
  const currentAi = selected?.startsWith("ai:") ? plant?.sensors.find((s) => aiKey(s.id) === selected) ?? null : null;
  const currentDi = selected?.startsWith("di:") ? plant?.digital_sensors.find((s) => diKey(s.id) === selected) ?? null : null;

  function search() {
    setApplied({ type: fType, name: fName, id: fId, state: fState });
    setPicked([]); // que Supr no alcance a filas que el filtro ha ocultado
  }

  function selectOnly(key: string | null) {
    setSelected(key);
    setPicked(key === null ? [] : [key]);
  }

  function clickRow(key: string, e: MouseEvent) {
    if (e.shiftKey && selected) {
      const from = rows.findIndex((r) => r.key === selected);
      const to = rows.findIndex((r) => r.key === key);
      if (from >= 0) {
        setPicked(rows.slice(Math.min(from, to), Math.max(from, to) + 1).map((r) => r.key));
        return; // la ficha (y el ancla del rango) no cambian
      }
    }
    if (e.ctrlKey || e.metaKey) {
      const next = picked.includes(key) ? picked.filter((k) => k !== key) : [...picked, key];
      setPicked(next);
      setSelected(next.includes(key) ? key : (next[next.length - 1] ?? null));
      return;
    }
    selectOnly(key);
  }

  // Sin selección en la lista (p. ej. tras filtrar) se elimina el equipo de la ficha abierta.
  const targetKeys = picked.length > 0 ? picked : selected ? [selected] : [];
  const targets: DeleteTarget[] = targetKeys.flatMap((key): DeleteTarget[] => {
    const component = plant?.components.find((c) => c.id === key);
    if (component) return [{ key, id: component.id, name: component.name, remove: () => api.deleteComponent(component.id) }];
    const input = plant?.sensors.find((s) => !s.target && aiKey(s.id) === key);
    if (input) return [{ key, id: input.id, name: input.name, remove: () => removeInput(input.id, false) }];
    const digital = plant?.digital_sensors.find((s) => !s.target && diKey(s.id) === key);
    return digital ? [{ key, id: digital.id, name: digital.name, remove: () => removeInput(digital.id, true) }] : [];
  });
  const canDelete = targets.length > 0;
  // Se duplica de uno en uno: cada copia necesita su propio id.
  const source = targets.length === 1 ? targets[0] : null;

  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if (e.key !== "Delete" || e.repeat || e.ctrlKey || e.shiftKey || e.altKey || e.metaKey) return;
      // Escribiendo en un campo o con un diálogo abierto, Supr no borra equipos.
      const el = e.target instanceof HTMLElement ? e.target : null;
      if (el?.isContentEditable || el?.closest("input, textarea, select")) return;
      if (!canDelete || document.querySelector(".overlay")) return;
      e.preventDefault();
      setDeleting(true);
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [canDelete]);

  return (
    <div className="page">
      <aside className="side">
        <div className="panel-title">
          Lista de equipos
          <span className="title-actions">
            <button className="btn" title="Importar equipos desde un listado de equipos o un P&ID" onClick={() => setImporting(true)}>
              Importar…
            </button>
            <button className="icon-btn" title="Añadir equipo desde plantilla" onClick={() => setAdding(true)}>
              +
            </button>
          </span>
        </div>
        <div className="filters">
          <Filter label="Tipo">
            <select value={fType} onChange={(e) => setFType(e.target.value)}>
              <option value="" />
              {types.map((t) => (
                <option key={t.kind} value={t.kind}>{t.label}</option>
              ))}
              <option value={AI_KIND}>{AI_LABEL}</option>
              <option value={DI_KIND}>{DI_LABEL}</option>
            </select>
          </Filter>
          <Filter label="Nombre">
            <input value={fName} onChange={(e) => setFName(e.target.value)} onKeyDown={(e) => e.key === "Enter" && search()} />
          </Filter>
          <Filter label="ID">
            <input value={fId} onChange={(e) => setFId(e.target.value)} onKeyDown={(e) => e.key === "Enter" && search()} />
          </Filter>
          <Filter label="Estado">
            <select value={fState} onChange={(e) => setFState(e.target.value)}>
              <option value="">Todos</option>
              <option value="ok">Sin problemas</option>
              <option value="warn">Con avisos</option>
              <option value="bad">Con errores</option>
            </select>
          </Filter>
          <div className="btn-row">
            <button className="btn" onClick={search}><SearchIcon /> Buscar</button>
          </div>
        </div>
        <div className="grid-wrap">
          <table className="grid">
            <thead>
              <tr><th className="num" /><th>Nombre</th><th>ID</th><th>Tipo</th></tr>
            </thead>
            <tbody>
              {rows.map((r, i) => (
                <tr
                  key={r.key}
                  className={`click${r.key === selected || picked.includes(r.key) ? " sel" : ""}`}
                  onMouseDown={(e) => { if (e.shiftKey) e.preventDefault(); /* no seleccionar texto */ }}
                  onClick={(e) => clickRow(r.key, e)}
                >
                  <td className="num">{i + 1}</td>
                  <td>{r.name}</td>
                  <td className="mono">{r.id}</td>
                  <td>{r.typeLabel}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {plant && rows.length === 0 && <Empty>Sin equipos. Usa «+» para añadir uno o «ⓘ Cómo configurar» para ver los pasos.</Empty>}
        </div>
      </aside>

      <section className="main">
        <div className="detail-title">
          {currentAi ? AI_LABEL : currentDi ? DI_LABEL : "Equipo"}
          <span className="title-actions">
            <HelpButton title="Cómo configurar los equipos" topics={EQUIPMENT_GUIDE} initial="pasos" />
            {source && (
              <button
                className="btn"
                title="Crear un equipo parecido con la misma configuración y otro ID"
                onClick={() => setDuplicating(true)}
              >
                Duplicar…
              </button>
            )}
            {canDelete && (
              <button
                className="btn danger"
                title="Eliminar lo seleccionado en la lista (tecla Supr). Ctrl o Mayús + clic seleccionan varios."
                onClick={() => setDeleting(true)}
              >
                {targets.length > 1 ? `Eliminar (${targets.length})` : "Eliminar"}
              </button>
            )}
          </span>
        </div>
        {error && <Message kind="err">{error}</Message>}
        {currentAi && plant ? (
          <AnalogInputDetail
            sensorId={currentAi.id}
            plant={plant}
            signals={signals}
            issues={issues}
            schemas={schemas}
            tab={aiTab}
            setTab={setAiTab}
            onChanged={reload}
          />
        ) : currentDi && plant ? (
          <DigitalInputDetail
            key={currentDi.id}
            sensorId={currentDi.id}
            plant={plant}
            signals={signals}
            issues={issues}
            schemas={schemas}
            tab={aiTab}
            setTab={setAiTab}
            onChanged={reload}
          />
        ) : current && plant ? (
          <Detail
            component={current}
            plant={plant}
            signals={signals}
            issues={issues}
            label={label}
            types={types}
            tab={tab}
            setTab={setTab}
            onChanged={reload}
          />
        ) : (
          <Empty>Selecciona un equipo de la lista.</Empty>
        )}
      </section>

      {importing && <EquipmentImportDialog onClose={() => setImporting(false)} onDone={reload} />}
      {adding && (
        <AddDialog
          onClose={() => setAdding(false)}
          onDone={async (id, input) => {
            setAdding(false);
            await reload();
            if (input) setAiTab("params");
            selectOnly(input === "analog" ? aiKey(id) : input === "digital" ? diKey(id) : id);
          }}
        />
      )}
      {duplicating && source && plant && (
        <DuplicateDialog
          source={source}
          plant={plant}
          onClose={() => setDuplicating(false)}
          onDone={async (id) => {
            setDuplicating(false);
            await reload();
            const prefix = /^(ai|di):/.exec(source.key)?.[0] ?? "";
            selectOnly(prefix + id);
          }}
        />
      )}
      {deleting && canDelete && (
        <DeleteDialog
          targets={targets}
          onClose={() => setDeleting(false)}
          onDone={async (failed) => {
            setDeleting(false);
            await reload();
            setPicked(failed.map((f) => f.key));
            setSelected(failed[0]?.key ?? null);
            if (failed.length > 0) setError(`No se ha podido eliminar: ${failed.map((f) => `${f.id} (${f.reason})`).join("; ")}`);
          }}
        />
      )}
    </div>
  );
}

/** Quita la entrada de planta y su mapping al PLC. */
async function removeInput(id: string, digital: boolean) {
  const view = await api.mapping();
  if (view.mapping.mappings.some((m) => m.signal_id === id)) await api.deleteMapping(id);
  await api.deleteSensor(digital, id);
}

function DeleteDialog(props: {
  targets: DeleteTarget[];
  onClose: () => void;
  /** Equipos que el servidor no ha dejado eliminar, con el motivo. */
  onDone: (failed: { key: string; id: string; reason: string }[]) => void | Promise<void>;
}) {
  const { targets, onClose } = props;
  const [busy, setBusy] = useState(false);
  const many = targets.length > 1;

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape" && !busy) onClose(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [busy, onClose]);

  async function submit() {
    setBusy(true);
    const failed: { key: string; id: string; reason: string }[] = [];
    for (const t of targets) {
      try {
        await t.remove();
      } catch (e) {
        failed.push({ key: t.key, id: t.id, reason: describeError(e) });
      }
    }
    await props.onDone(failed);
  }

  return (
    <Modal
      title={many ? `Eliminar ${targets.length} equipos` : "Eliminar equipo"}
      onClose={() => { if (!busy) onClose(); }}
      footer={
        <>
          <button className="btn" disabled={busy} onClick={onClose}>Cancelar</button>
          <button className="btn danger" autoFocus disabled={busy} onClick={() => void submit()}>
            {busy ? "Eliminando…" : "Eliminar"}
          </button>
        </>
      }
    >
      {many ? "¿Eliminar estos equipos?" : "¿Eliminar este equipo?"}
      <ul style={{ maxHeight: 240, overflowY: "auto" }}>
        {targets.map((t) => <li key={t.key}><b>{t.name}</b> (<span className="mono">{t.id}</span>)</li>)}
      </ul>
      <p className="hint">
        Los equipos con conexiones o sensores no se eliminan: quítaselos antes. Las entradas analógicas y digitales
        pierden también su mapping al PLC.
      </p>
    </Modal>
  );
}

function Detail(props: {
  component: Component;
  plant: Plant;
  signals: Signal[];
  issues: Issue[];
  label: (kind: string) => string;
  types: ComponentType[];
  tab: DetailTab;
  setTab: (t: DetailTab) => void;
  onChanged: () => void | Promise<void>;
}) {
  const { component: c, plant, signals, issues } = props;
  const [filter, setFilter] = useState("");
  const [linking, setLinking] = useState(false);
  const [linkError, setLinkError] = useState<string | null>(null);
  const [editing, setEditing] = useState(false);
  const [schemas, setSchemas] = useState<Schemas | null>(null);
  const [schemaError, setSchemaError] = useState<string | null>(null);
  const [sensorDialog, setSensorDialog] = useState<
    { digital: boolean; sensor: Record<string, Json | undefined> } | "new" | null
  >(null);
  useEffect(() => setEditing(false), [c.id]);
  useEffect(() => {
    api.schemas().then(setSchemas).catch((e) => setSchemaError(describeError(e)));
  }, []);
  const state = stateOf(c.id, issues);
  const ports = props.types.find((t) => t.kind === c.kind)?.ports ?? [];
  const mine = signals.filter((s) => s.owner_id === c.id || s.id.startsWith(`${c.id}.`));
  const sensors = [
    ...plant.sensors.filter((s) => s.target === c.id).map((s) => ({
      ...s, setpoint: null as number | null, digital: false, detail: optionLabel("signal", s.signal),
    })),
    ...plant.digital_sensors.filter((s) => s.target === c.id).map((s) => ({
      ...s, range_min: NaN, range_max: NaN, setpoint: s.setpoint ?? null, digital: true,
      detail: [s.contact ?? "", s.fault !== "none" ? optionLabel("fault", s.fault) : ""].filter(Boolean).join(" · "),
    })),
  ];
  const conns = plant.connections.filter(
    (k) => k.source.split(".")[0] === c.id || k.target.split(".")[0] === c.id,
  );
  const own = issues.filter((i) => i.path.split(".").includes(c.id));
  const params = Object.entries(c).filter(([k]) => !["kind", "id", "name"].includes(k));
  const q = filter.toLowerCase();

  return (
    <>
      <div className="head-grid">
        <HeadField label="Nombre">{c.name}</HeadField>
        <HeadField label="Tipo"><span title={props.types.find((t) => t.kind === c.kind)?.summary}>{props.label(c.kind)}</span></HeadField>
        <HeadField label="Fluido">{c.kind === "motor" ? "—" : fluidOf(c)}</HeadField>
        <HeadField label="Puertos">{ports.length ? ports.join(", ") : "Sin puertos de fluido"}</HeadField>
        <HeadField label="Estado"><StateIcon state={state} /></HeadField>
        <HeadField label="ID"><span className="mono">{c.id}</span></HeadField>
        <HeadField label="Señales">{mine.length}</HeadField>
        <HeadField label="Sensores">{sensors.length}</HeadField>
        <HeadField label="Conexiones">{conns.length}</HeadField>
      </div>
      {own.map((i, n) => (
        <Message key={n} kind={i.severity === "error" ? "err" : "warnmsg"}>{i.message}</Message>
      ))}
      <Tabs
        tabs={[
          { id: "signals", label: "Señales" },
          { id: "params", label: "Parámetros" },
          { id: "sensors", label: "Sensores" },
          { id: "connections", label: "Conexiones" },
        ]}
        active={props.tab}
        onChange={props.setTab}
      />
      <div className="tab-body">
        {props.tab === "signals" && (
          <>
            <div className="toolbar">
              <Filter label="Señal">
                <input value={filter} onChange={(e) => setFilter(e.target.value)} />
              </Filter>
              <button className="btn" onClick={() => undefined}><SearchIcon /> Buscar</button>
            </div>
            <div className="grid-wrap">
              <table className="grid">
                <thead>
                  <tr><th className="num" /><th>Señal</th><th>Sentido</th><th>Tipo</th><th>Unidad</th><th>Descripción</th></tr>
                </thead>
                <tbody>
                  {mine.filter((s) => s.id.toLowerCase().includes(q)).map((s, i) => (
                    <tr key={s.id}>
                      <td className="num">{i + 1}</td>
                      <td className="mono">{s.id}</td>
                      <td className="c">
                        <span className={`chip ${s.direction === "command" ? "cmd" : "fb"}`}>
                          {s.direction === "command" ? "PLC → gemelo" : "gemelo → PLC"}
                        </span>
                      </td>
                      <td className="c">{s.data_type === "bool" ? "BOOL" : "REAL"}</td>
                      <td className="c">{s.unit ?? ""}</td>
                      <td>{s.description}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {mine.length === 0 && <Empty>Este equipo no expone señales.</Empty>}
            </div>
          </>
        )}
        {props.tab === "params" && (
          <>
            {schemaError && <Message kind="err">{schemaError}</Message>}
            {editing && schemas ? (
              <ParamsEditor
                component={c}
                schemas={schemas}
                onCancel={() => setEditing(false)}
                onSaved={async () => {
                  setEditing(false);
                  await props.onChanged();
                }}
              />
            ) : (
              <>
                <div className="tab-actions">
                  <button className="btn" disabled={!schemas} onClick={() => setEditing(true)}>Editar parámetros</button>
                </div>
                <div className="grid-wrap">
                  <table className="grid">
                    <thead><tr><th className="num" /><th>Parámetro</th><th>Valor</th></tr></thead>
                    <tbody>
                      {params.map(([k, v], i) => (
                        <tr key={k}><td className="num">{i + 1}</td><td className="mono">{k}</td><td>{showParam(k, v)}</td></tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </>
            )}
          </>
        )}
        {props.tab === "sensors" && (
          <>
            <div className="tab-actions">
              <button className="btn" disabled={!schemas} onClick={() => setSensorDialog("new")}>+ Nuevo sensor</button>
            </div>
            <p className="hint" style={{ margin: "0 10px 6px" }}>
              Sensores del equipo: miden su proceso simulado. Las entradas analógicas y digitales de planta (valor
              o estado propio que lee el PLC) se crean con «+» en la lista de equipos.
            </p>
            <div className="grid-wrap">
              <table className="grid">
                <thead><tr><th className="num" /><th>ID</th><th>Nombre</th><th>Tipo</th><th>Escala / umbral</th><th>Modo</th><th>Fallo de línea</th></tr></thead>
                <tbody>
                  {sensors.map((s, i) => (
                    <tr
                      key={s.id}
                      className="click"
                      onClick={() => {
                        const full = (s.digital ? plant.digital_sensors : plant.sensors).find((x) => x.id === s.id);
                        if (full) setSensorDialog({ digital: s.digital, sensor: full as unknown as Record<string, Json | undefined> });
                      }}
                    >
                      <td className="num">{i + 1}</td>
                      <td className="mono">{s.id}</td>
                      <td>{s.name}</td>
                      <td className="c" title={s.kind}>{optionLabel("kind", s.kind)}</td>
                      <td className="c">
                        {s.digital ? (s.setpoint === null ? "—" : `umbral ${s.setpoint}`) : `${s.range_min} … ${s.range_max}`}
                        {s.detail && <div className="hint">{s.detail}</div>}
                      </td>
                      <td className="c">{s.mode}</td>
                      <td className="c">{s.line_fault}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {sensors.length === 0 && <Empty>Sin sensores asociados.</Empty>}
            </div>
            {sensorDialog && schemas && (
              <SensorDialog
                component={c}
                schemas={schemas}
                existing={sensorDialog === "new" ? undefined : sensorDialog}
                onClose={() => setSensorDialog(null)}
                onDone={async () => {
                  setSensorDialog(null);
                  await props.onChanged();
                }}
              />
            )}
          </>
        )}
        {props.tab === "connections" && (
          <>
            <div className="toolbar">
              <button className="btn" onClick={() => setLinking(true)} disabled={ports.length === 0}>
                + Nueva conexión
              </button>
              {ports.length === 0 && <span className="info">Este equipo no tiene puertos de fluido.</span>}
            </div>
            {linkError && <Message kind="err">{linkError}</Message>}
            <div className="grid-wrap">
              <table className="grid">
                <thead><tr><th className="num" /><th>ID</th><th>Origen</th><th>Destino</th><th /></tr></thead>
                <tbody>
                  {conns.map((k, i) => (
                    <tr key={k.id}>
                      <td className="num">{i + 1}</td>
                      <td className="mono">{k.id}</td>
                      <td className="mono">{k.source}</td>
                      <td className="mono">{k.target}</td>
                      <td className="c">
                        <button
                          className="icon-del"
                          title="Eliminar conexión"
                          onClick={async () => {
                            try {
                              await api.deleteConnection(k.id);
                              setLinkError(null);
                              await props.onChanged();
                            } catch (e) {
                              setLinkError(describeError(e));
                            }
                          }}
                        >
                          ✖
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {conns.length === 0 && <Empty>Sin conexiones.</Empty>}
            </div>
          </>
        )}
      </div>
      {linking && (
        <ConnectionDialog
          component={c}
          plant={plant}
          types={props.types}
          onClose={() => setLinking(false)}
          onDone={async () => {
            setLinking(false);
            setLinkError(null);
            await props.onChanged();
          }}
        />
      )}
    </>
  );
}

function ConnectionDialog(props: {
  component: Component;
  plant: Plant;
  types: ComponentType[];
  onClose: () => void;
  onDone: () => void | Promise<void>;
}) {
  const portsOf = (id: string) =>
    props.types.find((t) => t.kind === props.plant.components.find((x) => x.id === id)?.kind)?.ports ?? [];
  const candidates = props.plant.components.filter(
    (x) => x.id !== props.component.id && portsOf(x.id).length > 0,
  );
  const mine = portsOf(props.component.id);
  const [outgoing, setOutgoing] = useState(true);
  const [other, setOther] = useState(candidates[0]?.id ?? "");
  const [myPort, setMyPort] = useState(outgoing ? "outlet" : "inlet");
  const [otherPort, setOtherPort] = useState("inlet");
  const taken = new Set(props.plant.connections.map((k) => k.id));
  let n = props.plant.connections.length + 1;
  while (taken.has(`k${n}`)) n += 1;
  const [id, setId] = useState(`k${n}`);
  const [error, setError] = useState<string | null>(null);

  function direction(next: boolean) {
    setOutgoing(next);
    setMyPort(next ? "outlet" : "inlet");
    setOtherPort(next ? "inlet" : "outlet");
  }

  async function submit() {
    const mineRef = `${props.component.id}.${myPort}`;
    const otherRef = `${other}.${otherPort}`;
    try {
      await api.addConnection({
        id: id.trim(),
        source: outgoing ? mineRef : otherRef,
        target: outgoing ? otherRef : mineRef,
      });
      await props.onDone();
    } catch (e) {
      setError(describeError(e));
    }
  }

  return (
    <Modal
      title={`Nueva conexión de ${props.component.name}`}
      onClose={props.onClose}
      footer={
        <>
          <button className="btn" onClick={props.onClose}>Cancelar</button>
          <button className="btn primary" disabled={!other || !id.trim()} onClick={() => void submit()}>
            Conectar
          </button>
        </>
      }
    >
      {error && <Message kind="err">{error}</Message>}
      <Filter label="Sentido">
        <select value={outgoing ? "out" : "in"} onChange={(e) => direction(e.target.value === "out")}>
          <option value="out">Sale de este equipo</option>
          <option value="in">Llega a este equipo</option>
        </select>
      </Filter>
      <Filter label="Puerto propio">
        <select value={myPort} onChange={(e) => setMyPort(e.target.value)}>
          {mine.map((p) => <option key={p}>{p}</option>)}
        </select>
      </Filter>
      <Filter label="Otro equipo">
        <select value={other} onChange={(e) => setOther(e.target.value)}>
          {candidates.map((x) => <option key={x.id} value={x.id}>{x.name} ({x.id})</option>)}
        </select>
      </Filter>
      <Filter label="Su puerto">
        <select value={otherPort} onChange={(e) => setOtherPort(e.target.value)}>
          {(other ? portsOf(other) : []).map((p) => <option key={p}>{p}</option>)}
        </select>
      </Filter>
      <Filter label="ID"><input value={id} onChange={(e) => setId(e.target.value)} /></Filter>
      <p className="hint">
        Una válvula o un compresor van entre dos depósitos. El servidor valida sentido, fluido y puertos
        ocupados.
      </p>
    </Modal>
  );
}

const AI_TEMPLATE = "__analog_input__";
const DI_TEMPLATE = "__digital_input__";

function AddDialog(props: {
  onClose: () => void;
  /** id creado y si es una entrada de planta (para abrir su ficha). */
  onDone: (id: string, input: "analog" | "digital" | null) => void | Promise<void>;
}) {
  const [templates, setTemplates] = useState<Template[]>([]);
  const [templateId, setTemplateId] = useState("");
  const [id, setId] = useState("");
  const [name, setName] = useState("");
  const [fluid, setFluid] = useState("");
  const [fluids, setFluids] = useState<string[]>([]);
  const [gases, setGases] = useState<string[]>([]);
  const [volume, setVolume] = useState("0.05"); // m³ (SI); se muestra en la unidad elegida
  const [error, setError] = useState<string | null>(null);
  const [aiKinds, setAiKinds] = useState<[string, string][]>([]);
  const [aiKind, setAiKind] = useState("");
  const [diKinds, setDiKinds] = useState<[string, string][]>([]);
  const [diKind, setDiKind] = useState("DI");

  useEffect(() => {
    api.sensorKinds()
      .then((k) => setAiKinds(Object.entries(k).filter(([, i]) => i.plant_input).map(([kind]) => [kind, optionLabel("kind", kind)])))
      .catch((e) => setError(describeError(e)));
    api.digitalSensorKinds()
      .then((k) => setDiKinds(Object.entries(k).filter(([, i]) => i.plant_input).map(([kind]) => [kind, optionLabel("kind", kind)])))
      .catch((e) => setError(describeError(e)));
    api.templates().then((t) => {
      setTemplates(t);
      if (t[0]) setTemplateId(t[0].id);
    }).catch((e) => setError(describeError(e)));
    loadSchemas()
      .then((sc) => {
        const f = fieldsOf(schemaByKind(sc, "valve"), sc).find((x) => x.key === "fluid");
        setFluids(f?.options ?? []);
        const g = fieldsOf(schemaByKind(sc, "gas_tank"), sc).find((x) => x.key === "gas"); // mismo enum en compresor
        setGases(g?.options ?? []);
      })
      .catch((e) => setError(describeError(e)));
  }, []);

  const chosen = templates.find((t) => t.id === templateId);
  // El fluido de una válvula y el gas/volumen de un depósito de gas son parámetros, no de la plantilla.
  const needsFluid = chosen?.kind === "valve";
  const needsGas = chosen?.kind === "gas_tank" || chosen?.kind === "compressor";
  const needsVolume = chosen?.kind === "gas_tank";
  const volumeOk = !needsVolume || (volume.trim() !== "" && Number.isFinite(Number(volume)) && Number(volume) > 0);
  const overrides: Record<string, Json> | undefined = needsFluid ? { fluid } : needsGas ? { gas: fluid, ...(needsVolume ? { volume_m3: Number(volume) } : {}) } : undefined;

  const isAi = templateId === AI_TEMPLATE;
  const isDi = templateId === DI_TEMPLATE;

  async function submit() {
    try {
      if (isAi) await api.addAnalogInput(id.trim(), aiKind, name.trim() || undefined);
      else if (isDi) await api.addDigitalInput(id.trim(), diKind, name.trim() || undefined);
      else await api.addFromTemplate(templateId, id.trim(), name.trim() || undefined, overrides);
      await props.onDone(id.trim(), isAi ? "analog" : isDi ? "digital" : null);
    } catch (e) {
      setError(describeError(e));
    }
  }

  return (
    <Modal
      title="Añadir equipo desde plantilla"
      onClose={props.onClose}
      footer={
        <>
          <button className="btn" onClick={props.onClose}>Cancelar</button>
          <button
            className="btn primary"
            disabled={!templateId || !id.trim() || (isAi ? !aiKind : ((needsFluid || needsGas) && !fluid) || !volumeOk)}
            onClick={() => void submit()}
          >
            Añadir
          </button>
        </>
      }
    >
      {error && <Message kind="err">{error}</Message>}
      <Filter label="Plantilla">
        <select value={templateId} onChange={(e) => { setTemplateId(e.target.value); setFluid(""); }}>
          {templates.map((t) => (
            <option key={t.id} value={t.id}>{t.name}</option>
          ))}
          <option value={AI_TEMPLATE}>{AI_LABEL}</option>
          <option value={DI_TEMPLATE}>{DI_LABEL}</option>
        </select>
      </Filter>
      {chosen && <p className="hint">{chosen.description}</p>}
      {isAi && (
        <p className="hint">
          Componente con su propio valor de proceso simulado que lee el PLC para su lógica. Se crea con la escala
          inicial del tipo elegido y un valor simulado; después ajustas sus parámetros en la ficha.
        </p>
      )}
      {isDi && (
        <p className="hint">
          Bit con su propio estado que lee el PLC para su lógica, sin medir ningún equipo. Se crea en reposo; después
          ajustas su estado inicial y su contacto (NA/NC) en la ficha.
        </p>
      )}
      {!isAi && (needsFluid || needsGas) && (
        <Filter label={needsGas ? "Gas" : "Fluido"}>
          <select value={fluid} onChange={(e) => setFluid(e.target.value)}>
            <option value="">— elige {needsGas ? "el gas" : "el fluido"} —</option>
            {(needsGas ? gases : fluids).map((o) => (
              <option key={o} value={o}>{optionLabel(needsGas ? "gas" : "fluid", o)}</option>
            ))}
          </select>
        </Filter>
      )}
      {needsVolume && (
        <Filter label="Volumen">
          <UnitInput value={volume} onChange={setVolume} quantity={QUANTITIES.volume} />
        </Filter>
      )}
      <Filter label="ID">
        <input value={id} onChange={(e) => setId(e.target.value)} placeholder={isAi ? "p. ej. 03-PT-201" : isDi ? "p. ej. 03-ZS-201" : "p. ej. 03-XV-101"} />
      </Filter>
      {isAi && (
        <Filter label="Tipo">
          <select value={aiKind} onChange={(e) => setAiKind(e.target.value)}>
            <option value="">— elige el tipo —</option>
            {aiKinds.map(([k, label]) => <option key={k} value={k}>{label}</option>)}
          </select>
        </Filter>
      )}
      {isDi && (
        <Filter label="Tipo">
          <select value={diKind} onChange={(e) => setDiKind(e.target.value)}>
            {diKinds.map(([k, label]) => <option key={k} value={k}>{label}</option>)}
          </select>
        </Filter>
      )}
      <Filter label="Nombre">
        <input value={name} onChange={(e) => setName(e.target.value)} placeholder="opcional" />
      </Filter>
      <p className="hint">El ID es estable (letras, números, «-» y «_», hasta 64 caracteres); no es un tag del PLC.</p>
    </Modal>
  );
}
