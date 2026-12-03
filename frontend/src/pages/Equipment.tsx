import { useCallback, useEffect, useMemo, useState } from "react";
import { api, describeError } from "../api";
import { AnalogInputDetail, type AnalogTab } from "../AnalogInputDetail";
import { ParamsEditor } from "../ParamsEditor";
import { SensorDialog } from "../SensorDialog";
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
// Las entradas analógicas (instrumentación que lee el PLC) se listan junto a los equipos.
const AI_KIND = "analog_input";
const AI_LABEL = "Entrada analógica";
const aiKey = (id: string) => `ai:${id}`;
type Row = { key: string; id: string; name: string; kind: string; typeLabel: string };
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
  const [deleting, setDeleting] = useState(false);
  const [tab, setTab] = useState<DetailTab>("signals");
  const [aiTab, setAiTab] = useState<AnalogTab>("params");
  const [schemas, setSchemas] = useState<Schemas | null>(null);
  const [addingAi, setAddingAi] = useState(false);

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
      ...plant.sensors.map((s) => ({
        key: aiKey(s.id), id: s.id, name: s.name, kind: AI_KIND,
        typeLabel: `${AI_LABEL} · ${optionLabel("kind", s.kind)}`,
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

  function search() {
    setApplied({ type: fType, name: fName, id: fId, state: fState });
  }

  return (
    <div className="page">
      <aside className="side">
        <div className="panel-title">
          Lista de equipos
          <button className="icon-btn" title="Añadir equipo desde plantilla" onClick={() => setAdding(true)}>
            +
          </button>
        </div>
        <div className="filters">
          <Filter label="Tipo">
            <select value={fType} onChange={(e) => setFType(e.target.value)}>
              <option value="" />
              {types.map((t) => (
                <option key={t.kind} value={t.kind}>{t.label}</option>
              ))}
              <option value={AI_KIND}>{AI_LABEL}</option>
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
                <tr key={r.key} className={`click${r.key === selected ? " sel" : ""}`} onClick={() => setSelected(r.key)}>
                  <td className="num">{i + 1}</td>
                  <td>{r.name}</td>
                  <td className="mono">{r.id}</td>
                  <td>{r.typeLabel}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {plant && rows.length === 0 && <Empty>Sin equipos. Usa «+» para añadir uno.</Empty>}
        </div>
      </aside>

      <section className="main">
        <div className="detail-title">
          {currentAi ? AI_LABEL : "Equipo"}
          {(current || currentAi) && (
            <button className="btn danger" onClick={() => setDeleting(true)}>Eliminar</button>
          )}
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
            onOpenComponent={(id) => setSelected(id)}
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
            onOpenInput={(id) => { setAiTab("params"); setSelected(aiKey(id)); }}
            onChanged={reload}
          />
        ) : (
          <Empty>Selecciona un equipo de la lista.</Empty>
        )}
      </section>

      {adding && (
        <AddDialog
          onClose={() => setAdding(false)}
          onAnalogInput={() => { setAdding(false); setAddingAi(true); }}
          onDone={async (id) => {
            setAdding(false);
            await reload();
            setSelected(id);
          }}
        />
      )}
      {addingAi && plant && schemas && (
        <NewAnalogInputDialog
          plant={plant}
          schemas={schemas}
          onClose={() => setAddingAi(false)}
          onDone={async (id) => {
            setAddingAi(false);
            await reload();
            if (id) { setAiTab("plc"); setSelected(aiKey(id)); }
          }}
        />
      )}
      {deleting && currentAi && (
        <Modal
          title="Eliminar entrada analógica"
          onClose={() => setDeleting(false)}
          footer={
            <>
              <button className="btn" onClick={() => setDeleting(false)}>Cancelar</button>
              <button
                className="btn danger"
                onClick={async () => {
                  try {
                    const view = await api.mapping();
                    if (view.mapping.mappings.some((m) => m.signal_id === currentAi.id)) {
                      await api.deleteMapping(currentAi.id);
                    }
                    await api.deleteSensor(false, currentAi.id);
                    setSelected(null);
                    setError(null);
                  } catch (e) {
                    setError(describeError(e));
                  }
                  setDeleting(false);
                  await reload();
                }}
              >
                Eliminar
              </button>
            </>
          }
        >
          ¿Eliminar la entrada <b>{currentAi.name}</b> (<span className="mono">{currentAi.id}</span>)? También se
          quita su mapping al PLC.
        </Modal>
      )}
      {deleting && current && (
        <Modal
          title="Eliminar equipo"
          onClose={() => setDeleting(false)}
          footer={
            <>
              <button className="btn" onClick={() => setDeleting(false)}>Cancelar</button>
              <button
                className="btn danger"
                onClick={async () => {
                  try {
                    await api.deleteComponent(current.id);
                    setSelected(null);
                    setError(null);
                  } catch (e) {
                    setError(describeError(e));
                  }
                  setDeleting(false);
                  await reload();
                }}
              >
                Eliminar
              </button>
            </>
          }
        >
          ¿Eliminar <b>{current.name}</b> (<span className="mono">{current.id}</span>)? Si tiene conexiones o
          sensores, el servidor lo rechazará.
        </Modal>
      )}
    </div>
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
  onOpenInput: (id: string) => void;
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
              Las entradas analógicas de planta (las que lee el PLC) también están en la lista de equipos; pulsa una
              para abrir su ficha. Las protecciones propias del equipo (paro por sobrepresión, disparos del compresor)
              están en Parámetros.
            </p>
            <div className="grid-wrap">
              <table className="grid">
                <thead><tr><th className="num" /><th>ID</th><th>Nombre</th><th>Tipo</th><th>Escala / umbral</th><th>Modo</th><th>Fallo de línea</th></tr></thead>
                <tbody>
                  {sensors.map((s, i) => (
                    <tr
                      key={s.id}
                      className="click"
                      title={s.digital ? undefined : "Abrir la ficha de la entrada analógica"}
                      onClick={() => {
                        if (!s.digital) return props.onOpenInput(s.id);
                        const full = plant.digital_sensors.find((x) => x.id === s.id);
                        if (full) setSensorDialog({ digital: true, sensor: full as unknown as Record<string, Json | undefined> });
                      }}
                    >
                      <td className="num">{i + 1}</td>
                      <td className="mono">{s.digital ? s.id : <a href="#" onClick={(e) => e.preventDefault()}>{s.id}</a>}</td>
                      <td>{s.name}</td>
                      <td className="c" title={s.kind}>
                        {s.digital ? optionLabel("kind", s.kind) : `${AI_LABEL} · ${optionLabel("kind", s.kind)}`}
                      </td>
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

function AddDialog(props: {
  onClose: () => void;
  onAnalogInput: () => void;
  onDone: (id: string) => void | Promise<void>;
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

  useEffect(() => {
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

  async function submit() {
    if (templateId === AI_TEMPLATE) return props.onAnalogInput();
    try {
      await api.addFromTemplate(templateId, id.trim(), name.trim() || undefined, overrides);
      await props.onDone(id.trim());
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
            disabled={templateId !== AI_TEMPLATE && (!templateId || !id.trim() || ((needsFluid || needsGas) && !fluid) || !volumeOk)}
            onClick={() => void submit()}
          >
            {templateId === AI_TEMPLATE ? "Siguiente" : "Añadir"}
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
          <option value={AI_TEMPLATE}>{AI_LABEL} (transmisor: presión, caudal, nivel…)</option>
        </select>
      </Filter>
      {chosen && <p className="hint">{chosen.description}</p>}
      {templateId === AI_TEMPLATE && (
        <p className="hint">
          Instrumentación de planta que lee el PLC. En el siguiente paso eliges el equipo que mide, el tipo de
          transmisor, la señal (4-20 mA o 0-10 V) y la escala; el crudo y los fallos se configuran en su pestaña PLC.
        </p>
      )}
      {templateId !== AI_TEMPLATE && (needsFluid || needsGas) && (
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
      {templateId !== AI_TEMPLATE && (
        <>
          <Filter label="ID">
            <input value={id} onChange={(e) => setId(e.target.value)} placeholder="p. ej. 03-XV-101" />
          </Filter>
          <Filter label="Nombre">
            <input value={name} onChange={(e) => setName(e.target.value)} placeholder="opcional" />
          </Filter>
          <p className="hint">El ID es estable (letras, números, «-» y «_», hasta 64 caracteres); no es un tag del PLC.</p>
        </>
      )}
    </Modal>
  );
}

/** Alta de una entrada analógica: primero el equipo que mide, después el transmisor. */
function NewAnalogInputDialog(props: {
  plant: Plant;
  schemas: Schemas;
  onClose: () => void;
  onDone: (id?: string) => void | Promise<void>;
}) {
  const candidates = props.plant.components;
  const [targetId, setTargetId] = useState(candidates[0]?.id ?? "");
  const [step, setStep] = useState<"target" | "sensor">("target");
  const target = candidates.find((c) => c.id === targetId);
  if (step === "sensor" && target) {
    return (
      <SensorDialog
        component={target}
        schemas={props.schemas}
        analogOnly
        onClose={props.onClose}
        onDone={props.onDone}
      />
    );
  }
  return (
    <Modal
      title="Nueva entrada analógica"
      onClose={props.onClose}
      footer={
        <>
          <button className="btn" onClick={props.onClose}>Cancelar</button>
          <button className="btn primary" disabled={!target} onClick={() => setStep("sensor")}>Siguiente</button>
        </>
      }
    >
      {candidates.length === 0 ? (
        <Message kind="warnmsg">Añade antes el equipo que va a medir (depósito, válvula, compresor…).</Message>
      ) : (
        <Filter label="Mide">
          <select value={targetId} onChange={(e) => setTargetId(e.target.value)}>
            {candidates.map((c) => <option key={c.id} value={c.id}>{c.name} ({c.id})</option>)}
          </select>
        </Filter>
      )}
      <p className="hint">La entrada aparecerá en la lista de equipos y en la pestaña Sensores del equipo medido.</p>
    </Modal>
  );
}
