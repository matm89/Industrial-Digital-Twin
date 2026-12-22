import { useEffect, useMemo, useState, type ReactNode } from "react";
import { AiSettingsPanel, aiReady as isAiReady, aiWhyNot as whyNoAi } from "../AiSettings";
import { api, ApiError, describeError } from "../api";
import { Message, Modal, Tabs } from "../components";
import { optionLabel } from "../labels";
import { fieldsOf, loadSchemas, schemaByKind } from "../schema";
import type {
  ImportApplyItem,
  ImportPreview,
  ImportPreviewItem,
  ImportReader,
  ImportRule,
  ImportStatus,
  Json,
  Template,
  VisionStatus,
} from "../types";

type Tab = "import" | "rules" | "ai" | "help";
type Source = { file: { name: string; content_base64: string } } | { text: string };
type Show = "all" | "create" | "problems" | "low";
/** Destino de un tag: "t:<plantilla>", "a:<tipo de entrada analógica>", "d:<tipo de entrada digital>", "ignore" o "" (sin tipo). */
type Target = string;

const TABS: { id: Tab; label: string }[] = [
  { id: "import", label: "Importar" },
  { id: "rules", label: "Reglas tag → equipo" },
  { id: "ai", label: "Lector con IA" },
  { id: "help", label: "Ayuda" },
];

const STATUS: Record<ImportStatus, { label: string; chip: string }> = {
  new: { label: "Nuevo", chip: "ok" },
  exists: { label: "Ya existe", chip: "" },
  duplicate: { label: "Repetido", chip: "warn" },
  unknown: { label: "Sin regla", chip: "warn" },
  ignored: { label: "No importar", chip: "" },
  invalid: { label: "No válido", chip: "faulted" },
};

const LOCKED: ImportStatus[] = ["exists", "duplicate", "invalid"];
const LOW = 0.5;
const AI_FILES = /\.(pdf|png|jpe?g|webp|gif)$/i;

/** Confianza 0-1 → chip: alta (≥ 80 %), media (≥ 50 %) o baja. */
function Confidence({ item }: { item: ImportPreviewItem }) {
  const pct = Math.round(item.confidence * 100);
  const [label, chip] = item.confidence >= 0.8 ? ["alta", "ok"] : item.confidence >= LOW ? ["media", "warn"] : ["baja", "faulted"];
  const why = [
    `Confianza ${pct} %: lectura del tag × encaje de la regla`,
    item.rule_code ? `regla ${item.rule_code}` : "sin regla",
    item.hint,
    item.page ? `página ${item.page}` : "",
  ]
    .filter(Boolean)
    .join(" · ");
  return (
    <span className={`chip ${chip}`} title={why}>
      {label} {pct} %
    </span>
  );
}

async function toBase64(file: File): Promise<string> {
  const bytes = new Uint8Array(await file.arrayBuffer());
  let binary = "";
  for (let i = 0; i < bytes.length; i += 0x8000) binary += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(binary);
}

function ruleTarget(r: Pick<ImportRule, "action" | "template_id" | "analog_kind" | "digital_kind">): Target {
  if (r.action === "ignore") return "ignore";
  if (r.action === "analog_input") return r.analog_kind ? `a:${r.analog_kind}` : "";
  if (r.action === "digital_input") return r.digital_kind ? `d:${r.digital_kind}` : "";
  return r.template_id ? `t:${r.template_id}` : "";
}

function itemTarget(i: ImportPreviewItem): Target {
  return i.action ? ruleTarget({ ...i, action: i.action }) : "";
}

/** La fila da de alta algo (un equipo o una entrada de planta). */
const creates = (r: ImportPreviewItem) => r.action !== null && r.action !== "ignore";

function errorText(e: unknown): string {
  if (e instanceof ApiError && Array.isArray(e.details)) {
    const lines = (e.details as { id?: string; code?: string; message?: string }[])
      .slice(0, 8)
      .map((d) => `${d.id ?? d.code ?? ""}: ${d.message ?? ""}`);
    return `${e.message}: ${lines.join(" · ")}${e.details.length > 8 ? " …" : ""}`;
  }
  return describeError(e);
}

function TargetOptions(props: { templates: Template[]; aiKinds: string[]; diKinds: string[]; withIgnore: boolean }) {
  return (
    <>
      <optgroup label="Plantillas de equipo">
        {props.templates.map((t) => (
          <option key={t.id} value={`t:${t.id}`}>{t.name}</option>
        ))}
      </optgroup>
      <optgroup label="Entrada analógica de planta">
        {props.aiKinds.map((k) => (
          <option key={k} value={`a:${k}`}>{optionLabel("kind", k)}</option>
        ))}
      </optgroup>
      <optgroup label="Entrada digital de planta">
        {props.diKinds.map((k) => (
          <option key={k} value={`d:${k}`}>{optionLabel("kind", k)}</option>
        ))}
      </optgroup>
      {props.withIgnore && <option value="ignore">No importar</option>}
    </>
  );
}

export function EquipmentImportDialog(props: { onClose: () => void; onDone: () => void | Promise<void> }) {
  const [tab, setTab] = useState<Tab>("import");
  const [templates, setTemplates] = useState<Template[]>([]);
  const [aiKinds, setAiKinds] = useState<string[]>([]);
  const [diKinds, setDiKinds] = useState<string[]>([]);
  const [fluids, setFluids] = useState<string[]>([]);
  const [gases, setGases] = useState<string[]>([]);
  const [rules, setRules] = useState<ImportRule[]>([]);
  const [rulesDirty, setRulesDirty] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [info, setInfo] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const [file, setFile] = useState<File | null>(null);
  const [text, setText] = useState("");
  const [source, setSource] = useState<Source | null>(null);
  const [preview, setPreview] = useState<ImportPreview | null>(null);
  const [rows, setRows] = useState<ImportPreviewItem[]>([]);
  const [show, setShow] = useState<Show>("all");
  const [vision, setVision] = useState<VisionStatus | null>(null);
  const [noText, setNoText] = useState(false);

  useEffect(() => {
    api.templates().then(setTemplates).catch((e) => setError(describeError(e)));
    api.sensorKinds()
      .then((k) => setAiKinds(Object.entries(k).filter(([, i]) => i.plant_input).map(([kind]) => kind)))
      .catch((e) => setError(describeError(e)));
    api.digitalSensorKinds()
      .then((k) => setDiKinds(Object.entries(k).filter(([, i]) => i.plant_input).map(([kind]) => kind)))
      .catch((e) => setError(describeError(e)));
    api.importRules().then((r) => setRules(r.rules)).catch((e) => setError(describeError(e)));
    api.visionStatus().then(setVision).catch((e) => setError(describeError(e)));
    loadSchemas()
      .then((sc) => {
        setFluids(fieldsOf(schemaByKind(sc, "valve"), sc).find((x) => x.key === "fluid")?.options ?? []);
        setGases(fieldsOf(schemaByKind(sc, "gas_tank"), sc).find((x) => x.key === "gas")?.options ?? []);
      })
      .catch((e) => setError(describeError(e)));
  }, []);

  const kindOf = (templateId: string | null) => templates.find((t) => t.id === templateId)?.kind;
  const aiReady = isAiReady(vision);
  const aiWhyNot = whyNoAi(vision);


  async function runPreview(src: Source, reader: ImportReader = "text") {
    setBusy(true);
    setError(null);
    setInfo(null);
    setNoText(false);
    if (reader === "vision") setInfo("Leyendo el plano con IA… puede tardar un minuto.");
    try {
      const p = await api.importPreview(src, reader);
      setSource(src);
      setPreview(p);
      setRows(p.items);
      setInfo(null);
    } catch (e) {
      setInfo(null);
      setError(errorText(e));
      setNoText(e instanceof ApiError && e.code === "import_no_text");
    } finally {
      setBusy(false);
    }
  }

  async function previewFile(reader: ImportReader = "text") {
    if (!file) return;
    await runPreview({ file: { name: file.name, content_base64: await toBase64(file) } }, reader);
  }

  // --- filas de la vista previa ---
  function setRow(index: number, patch: Partial<ImportPreviewItem>) {
    setRows((rs) => rs.map((r, i) => (i === index ? { ...r, ...patch } : r)));
  }

  function changeTarget(index: number, target: Target) {
    const row = rows[index];
    if (target === "" || target === "ignore") {
      setRow(index, { action: target === "ignore" ? "ignore" : null, template_id: null, analog_kind: null, digital_kind: null, overrides: {}, selected: false });
      return;
    }
    if (target.startsWith("a:")) {
      setRow(index, { action: "analog_input", analog_kind: target.slice(2), digital_kind: null, template_id: null, overrides: {}, selected: !LOCKED.includes(row.status) });
      return;
    }
    if (target.startsWith("d:")) {
      setRow(index, { action: "digital_input", digital_kind: target.slice(2), analog_kind: null, template_id: null, overrides: {}, selected: !LOCKED.includes(row.status) });
      return;
    }
    const templateId = target.slice(2);
    // parámetros fijos (fluido, gas): los de la regla del tag o, si no, los de otra regla con esa plantilla
    const fromRule =
      rules.find((r) => r.code === row.rule_code && r.template_id === templateId) ??
      rules.find((r) => r.action === "template" && r.template_id === templateId);
    setRow(index, {
      action: "template",
      template_id: templateId,
      analog_kind: null,
      digital_kind: null,
      overrides: fromRule?.overrides ?? {},
      selected: !LOCKED.includes(row.status),
    });
  }

  const visible = useMemo(
    () =>
      rows
        .map((r, i) => ({ r, i }))
        .filter(({ r }) =>
          show === "all"
            ? true
            : show === "create"
              ? r.selected
              : show === "low"
                ? r.confidence < LOW
                : r.status !== "new" && r.status !== "ignored",
        ),
    [rows, show],
  );
  const multiPage = rows.some((r) => (r.page ?? 1) > 1);
  const chosen = rows.filter((r) => r.selected && r.id && creates(r));
  const allVisibleSelected = visible.length > 0 && visible.every(({ r }) => r.selected || LOCKED.includes(r.status) || !itemTarget(r) || r.action === "ignore");

  function toggleAll(on: boolean) {
    const idx = new Set(visible.map(({ i }) => i));
    setRows((rs) =>
      rs.map((r, i) =>
        idx.has(i) && !LOCKED.includes(r.status) && creates(r) ? { ...r, selected: on } : r,
      ),
    );
  }

  async function apply() {
    setBusy(true);
    setError(null);
    try {
      const items: ImportApplyItem[] = chosen.map((r) => ({
        id: r.id as string,
        name: r.name.trim() || r.tag,
        action: r.action as ImportApplyItem["action"],
        template_id: r.template_id,
        analog_kind: r.analog_kind,
        digital_kind: r.digital_kind,
        overrides: r.overrides,
      }));
      const res = await api.importApply(items);
      await props.onDone();
      const parts = [`${res.components} equipos`];
      if (res.analog_inputs) parts.push(`${res.analog_inputs} entradas analógicas`);
      if (res.digital_inputs) parts.push(`${res.digital_inputs} entradas digitales`);
      setInfo(`Creados ${parts.join(", ")}. Están sin conectar: conéctalos desde su ficha.`);
      if (source && preview?.reader === "text") {
        const p = await api.importPreview(source);
        setPreview(p);
        setRows(p.items);
      } else {
        // leído con IA: no se vuelve a llamar a la API; se marcan aquí los recién creados
        const created = new Set(res.created);
        setRows((rs) =>
          rs.map((r) =>
            r.id && created.has(r.id) ? { ...r, status: "exists", selected: false, message: "Creado" } : r,
          ),
        );
      }
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  // --- reglas ---
  function setRule(index: number, patch: Partial<ImportRule>) {
    setRules((rs) => rs.map((r, i) => (i === index ? { ...r, ...patch } : r)));
    setRulesDirty(true);
  }

  function setRuleTarget(index: number, target: Target) {
    if (target === "ignore") setRule(index, { action: "ignore", template_id: null, analog_kind: null, digital_kind: null, overrides: {} });
    else if (target.startsWith("a:")) setRule(index, { action: "analog_input", analog_kind: target.slice(2), digital_kind: null, template_id: null, overrides: {} });
    else if (target.startsWith("d:")) setRule(index, { action: "digital_input", digital_kind: target.slice(2), analog_kind: null, template_id: null, overrides: {} });
    else setRule(index, { action: "template", template_id: target.slice(2) || null, analog_kind: null, digital_kind: null, overrides: {} });
  }

  function addRule(code = "") {
    setRules((rs) => [
      ...rs,
      { code, match: "exact", action: "template", template_id: templates[0]?.id ?? null, analog_kind: null, digital_kind: null, overrides: {}, description: "" },
    ]);
    setRulesDirty(true);
    setTab("rules");
  }

  async function saveRules() {
    setBusy(true);
    setError(null);
    setInfo(null);
    try {
      const saved = await api.saveImportRules({ schema_version: 1, rules });
      setRules(saved.rules);
      setRulesDirty(false);
      setInfo("Reglas guardadas.");
      if (source && preview?.reader === "text") await runPreview(source);
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  async function resetRules() {
    setBusy(true);
    setError(null);
    try {
      setRules((await api.resetImportRules()).rules);
      setRulesDirty(false);
      setInfo("Reglas restablecidas a las de partida.");
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  function fluidCell(r: ImportRule, index: number): ReactNode {
    const kind = r.action === "template" ? kindOf(r.template_id) : undefined;
    const key = kind === "valve" ? "fluid" : kind === "gas_tank" || kind === "compressor" ? "gas" : null;
    if (!key) return <span className="hint">—</span>;
    const options = key === "fluid" ? fluids : gases;
    const value = (r.overrides[key] as string | undefined) ?? "";
    return (
      <select
        value={value}
        onChange={(e) => {
          const overrides: Record<string, Json> = { ...r.overrides };
          if (e.target.value) overrides[key] = e.target.value;
          else delete overrides[key];
          setRule(index, { overrides });
        }}
      >
        <option value="">de la plantilla</option>
        {options.map((o) => (
          <option key={o} value={o}>{optionLabel(key, o)}</option>
        ))}
      </select>
    );
  }

  const footer =
    tab === "import" ? (
      <>
        <button className="btn" onClick={props.onClose}>Cerrar</button>
        <button className="btn primary" disabled={busy || chosen.length === 0} onClick={() => void apply()}>
          Crear {chosen.length} equipos
        </button>
      </>
    ) : tab === "ai" ? (
      <button className="btn" onClick={props.onClose}>Cerrar</button>
    ) : tab === "rules" ? (
      <>
        <button className="btn" disabled={busy} onClick={() => void resetRules()}>Restablecer reglas de partida</button>
        <button className="btn" onClick={() => addRule()}>Añadir regla</button>
        <button className="btn primary" disabled={busy || !rulesDirty} onClick={() => void saveRules()}>Guardar reglas</button>
      </>
    ) : (
      <button className="btn primary" onClick={props.onClose}>Cerrar</button>
    );

  return (
    <Modal wide title="Importar equipos desde un listado o un P&ID" onClose={props.onClose} footer={footer}>
      <div className="help">
        <Tabs tabs={TABS} active={tab} onChange={setTab} />
        <div className="help-body import-body">
          {error && <Message kind="err">{error}</Message>}
          {info && <Message kind="okmsg">{info}</Message>}

          {tab === "import" && (
            <>
              <div className="import-src">
                <div>
                  <b>Fichero</b>{" "}
                  <input
                    type="file"
                    accept=".xlsx,.csv,.txt,.tsv,.dxf,.pdf,.png,.jpg,.jpeg,.webp,.gif"
                    onChange={(e) => {
                      setFile(e.target.files?.[0] ?? null);
                      setNoText(false);
                    }}
                  />
                  <button className="btn" disabled={!file || busy} onClick={() => void previewFile()}>Vista previa</button>{" "}
                  <button
                    className={`btn${noText && aiReady ? " primary" : ""}`}
                    disabled={!file || busy || !aiReady || !AI_FILES.test(file.name)}
                    title={aiWhyNot || "Envía el plano a la API de Anthropic con tu API key y propone los tags que ve"}
                    onClick={() => void previewFile("vision")}
                  >
                    Leer con IA
                  </button>
                  <p className="hint">
                    Listado de equipos (.xlsx, .csv), plano DXF o <b>P&ID en PDF</b> (se lee su texto, sin red). Un PDF escaneado
                    o una imagen se leen con <b>Leer con IA</b> (opcional; envía el plano a Anthropic).
                  </p>
                  {noText && !aiReady && (
                    <Message kind="warnmsg">
                      Este plano no tiene texto. Puedes activar el lector con IA en la pestaña «Lector con IA» o usar el listado
                      de equipos.
                    </Message>
                  )}
                </div>
                <div>
                  <b>o texto pegado</b>
                  <textarea rows={3} value={text} onChange={(e) => setText(e.target.value)} placeholder="Pega aquí el texto copiado de un PDF del P&ID (Ctrl+A, Ctrl+C)" />
                  <button className="btn" disabled={!text.trim() || busy} onClick={() => void runPreview({ text })}>Vista previa del texto</button>
                </div>
              </div>

              {preview && (
                <>
                  <p className="hint">
                    <b>{preview.source}</b>: {preview.detail}. {preview.items.length} tags · {preview.counts.new} nuevos ·{" "}
                    {preview.counts.exists} ya existen · {preview.counts.duplicate} repetidos · {preview.counts.unknown} sin regla
                    {preview.counts.invalid ? ` · ${preview.counts.invalid} no válidos` : ""}
                    {preview.low_confidence ? ` · ${preview.low_confidence} con confianza baja` : ""}
                  </p>
                  {preview.reader === "vision" && (
                    <Message kind="warnmsg">
                      Tags propuestos por la IA: revisa cada fila (tag, tipo y nombre) antes de crear los equipos.
                    </Message>
                  )}
                  {preview.warnings.map((w) => <Message key={w} kind="warnmsg">{w}</Message>)}
                  {Object.keys(preview.unknown_codes).length > 0 && (
                    <p className="hint">
                      Códigos sin regla:{" "}
                      {Object.entries(preview.unknown_codes).slice(0, 20).map(([code, n]) => (
                        <button key={code} className="chip warn chip-btn" title={`Crear una regla para ${code}`} onClick={() => addRule(code)}>
                          {code} ({n}) +
                        </button>
                      ))}
                    </p>
                  )}
                  <div className="import-tools">
                    <label><input type="radio" checked={show === "all"} onChange={() => setShow("all")} /> Todos</label>
                    <label><input type="radio" checked={show === "create"} onChange={() => setShow("create")} /> Solo los que se crearán</label>
                    <label><input type="radio" checked={show === "problems"} onChange={() => setShow("problems")} /> Solo los que no se crearán</label>
                    <label><input type="radio" checked={show === "low"} onChange={() => setShow("low")} /> Solo confianza baja (revisar)</label>
                  </div>
                  <div className="grid-wrap import-grid">
                    <table className="grid">
                      <thead>
                        <tr>
                          <th className="num">
                            <input type="checkbox" checked={allVisibleSelected} onChange={(e) => toggleAll(e.target.checked)} title="Marcar/desmarcar los visibles" />
                          </th>
                          <th>Tag</th>
                          <th>ID</th>
                          <th>Nombre</th>
                          <th>Tipo de equipo</th>
                          <th>Confianza</th>
                          <th>Estado</th>
                        </tr>
                      </thead>
                      <tbody>
                        {visible.map(({ r, i }) => {
                          const locked = LOCKED.includes(r.status);
                          const target = itemTarget(r);
                          return (
                            <tr key={i}>
                              <td className="c">
                                <input
                                  type="checkbox"
                                  checked={r.selected}
                                  disabled={locked || !target || target === "ignore"}
                                  onChange={(e) => setRow(i, { selected: e.target.checked })}
                                />
                              </td>
                              <td className="mono">
                                {r.tag}
                                {(r.hint || (multiPage && r.page)) && (
                                  <div className="hint import-hint">
                                    {[r.hint, multiPage && r.page ? `pág. ${r.page}` : ""].filter(Boolean).join(" · ")}
                                  </div>
                                )}
                              </td>
                              <td className="mono">{r.id ?? "—"}</td>
                              <td>
                                <input value={r.name} maxLength={80} disabled={locked} onChange={(e) => setRow(i, { name: e.target.value })} />
                              </td>
                              <td>
                                <select value={target} disabled={locked} onChange={(e) => changeTarget(i, e.target.value)}>
                                  <option value="">— sin tipo —</option>
                                  <TargetOptions templates={templates} aiKinds={aiKinds} diKinds={diKinds} withIgnore />
                                </select>
                              </td>
                              <td className="c">
                                <Confidence item={r} />
                              </td>
                              <td>
                                <span className={`chip ${STATUS[r.status].chip}`}>{STATUS[r.status].label}</span>{" "}
                                <span className="hint">{r.message}</span>
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                  <p className="hint">
                    Se crean todos los marcados o ninguno (si alguno falla, no se crea nada). Los equipos que ya existen no se tocan.
                    Las filas con confianza baja salen desmarcadas: revísalas y márcalas si son correctas.
                  </p>
                </>
              )}
            </>
          )}

          {tab === "rules" && (
            <>
              <p className="hint">
                Cada regla asocia el código de letras del tag (XV en <code>03-XV-101</code>) con un tipo de equipo de la app.
                «Empieza por» sirve para familias (F → FV, FCV…). «Contiene» busca el texto en cualquier parte del tag (letras, números,
                «-» o «_», p. ej. <code>H2</code> o <code>-HP-</code>). Orden: exacto, luego empieza por y, si ningún grupo de letras
                tiene regla, contiene; en «empieza por» y «contiene» gana el texto más largo.
              </p>
              <div className="grid-wrap import-grid">
                <table className="grid">
                  <thead>
                    <tr>
                      <th>Código</th>
                      <th>Coincidencia</th>
                      <th>Tipo de equipo</th>
                      <th>Fluido / gas</th>
                      <th>Descripción</th>
                      <th />
                    </tr>
                  </thead>
                  <tbody>
                    {rules.map((r, i) => (
                      <tr key={i}>
                        <td>
                          <input
                            className="mono rule-code"
                            value={r.code}
                            maxLength={r.match === "contains" ? 20 : 10}
                            onChange={(e) => setRule(i, { code: e.target.value.toUpperCase().replace(r.match === "contains" ? /[^A-Z0-9_-]/g : /[^A-Z]/g, "") })}
                          />
                        </td>
                        <td>
                          <select
                            value={r.match}
                            onChange={(e) => {
                              const match = e.target.value as ImportRule["match"];
                              // «exacto» y «empieza por» comparan grupos de letras: se quitan números y guiones
                              const code = match === "contains" ? r.code : r.code.replace(/[^A-Z]/g, "").slice(0, 10);
                              setRule(i, { match, code });
                            }}
                          >
                            <option value="exact">Exacto</option>
                            <option value="prefix">Empieza por</option>
                            <option value="contains">Contiene</option>
                          </select>
                        </td>
                        <td>
                          <select value={ruleTarget(r)} onChange={(e) => setRuleTarget(i, e.target.value)}>
                            <TargetOptions templates={templates} aiKinds={aiKinds} diKinds={diKinds} withIgnore />
                          </select>
                        </td>
                        <td>{fluidCell(r, i)}</td>
                        <td>
                          <input value={r.description} maxLength={120} onChange={(e) => setRule(i, { description: e.target.value })} />
                        </td>
                        <td className="c">
                          <button
                            className="icon-btn"
                            title="Quitar la regla"
                            onClick={() => {
                              setRules((rs) => rs.filter((_, k) => k !== i));
                              setRulesDirty(true);
                            }}
                          >
                            ×
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <p className="hint">
                Las plantillas propias (con tus caudales, volúmenes, carreras…) también sirven como destino. Las reglas se guardan en el
                equipo (import_rules.json) y se aplican en la próxima vista previa.
              </p>
            </>
          )}

          {tab === "ai" && <AiSettingsPanel onStatus={setVision} />}

          {tab === "help" && <ImportHelp />}
        </div>
      </div>
    </Modal>
  );
}

export function ImportHelp() {
  return (
    <>
      <h4>Qué se puede importar</h4>
      <ul>
        <li>
          <b>Listado de equipos</b> en Excel (.xlsx) o CSV: se busca la columna del tag por su cabecera (Tag, Tag No., Equipo,
          Item, Código…) y, si existe, la de descripción (Descripción, Servicio, Denominación…), que pasa a ser el nombre.
          Sin cabecera reconocible se usa la columna con más valores con forma de tag.
        </li>
        <li>
          <b>Lista exportada de la herramienta P&ID</b> (AVEVA, SmartPlant, AutoCAD Plant 3D…): exporta el informe de
          equipos/válvulas a Excel o CSV e impórtalo como un listado.
        </li>
        <li>
          <b>Plano DXF</b> (ASCII): se leen los textos y los atributos de los bloques. Si la burbuja guarda letras y número en
          atributos distintos (XV + 101) se unen como XV-101. Un DWG hay que guardarlo antes como DXF.
        </li>
        <li>
          <b>P&ID en PDF</b> exportado de la herramienta CAD (AutoCAD, Plant 3D, SmartPlant…): se lee su texto con su posición,
          sin red. Las burbujas de instrumento con letras y número en dos líneas (FT encima de 101) se unen como FT-101, y los
          textos del cajetín (número de plano, revisión) bajan de confianza. Los números de línea (2"-W-1001-A1A) se descartan.
        </li>
        <li>
          <b>PDF escaneado o imagen</b> (PNG, JPEG): no tiene texto. Se puede leer con <b>Leer con IA</b> si lo activas en
          la pestaña «Lector con IA» con tu API key de Anthropic (opcional). Si no, usa el listado o el DXF.
        </li>
      </ul>
      <h4>Confianza</h4>
      <p>
        Cada fila muestra una confianza (alta ≥ 80 %, media ≥ 50 %, baja): cómo de claro es el tag (forma ISA como 03-XV-101,
        burbuja unida, texto suelto, cajetín; o lo que indica la IA, como mucho 90 %) por cómo encaja la regla (exacta 100 %,
        empieza por 90 %, contiene 80 %, sin regla 50 %). Las filas con confianza baja salen <b>desmarcadas</b>: usa el filtro
        «Solo confianza baja» para revisarlas. Pasa el ratón por la confianza para ver el motivo.
      </p>
      <h4>Pasos</h4>
      <ol>
        <li>En <b>Reglas tag → equipo</b>, revisa qué tipo de equipo corresponde a cada código (XV → válvula on/off, HPS → depósito de gas…) y el fluido o gas fijo. La coincidencia puede ser <b>exacta</b>, <b>empieza por</b> o <b>contiene</b> (el texto en cualquier parte del tag; se usa si ninguna exacta o «empieza por» encaja). Guarda.</li>
        <li>En <b>Importar</b>, elige el fichero o pega el texto y pulsa <b>Vista previa</b> (o <b>Leer con IA</b> para un plano escaneado).</li>
        <li>Revisa la tabla: puedes cambiar el nombre o el tipo de cada fila y desmarcar las que no quieras. Revisa sobre todo las de confianza baja. Los códigos sin regla aparecen arriba; pulsa uno para crear su regla.</li>
        <li>Pulsa <b>Crear N equipos</b>. Se crean todos o ninguno, sin tocar los existentes.</li>
        <li>Los equipos quedan <b>sin conectar</b> (aviso «suelto») y con los parámetros de su plantilla: ajústalos y conéctalos desde su ficha. Sus señales aparecen ya en <b>Mapping PLC</b>, sin mapear.</li>
      </ol>
      <p className="hint">
        El ID del equipo es el tag; los caracteres no permitidos (espacios, «/», «.») pasan a «-». Los instrumentos (PT, TT…) se
        pueden importar como entradas analógicas de planta y los contactos (ZS, HS…) como entradas digitales, con una regla de ese tipo; por defecto no hay regla para ellos.
      </p>
    </>
  );
}

export function ImportAiHelp() {
  return (
    <>
      <p>
        El <b>lector con IA</b> es opcional y está <b>desactivado por defecto</b>. Sirve para P&ID escaneados o en imagen, que no
        tienen texto. Un PDF exportado del CAD se lee sin IA ni red.
      </p>
      <ol>
        <li>Crea una API key en console.anthropic.com (API Keys). El uso se factura en tu cuenta de Anthropic.</li>
        <li>
          En <b>Equipos → Importar… → Lector con IA</b>, marca <b>Activar el lector con IA</b>, pega la API key y pulsa{" "}
          <b>Guardar API key</b> (va al almacén de credenciales del sistema y no se vuelve a mostrar). Guarda los ajustes.
        </li>
        <li>
          Ajustes: <b>modelo</b> (por defecto claude-opus-5-5), <b>esfuerzo</b> (medio recomendado), <b>páginas como máximo</b>{" "}
          y <b>zonas por página</b>: cada página se divide en zonas (2×2 por defecto) para que los textos pequeños se lean bien.
          Cada zona es una llamada a la API.
        </li>
        <li>
          En <b>Importar</b>, elige el PDF o la imagen y pulsa <b>Leer con IA</b>. Tarda de segundos a un par de minutos según
          páginas y zonas.
        </li>
        <li>
          Revisa la vista previa: la IA propone tag, símbolo («IA: válvula de bola») y texto de servicio como nombre. Su
          confianza nunca pasa del 90 %. Corrige lo necesario y pulsa <b>Crear N equipos</b>.
        </li>
      </ol>
      <p className="hint">
        Las imágenes del plano salen del equipo hacia la API de Anthropic: úsalo solo si la política de tu empresa lo permite.
        Para quitarlo, desmarca «Activar» y pulsa <b>Borrar API key</b>.
      </p>
    </>
  );
}
