import { useCallback, useEffect, useRef, useState, type PointerEvent as ReactPointerEvent } from "react";
import { AiSettingsPanel, aiReady, aiWhyNot } from "../AiSettings";
import { ApiError, api, describeError } from "../api";
import { Empty, Message } from "../components";
import { HelpButton } from "../help";
import { commandText, commandValue, STATE_LABEL, visualOf, type ScadaData, type Visual, type VisualState } from "../scada";
import { SCADA_GUIDE } from "./Guides";
import type {
  Plant,
  Signal,
  SimSignals,
  SimState,
  SynopticFreeTag,
  SynopticItem,
  SynopticTarget,
  SynopticView,
  VisionStatus,
} from "../types";

type Mode = "live" | "edit";

const KIND_LABEL: Record<SynopticTarget["kind"], string> = {
  water_tank: "Depósito de agua",
  gas_tank: "Depósito de gas",
  valve: "Válvula",
  motor: "Motor / bomba",
  compressor: "Compresor",
  sensor: "Sensor analógico",
  digital_sensor: "Sensor digital",
};

const SIM_STATUS: Record<SimState["status"], [string, string]> = {
  unloaded: ["Sin modelo", ""],
  idle: ["Preparada", ""],
  running: ["En marcha", "running"],
  paused: ["En pausa", "paused"],
  faulted: ["Con fallo", "faulted"],
};

async function toBase64(file: File): Promise<string> {
  const bytes = new Uint8Array(await file.arrayBuffer());
  let binary = "";
  for (let i = 0; i < bytes.length; i += 0x8000) binary += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(binary);
}

const errorText = (e: unknown) => (e instanceof ApiError ? e.message : describeError(e));

export function ScadaPage() {
  const [view, setView] = useState<SynopticView | null>(null);
  const [plant, setPlant] = useState<Plant | null>(null);
  const [signals, setSignals] = useState<Signal[]>([]);
  const [sim, setSim] = useState<SimState | null>(null);
  const [data, setData] = useState<SimSignals | null>(null);
  const [vision, setVision] = useState<VisionStatus | null>(null);
  const [mode, setMode] = useState<Mode>("live");
  const [showText, setShowText] = useState(false);
  const [showAi, setShowAi] = useState(false);
  const [zoom, setZoom] = useState(1);
  const [selected, setSelected] = useState<string | null>(null);
  const [placing, setPlacing] = useState<string | null>(null);
  const [query, setQuery] = useState("");
  const [flash, setFlash] = useState<{ x: number; y: number; n: number } | null>(null);
  const canvasRef = useRef<HTMLDivElement>(null);
  const zoomRef = useRef(zoom);
  zoomRef.current = zoom;
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [info, setInfo] = useState<string | null>(null);
  const [size, setSize] = useState<{ w: number; h: number } | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);
  const alive = useRef(true);

  const reload = useCallback(async () => {
    const [v, p, s] = await Promise.all([api.synoptic(), api.plant(), api.signals()]);
    setView(v);
    setPlant(p);
    setSignals(s);
  }, []);

  useEffect(() => {
    alive.current = true;
    reload().catch((e) => setError(errorText(e)));
    api.visionStatus().then(setVision).catch(() => undefined);
    const poll = async () => {
      try {
        const s = await api.sim();
        if (!alive.current) return;
        setSim(s);
        const d = s.stats.steps > 0 ? await api.simSignals() : null;
        if (alive.current) setData(d);
      } catch {
        /* el aviso de backend caído ya sale en la barra superior */
      }
    };
    void poll();
    const timer = setInterval(() => void poll(), 500);
    return () => {
      alive.current = false;
      clearInterval(timer);
    };
  }, [reload]);

  const layout = view?.layout;
  const hasDrawing = !!layout && layout.kind !== "none";
  // tamaño del fondo: los PDF lo dicen; las imágenes, al cargarse
  useEffect(() => {
    if (layout && layout.width_px > 0) setSize({ w: layout.width_px, h: layout.height_px });
    else setSize(null);
  }, [layout?.revision, layout?.width_px, layout?.height_px]); // eslint-disable-line react-hooks/exhaustive-deps

  async function run(fn: () => Promise<SynopticView | void>, done?: string) {
    setBusy(true);
    setError(null);
    setInfo(null);
    try {
      const v = await fn();
      if (v) setView(v);
      if (done) setInfo(done);
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  async function loadFile(file: File) {
    await run(async () => {
      const v = await api.synopticDrawing({ name: file.name, content_base64: await toBase64(file) });
      const [p, s] = await Promise.all([api.plant(), api.signals()]);
      setPlant(p);
      setSignals(s);
      setMode(v.unplaced.length > 0 && v.items.length === 0 ? "edit" : "live");
      setInfo(summary(v));
      return v;
    });
  }

  function summary(v: SynopticView): string {
    const base =
      v.layout.kind === "pdf_vector"
        ? `PDF con texto: ${v.items.length} equipos colocados sobre su tag y texto borrado del fondo.`
        : v.layout.kind === "pdf_raster"
          ? "PDF escaneado (sin texto): coloca los equipos arrastrándolos o con «Ubicar con IA»."
          : "Imagen: coloca los equipos arrastrándolos o con «Ubicar con IA».";
    return v.unplaced.length ? `${base} Sin colocar: ${v.unplaced.length}.` : base;
  }

  async function locate() {
    setBusy(true);
    setError(null);
    setInfo("Buscando los tags en el plano con IA… puede tardar un minuto.");
    try {
      const r = await api.synopticLocate();
      setView(r.view);
      setInfo(`La IA ha ubicado ${r.found} de ${r.asked} equipos. Revisa las posiciones en «Editar». ${r.detail}.`);
    } catch (e) {
      setInfo(null);
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  async function simAction(action: "load" | "start" | "pause") {
    try {
      setSim(await api.simAction(action));
      if (action === "load") await reload();
    } catch (e) {
      setError(errorText(e));
    }
  }

  /** Centra el plano en (x, y) (fracciones), acercando el zoom si hace falta, y lo marca. */
  function focusOn(x: number, y: number) {
    if (zoomRef.current < 2) setZoom(2);
    setFlash((f) => ({ x, y, n: (f?.n ?? 0) + 1 }));
    const scroll = () => {
      const box = canvasRef.current;
      const stage = box?.querySelector<HTMLElement>(".scada-stage");
      if (!box || !stage) return;
      box.scrollTo({
        left: stage.offsetLeft + x * stage.offsetWidth - box.clientWidth / 2,
        top: stage.offsetTop + y * stage.offsetHeight - box.clientHeight / 2,
        behavior: "smooth",
      });
    };
    // tras aplicar el zoom nuevo
    requestAnimationFrame(() => requestAnimationFrame(scroll));
  }

  function pickTarget(target: string) {
    const it = view?.items.find((i) => i.target === target);
    setSelected(target);
    if (it) {
      focusOn(it.x, it.y);
      if (it.hidden) setMode("edit");
    } else {
      setMode("edit");
      setPlacing(target);
    }
  }

  function placeOnTag(target: string, tag: SynopticFreeTag) {
    setPlacing(null);
    setSelected(target);
    void run(() => api.synopticPlace(target, { x: tag.x, y: tag.y }), `${target} colocado sobre «${tag.tag}» del plano.`);
    focusOn(tag.x, tag.y);
  }

  const scadaData: ScadaData = { plant, signals, sim, data };
  const items = (view?.items ?? []).filter((i) => mode === "edit" || !i.hidden);
  const sel = view?.items.find((i) => i.target === selected) ?? null;
  const raster = layout?.kind === "pdf_raster" || layout?.kind === "image";
  const textBg = mode === "edit" ? true : showText;
  const status = sim?.status ?? "unloaded";
  const fromPlc = Object.keys(sim?.stats.plc_commands ?? {}).length > 0;

  return (
    <div className="page">
      <section className="main">
        <div className="detail-title">
          Vista SCADA del P&ID
          <span className="title-actions">
            <HelpButton title="Cómo configurar la vista SCADA" topics={SCADA_GUIDE} />
            <span className="seg">
              <button className={`btn${mode === "live" ? " primary" : ""}`} onClick={() => setMode("live")} disabled={!hasDrawing}>
                ▶ Interactivo
              </button>
              <button className={`btn${mode === "edit" ? " primary" : ""}`} onClick={() => setMode("edit")} disabled={!hasDrawing}>
                ✎ Editar
              </button>
            </span>
          </span>
        </div>

        <AiBanner vision={vision} open={showAi} onToggle={() => setShowAi(!showAi)} onStatus={setVision} />

        <div className="sim-bar">
          <input
            ref={fileRef}
            type="file"
            accept=".pdf,.png,.jpg,.jpeg,.webp,.gif"
            style={{ display: "none" }}
            onChange={(e) => {
              const f = e.target.files?.[0];
              e.target.value = "";
              if (f) void loadFile(f);
            }}
          />
          <button className="btn primary" disabled={busy} onClick={() => fileRef.current?.click()}>
            {hasDrawing ? "Cambiar P&ID…" : "Cargar P&ID…"}
          </button>
          {hasDrawing && layout && layout.page_count > 1 && (
            <>
              <span>Página</span>
              <select
                value={layout.page}
                disabled={busy}
                onChange={(e) => void run(() => api.synopticPage(Number(e.target.value)), "Página cambiada.")}
              >
                {Array.from({ length: layout.page_count }, (_, i) => (
                  <option key={i} value={i + 1}>{i + 1} de {layout.page_count}</option>
                ))}
              </select>
            </>
          )}
          {hasDrawing && (
            <>
              <button
                className="btn"
                disabled={busy || !aiReady(vision) || (view?.unplaced.length ?? 0) === 0}
                title={
                  !aiReady(vision)
                    ? `IA opcional: ${aiWhyNot(vision, "arriba, en «Configurar IA»")}`
                    : (view?.unplaced.length ?? 0) === 0
                      ? "Todos los equipos tienen sitio"
                      : "Pide a la IA dónde están los equipos sin colocar (envía el plano a Anthropic)"
                }
                onClick={() => void locate()}
              >
                ✨ Ubicar con IA
              </button>
              <span className="sep" />
              <span>Símbolos</span>
              <input
                type="range"
                min={0.5}
                max={3}
                step={0.25}
                value={layout?.symbol_scale ?? 1}
                onChange={(e) => {
                  const v = Number(e.target.value);
                  setView((old) => (old ? { ...old, layout: { ...old.layout, symbol_scale: v } } : old));
                }}
                onPointerUp={(e) => void run(() => api.synopticSettings(Number((e.target as HTMLInputElement).value)))}
              />
              <span>Zoom</span>
              <button className="btn" onClick={() => setZoom((z) => Math.max(0.5, z / 1.25))}>−</button>
              <button className="btn" onClick={() => setZoom(1)}>{Math.round(zoom * 100)} %</button>
              <button className="btn" onClick={() => setZoom((z) => Math.min(6, z * 1.25))}>+</button>
              {mode === "live" && layout?.text_removed && (
                <label title="El fondo se muestra sin el texto del plano; márcalo para verlo">
                  <input type="checkbox" checked={showText} onChange={(e) => setShowText(e.target.checked)} /> Texto del plano
                </label>
              )}
            </>
          )}
          <span className="sep" />
          <span className={`chip ${SIM_STATUS[status][1]}`}>{SIM_STATUS[status][0]}</span>
          <button className="btn" onClick={() => void simAction("load")} disabled={sim?.looping}>Cargar planta</button>
          <button className="btn" onClick={() => void simAction("start")} disabled={status !== "idle"}>Iniciar</button>
          <button className="btn" onClick={() => void simAction("pause")} disabled={status !== "running"}>Pausar</button>
          <span className={`chip ${fromPlc ? "cmd" : ""}`} title="Órdenes leídas del PLC en el último paso">
            {fromPlc ? "PLC → órdenes" : "sin órdenes del PLC"}
          </span>
        </div>
        {error && <Message kind="err">{error}</Message>}
        {info && <Message kind="okmsg">{info}</Message>}
        {placing && (
          <Message kind="warnmsg">
            Haz clic en el plano donde va <b>{placing}</b>
            {similarTags(placing, view?.free_tags ?? []).length > 0 && (
              <>
                {" "}o colócalo sobre un texto parecido del plano:{" "}
                {similarTags(placing, view?.free_tags ?? []).map((f) => (
                  <button key={f.tag} className="btn" onClick={() => placeOnTag(placing, f)}>
                    {f.tag}
                  </button>
                ))}
              </>
            )}
            .{" "}
            <button className="btn" onClick={() => setPlacing(null)}>Cancelar</button>
          </Message>
        )}

        <div className="scada-body">
          <div className="scada-canvas" ref={canvasRef}>
            {!hasDrawing && (
              <Empty>
                Carga el P&ID (PDF exportado del CAD, PDF escaneado o imagen) con «Cargar P&ID…». Con un PDF con texto los
                equipos se colocan solos sobre su tag; no hace falta IA.
              </Empty>
            )}
            {hasDrawing && layout && (
              <Drawing
                key={layout.revision}
                revision={layout.revision}
                textBg={textBg || !layout.text_removed}
                dim={mode === "live"}
                zoom={zoom}
                size={size}
                onSize={(w, h) => setSize((s) => s ?? { w, h })}
                items={items}
                symbolScale={layout.symbol_scale}
                mode={mode}
                data={scadaData}
                selected={selected}
                onSelect={setSelected}
                query={query}
                flash={flash}
                placing={placing}
                onPlace={(x, y) => {
                  const t = placing;
                  setPlacing(null);
                  if (t) void run(() => api.synopticPlace(t, { x, y }));
                  setSelected(t);
                }}
                onMove={(t, x, y) => {
                  const it = view?.items.find((i) => i.target === t);
                  setView((old) =>
                    old ? { ...old, items: old.items.map((i) => (i.target === t ? { ...i, x, y, source: "manual" } : i)) } : old,
                  );
                  void run(() => api.synopticPlace(t, { x, y, scale: it?.scale ?? 1, hidden: it?.hidden ?? false }));
                }}
              />
            )}
          </div>

          <aside className="scada-side">
            {view && hasDrawing && (
              <SearchBox
                view={view}
                query={query}
                onQuery={setQuery}
                placing={placing}
                onPick={pickTarget}
                onTag={(f) => (placing ? placeOnTag(placing, f) : focusOn(f.x, f.y))}
              />
            )}
            {sel ? (
              <ItemPanel
                item={sel}
                visual={visualOf(sel, scadaData)}
                signals={signals}
                mode={mode}
                busy={busy}
                onClose={() => setSelected(null)}
                onScale={(scale) => void run(() => api.synopticPlace(sel.target, { x: sel.x, y: sel.y, scale, hidden: sel.hidden }))}
                onHide={(hidden) => void run(() => api.synopticPlace(sel.target, { x: sel.x, y: sel.y, scale: sel.scale, hidden }))}
                onReset={() => void run(() => api.synopticUnplace(sel.target))}
              />
            ) : (
              <Legend />
            )}
            {mode === "edit" && view && (
              <>
                <h4>Sin colocar ({view.unplaced.length})</h4>
                {view.unplaced.length === 0 ? (
                  <p className="hint">Todos los equipos de la planta tienen sitio en el plano.</p>
                ) : (
                  <ul className="scada-list">
                    {view.unplaced.map((t) => (
                      <li key={t.target}>
                        <button className={`btn${placing === t.target ? " primary" : ""}`} onClick={() => setPlacing(t.target)}>
                          Colocar
                        </button>{" "}
                        <b className="mono">{t.target}</b> <span className="hint">{KIND_LABEL[t.kind]}</span>
                      </li>
                    ))}
                  </ul>
                )}
                {view.unknown_tags.length > 0 && (
                  <details>
                    <summary>Tags del plano que no son equipos de la planta ({view.unknown_tags.length})</summary>
                    <p className="hint">
                      Si alguno debería simularse, créalo en Equipos → Importar… (mismo P&ID) y aparecerá aquí solo.
                    </p>
                    <p className="mono scada-tags">{view.unknown_tags.join(" · ")}</p>
                  </details>
                )}
                <p>
                  <button
                    className="btn danger"
                    disabled={busy}
                    onClick={() => void run(() => api.synopticClear(), "Plano quitado.")}
                  >
                    Quitar el plano
                  </button>
                </p>
              </>
            )}
            {mode === "live" && raster && hasDrawing && (
              <p className="hint">
                Plano sin texto (escaneado o imagen): el fondo se muestra tal cual, atenuado. Solo un PDF exportado del CAD
                permite borrar el texto.
              </p>
            )}
          </aside>
        </div>
      </section>
    </div>
  );
}

// ─────────────────────────────── banner IA (arriba) ───────────────────────────────

function AiBanner(props: {
  vision: VisionStatus | null;
  open: boolean;
  onToggle: () => void;
  onStatus: (v: VisionStatus) => void;
}) {
  const ready = aiReady(props.vision);
  return (
    <div className="scada-ai">
      <div className="scada-ai-head">
        <span>
          <b>¿Hace falta IA?</b> No con un <b>PDF exportado del CAD</b> (con texto): los equipos se colocan solos sobre su
          tag y el texto se borra del fondo, sin red. La IA es <b>opcional</b> y solo sirve para planos{" "}
          <b>escaneados o en imagen</b>, para ubicar los tags. IA:{" "}
          {ready ? <span className="chip ok">lista</span> : <span className="chip">no configurada</span>}
        </span>
        <button className="btn" onClick={props.onToggle}>{props.open ? "Ocultar" : "Cómo configurar la IA"}</button>
      </div>
      {props.open && (
        <div className="scada-ai-body">
          <ol>
            <li>Crea una API key en console.anthropic.com → API Keys (el uso se factura en tu cuenta de Anthropic).</li>
            <li>Marca <b>Activar el lector con IA</b> y pulsa <b>Guardar ajustes</b>.</li>
            <li>Pega la API key y pulsa <b>Guardar API key</b>: va al almacén de credenciales de Windows y no se vuelve a mostrar.</li>
            <li>Carga el plano escaneado y pulsa <b>✨ Ubicar con IA</b>. Revisa las posiciones en <b>✎ Editar</b> y arrastra lo que haga falta.</li>
          </ol>
          <p className="hint">Son los mismos ajustes y la misma API key que el lector con IA de Equipos → Importar….</p>
          <AiSettingsPanel onStatus={props.onStatus} showPages={false} />
        </div>
      )}
    </div>
  );
}

// ─────────────────────────────── dibujo ───────────────────────────────

function Drawing(props: {
  revision: number;
  textBg: boolean;
  dim: boolean;
  zoom: number;
  size: { w: number; h: number } | null;
  onSize: (w: number, h: number) => void;
  items: SynopticItem[];
  symbolScale: number;
  mode: Mode;
  data: ScadaData;
  selected: string | null;
  onSelect: (t: string | null) => void;
  query: string;
  flash: { x: number; y: number; n: number } | null;
  placing: string | null;
  onPlace: (x: number, y: number) => void;
  onMove: (t: string, x: number, y: number) => void;
}) {
  const svgRef = useRef<SVGSVGElement>(null);
  const [drag, setDrag] = useState<{ target: string; x: number; y: number; moved: boolean } | null>(null);
  const { size } = props;

  function toFraction(e: { clientX: number; clientY: number }): [number, number] | null {
    const svg = svgRef.current;
    const ctm = svg?.getScreenCTM();
    if (!svg || !ctm || !size) return null;
    const pt = svg.createSVGPoint();
    pt.x = e.clientX;
    pt.y = e.clientY;
    const p = pt.matrixTransform(ctm.inverse());
    return [Math.min(Math.max(p.x / size.w, 0), 1), Math.min(Math.max(p.y / size.h, 0), 1)];
  }

  function down(e: ReactPointerEvent, item: SynopticItem) {
    e.stopPropagation();
    if (props.mode !== "edit") {
      props.onSelect(item.target);
      return;
    }
    (e.currentTarget as Element).setPointerCapture(e.pointerId);
    setDrag({ target: item.target, x: item.x, y: item.y, moved: false });
    props.onSelect(item.target);
  }

  function move(e: ReactPointerEvent) {
    if (!drag) return;
    const f = toFraction(e);
    if (f) setDrag({ ...drag, x: f[0], y: f[1], moved: true });
  }

  function up() {
    if (drag?.moved) props.onMove(drag.target, drag.x, drag.y);
    setDrag(null);
  }

  const base = size ? 0.016 * Math.max(size.w, size.h) * props.symbolScale : 10;
  return (
    <div className="scada-stage" style={{ width: `${props.zoom * 100}%` }}>
      <img
        className={`scada-bg${props.dim ? " dim" : ""}`}
        src={api.synopticBackgroundUrl(props.textBg, props.revision)}
        alt="P&ID de fondo"
        draggable={false}
        onLoad={(e) => props.onSize(e.currentTarget.naturalWidth, e.currentTarget.naturalHeight)}
      />
      {size && (
        <svg
          ref={svgRef}
          className={`scada-svg${props.placing ? " placing" : ""}`}
          viewBox={`0 0 ${size.w} ${size.h}`}
          onPointerMove={move}
          onPointerUp={up}
          onClick={(e) => {
            if (props.placing) {
              const f = toFraction(e);
              if (f) props.onPlace(f[0], f[1]);
            } else props.onSelect(null);
          }}
        >
          {props.items.map((item) => {
            const pos = drag?.target === item.target ? drag : item;
            return (
              <Symbol
                key={item.target}
                item={item}
                x={pos.x * size.w}
                y={pos.y * size.h}
                s={base * item.scale}
                visual={visualOf(item, props.data)}
                selected={props.selected === item.target}
                match={props.query.trim() ? (matches(item, props.query) ? "match" : "dim") : null}
                edit={props.mode === "edit"}
                onPointerDown={(e) => down(e, item)}
              />
            );
          })}
          {props.flash && (
            <circle
              key={props.flash.n}
              className="scada-flash"
              cx={props.flash.x * size.w}
              cy={props.flash.y * size.h}
              r={base * 3}
            />
          )}
        </svg>
      )}
    </div>
  );
}

function Symbol(props: {
  item: SynopticItem;
  x: number;
  y: number;
  s: number;
  visual: Visual;
  selected: boolean;
  match: "match" | "dim" | null;
  edit: boolean;
  onPointerDown: (e: ReactPointerEvent) => void;
}) {
  const { item, s, visual } = props;
  const state: VisualState = visual.state;
  const font = s * 0.62;
  const cmds = visual.commands;
  const plcCmds = cmds.filter((c) => c.fromPlc);
  const labelY = s * 1.55;
  return (
    <g
      className={`sy sy-${state}${props.selected ? " sel" : ""}${props.edit ? " edit" : ""}${item.hidden ? " hid" : ""}${props.match ? ` ${props.match}` : ""}`}
      transform={`translate(${props.x} ${props.y})`}
      onPointerDown={props.onPointerDown}
      onClick={(e) => e.stopPropagation()}
    >
      <title>{`${item.target} · ${item.name}\n${STATE_LABEL[state]}`}</title>
      <circle className="sy-hit" r={s * 1.6} />
      <g transform={`scale(${s})`}>
        <Shape item={item} fill={visual.fill} />
      </g>
      <text className="sy-tag" y={labelY} fontSize={font}>
        {item.target}
      </text>
      {!props.edit && (
        <>
          {(visual.values.length > 0 || visual.status) && (
            <text className="sy-val" y={labelY + font * 1.15} fontSize={font * 0.9}>
              {[visual.status, ...visual.values.filter((v) => v !== visual.status)].filter(Boolean).join(" · ")}
            </text>
          )}
          {plcCmds.map((c, i) => (
            <g key={c.id} transform={`translate(0 ${labelY + font * (2.3 + i * 1.25)})`}>
              <rect className="sy-cmd-bg" x={-font * 5} y={-font * 0.85} width={font * 10} height={font * 1.15} rx={font * 0.3} />
              <text className="sy-cmd" fontSize={font * 0.8}>
                PLC ▸ {commandText(c)}
              </text>
            </g>
          ))}
        </>
      )}
    </g>
  );
}

/** Símbolo 2D en unidades de 1 (el padre escala). Estilo P&ID simplificado. */
function Shape({ item, fill }: { item: SynopticItem; fill: number | null }) {
  const f = Math.min(Math.max(fill ?? 0, 0), 1);
  switch (item.kind) {
    case "valve":
      return (
        <>
          <path className="sy-body" d="M-1,-0.6 L0,0 L-1,0.6 Z M1,-0.6 L0,0 L1,0.6 Z" />
          <line className="sy-line" x1={0} y1={0} x2={0} y2={-0.9} />
          {item.subkind === "proportional" ? (
            <path className="sy-body" d="M-0.5,-0.9 A0.5,0.5 0 0 1 0.5,-0.9 Z" />
          ) : (
            <rect className="sy-body" x={-0.4} y={-1.3} width={0.8} height={0.4} />
          )}
        </>
      );
    case "motor":
      return (
        <>
          <circle className="sy-body" r={1} />
          <text className="sy-letter" fontSize={1.1} y={0.38}>M</text>
        </>
      );
    case "compressor":
      return (
        <>
          <circle className="sy-body" r={1} />
          <path className="sy-line" d="M-0.85,-0.5 L0.85,-0.25 M-0.85,0.5 L0.85,0.25" />
        </>
      );
    case "water_tank":
      return (
        <>
          <rect className="sy-tank" x={-0.8} y={-1.1} width={1.6} height={2.2} />
          <rect className="sy-liquid" x={-0.8} y={1.1 - 2.2 * f} width={1.6} height={2.2 * f} />
          <rect className="sy-outline" x={-0.8} y={-1.1} width={1.6} height={2.2} />
        </>
      );
    case "gas_tank":
      return (
        <>
          <clipPath id={`clip-${item.target}`}>
            <rect x={-0.8} y={-1.2} width={1.6} height={2.4} rx={0.8} />
          </clipPath>
          <rect className="sy-tank" x={-0.8} y={-1.2} width={1.6} height={2.4} rx={0.8} />
          <rect className="sy-gas" clipPath={`url(#clip-${item.target})`} x={-0.8} y={1.2 - 2.4 * f} width={1.6} height={2.4 * f} />
          <rect className="sy-outline" x={-0.8} y={-1.2} width={1.6} height={2.4} rx={0.8} />
        </>
      );
    case "sensor":
      return (
        <>
          <circle className="sy-body sy-instr" r={0.85} />
          <text className="sy-letter" fontSize={0.6} y={0.2}>{(item.subkind ?? "").slice(0, 4)}</text>
        </>
      );
    case "digital_sensor":
      return (
        <>
          <path className="sy-body sy-instr" d="M0,-0.85 L0.85,0 L0,0.85 L-0.85,0 Z" />
          <text className="sy-letter" fontSize={0.45} y={0.16}>{(item.subkind ?? "").slice(0, 4)}</text>
        </>
      );
  }
}

// ─────────────────────────────── panel lateral ───────────────────────────────

function Legend() {
  const states: VisualState[] = ["on", "off", "moving", "alarm", "fault", "bad", "unknown"];
  return (
    <>
      <h4>Leyenda</h4>
      <ul className="scada-legend">
        {states.map((s) => (
          <li key={s}>
            <svg viewBox="-1.2 -1.2 2.4 2.4" className={`sy sy-${s}`}>
              <circle className="sy-body" r={1} />
            </svg>{" "}
            {STATE_LABEL[s]}
          </li>
        ))}
      </ul>
      <p className="hint">
        Bajo cada equipo: su tag, su estado y valores simulados, y en azul <b>PLC ▸</b> la orden que le manda el PLC
        (último ciclo leído). Pulsa un equipo para ver todos sus valores. Los depósitos se rellenan con el nivel o la
        presión.
      </p>
    </>
  );
}

function ItemPanel(props: {
  item: SynopticItem;
  visual: Visual;
  signals: Signal[];
  mode: Mode;
  busy: boolean;
  onClose: () => void;
  onScale: (s: number) => void;
  onHide: (h: boolean) => void;
  onReset: () => void;
}) {
  const { item, visual } = props;
  return (
    <>
      <h4>
        <span className="mono">{item.target}</span>{" "}
        <button className="btn" style={{ float: "right" }} onClick={props.onClose}>×</button>
      </h4>
      <p>
        {item.name} <span className="hint">· {KIND_LABEL[item.kind]}</span>
      </p>
      <p>
        <span className={`chip st-${visual.state}`}>{visual.status || STATE_LABEL[visual.state]}</span>
      </p>
      {visual.details.length > 0 && (
        <table className="grid">
          <tbody>
            {visual.details.map(([k, v]) => (
              <tr key={k}><td>{k}</td><td className="c mono">{v}</td></tr>
            ))}
          </tbody>
        </table>
      )}
      <h4>Órdenes del PLC</h4>
      {visual.commands.length === 0 ? (
        <p className="hint">Este equipo no recibe órdenes.</p>
      ) : (
        <table className="grid">
          <tbody>
            {visual.commands.map((c) => (
              <tr key={c.id} title={c.description}>
                <td className="mono">{c.suffix}</td>
                <td className="c">
                  {c.fromPlc ? <span className="chip cmd">{commandValue(c)}</span> : <span className="hint">sin orden del PLC</span>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {visual.commands.length > 0 && !visual.commands.some((c) => c.fromPlc) && (
        <p className="hint">
          El PLC no manda órdenes a este equipo (sin conexión o sin mapping): se dan a mano en Simulación. Aquí solo se
          muestran.
        </p>
      )}
      {props.mode === "edit" && (
        <>
          <h4>Posición</h4>
          <p className="hint">
            {item.source === "manual" ? "Colocado a mano." : item.source === "vision" ? "Ubicado con IA." : "Sobre su tag del PDF."} Arrástralo
            en el plano para moverlo.
          </p>
          <label>
            Tamaño ×{item.scale}{" "}
            <input type="range" min={0.5} max={3} step={0.25} defaultValue={item.scale} onPointerUp={(e) => props.onScale(Number((e.target as HTMLInputElement).value))} />
          </label>
          <p>
            <button className="btn" disabled={props.busy} onClick={() => props.onHide(!item.hidden)}>
              {item.hidden ? "Mostrar en el sinóptico" : "Ocultar del sinóptico"}
            </button>{" "}
            {item.source === "manual" && (
              <button className="btn" disabled={props.busy} onClick={props.onReset}>Volver a su tag</button>
            )}
          </p>
        </>
      )}
    </>
  );
}

// ─────────────────────────────── buscador ───────────────────────────────

const loose = (t: string) => t.toLowerCase().replace(/[^a-z0-9]/g, "");

function matches(t: SynopticTarget, query: string): boolean {
  const q = query.trim().toLowerCase();
  if (!q) return true;
  return (
    t.target.toLowerCase().includes(q) ||
    t.name.toLowerCase().includes(q) ||
    (loose(q) !== "" && loose(t.target).includes(loose(q))) ||
    KIND_LABEL[t.kind].toLowerCase().includes(q)
  );
}

/** Textos del plano que se parecen al tag del equipo (mismo número de lazo): XV-101 → XV-101A, 101-XV… */
export function similarTags(target: string, free: SynopticFreeTag[]): SynopticFreeTag[] {
  const runs: string[] = target.match(/\d+/g) ?? [];
  const num = runs.sort((a, b) => b.length - a.length)[0];
  const letters = target.replace(/[^A-Za-z]/g, "").toLowerCase();
  if (!num) return [];
  return free
    .filter((f) => (f.tag.match(/\d+/g) ?? ([] as string[])).includes(num))
    .map((f) => {
      const fl = f.tag.replace(/[^A-Za-z]/g, "").toLowerCase();
      const score = (fl === letters ? 0 : fl.includes(letters) || letters.includes(fl) ? 1 : 2) + Math.abs(f.tag.length - target.length) / 10;
      return { f, score };
    })
    .sort((a, b) => a.score - b.score)
    .slice(0, 5)
    .map((x) => x.f);
}

function SearchBox(props: {
  view: SynopticView;
  query: string;
  onQuery: (q: string) => void;
  placing: string | null;
  onPick: (target: string) => void;
  onTag: (f: SynopticFreeTag) => void;
}) {
  const { view, query } = props;
  const q = query.trim();
  const all: (SynopticTarget & { where: "placed" | "hidden" | "unplaced" })[] = [
    ...view.items.map((i) => ({ ...i, where: i.hidden ? ("hidden" as const) : ("placed" as const) })),
    ...view.unplaced.map((t) => ({ ...t, where: "unplaced" as const })),
  ];
  const found = q ? all.filter((t) => matches(t, q)) : [];
  const tags = q ? (view.free_tags ?? []).filter((f) => loose(f.tag).includes(loose(q)) || f.tag.toLowerCase().includes(q.toLowerCase())) : [];
  const WHERE = { placed: ["en el plano", "ok"], hidden: ["oculto", ""], unplaced: ["sin colocar", "warn"] } as const;
  return (
    <div className="scada-search">
      <input
        type="search"
        placeholder="Buscar equipo: tag o nombre (p. ej. XV-101)"
        value={query}
        onChange={(e) => props.onQuery(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter" && found.length > 0) props.onPick(found[0].target);
          if (e.key === "Escape") props.onQuery("");
        }}
      />
      {q && (
        <div className="scada-results">
          {found.length === 0 && tags.length === 0 && <p className="hint">Nada coincide con «{q}».</p>}
          {found.slice(0, 30).map((t) => (
            <button
              key={t.target}
              className="scada-result"
              title={t.where === "unplaced" ? "Pulsa y luego haz clic en el plano para colocarlo" : "Pulsa para verlo en el plano"}
              onClick={() => props.onPick(t.target)}
            >
              <b className="mono">{t.target}</b> <span className="hint">{t.name !== t.target ? t.name : KIND_LABEL[t.kind]}</span>
              <span className={`chip ${WHERE[t.where][1]}`}>{t.where === "unplaced" ? "colocar" : WHERE[t.where][0]}</span>
            </button>
          ))}
          {found.length > 30 && <p className="hint">… y {found.length - 30} más: afina la búsqueda.</p>}
          {tags.length > 0 && (
            <>
              <p className="hint">
                Textos del plano que no son equipos{props.placing ? `: pulsa uno para poner ${props.placing} encima` : " (pulsa para verlo)"}
              </p>
              {tags.slice(0, 20).map((f) => (
                <button key={f.tag} className="scada-result" onClick={() => props.onTag(f)}>
                  <span className="mono">{f.tag}</span>
                  <span className="chip">{props.placing ? "colocar aquí" : "ver"}</span>
                </button>
              ))}
            </>
          )}
        </div>
      )}
    </div>
  );
}
