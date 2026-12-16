import { useEffect, useState } from "react";
import { ApiError, api, describeError } from "./api";
import { Message } from "./components";
import type { VisionSettings, VisionStatus } from "./types";

function errorText(e: unknown): string {
  return e instanceof ApiError ? e.message : describeError(e);
}

/** El lector con IA se puede usar: activado, con API key y con el SDK instalado. */
export function aiReady(v: VisionStatus | null): boolean {
  return !!v?.settings.enabled && v.has_api_key && v.sdk_available;
}

/** Por qué no se puede usar la IA (vacío si se puede). */
export function aiWhyNot(v: VisionStatus | null, where = "en «Lector con IA»"): string {
  if (!v) return "";
  if (!v.settings.enabled) return `Actívala ${where}`;
  if (!v.has_api_key) return `Falta la API key (${where})`;
  if (!v.sdk_available) return "Falta la librería anthropic en esta instalación";
  return "";
}

/**
 * Ajustes del lector con IA (opcional): activar, modelo, esfuerzo, zonas y API key de Anthropic.
 * Lo comparten el importador de equipos y la vista SCADA (mismos ajustes y misma API key).
 */
export function AiSettingsPanel(props: { onStatus?: (v: VisionStatus) => void; showPages?: boolean }) {
  const [vision, setVision] = useState<VisionStatus | null>(null);
  const [draft, setDraft] = useState<VisionSettings | null>(null);
  const [apiKey, setApiKey] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [info, setInfo] = useState<string | null>(null);
  const showPages = props.showPages ?? true;
  const { onStatus } = props;

  function show(v: VisionStatus) {
    setVision(v);
    setDraft(v.settings);
    onStatus?.(v);
  }

  useEffect(() => {
    api.visionStatus().then(show).catch((e) => setError(errorText(e)));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function call(fn: () => Promise<VisionStatus>, done: string) {
    setBusy(true);
    setError(null);
    setInfo(null);
    try {
      show(await fn());
      setInfo(done);
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  if (!vision || !draft) return error ? <Message kind="err">{error}</Message> : <p className="hint">Cargando…</p>;
  const dirty = JSON.stringify(draft) !== JSON.stringify(vision.settings);
  return (
    <>
      <Message kind="warnmsg">
        Opcional y desactivado por defecto. Al usar la IA, las páginas del plano se envían como imágenes a la API de
        Anthropic con <b>tu</b> API key (se factura en tu cuenta). No lo uses con planos confidenciales si tu empresa no lo
        permite. Un PDF exportado del CAD (con texto) se lee sin IA ni red.
      </Message>
      {error && <Message kind="err">{error}</Message>}
      {info && <Message kind="okmsg">{info}</Message>}
      <div className="ai-form">
        <label>
          <input type="checkbox" checked={draft.enabled} onChange={(e) => setDraft({ ...draft, enabled: e.target.checked })} />{" "}
          Activar el lector con IA
        </label>
        <label>
          Modelo
          <input value={draft.model} onChange={(e) => setDraft({ ...draft, model: e.target.value.trim() })} />
        </label>
        <label>
          Esfuerzo
          <select value={draft.effort} onChange={(e) => setDraft({ ...draft, effort: e.target.value as VisionSettings["effort"] })}>
            <option value="low">Bajo (más rápido y barato)</option>
            <option value="medium">Medio (recomendado)</option>
            <option value="high">Alto (planos difíciles)</option>
          </select>
        </label>
        {showPages && (
          <label>
            Páginas como máximo
            <input type="number" min={1} max={20} value={draft.max_pages} onChange={(e) => setDraft({ ...draft, max_pages: Number(e.target.value) })} />
          </label>
        )}
        <label>
          Zonas por página
          <select value={draft.grid} onChange={(e) => setDraft({ ...draft, grid: Number(e.target.value) })}>
            <option value={1}>1 (página entera)</option>
            <option value={2}>2×2 (recomendado)</option>
            <option value={3}>3×3 (planos A0/A1 muy densos)</option>
          </select>
        </label>
      </div>
      <p className="hint">
        Cada zona es una llamada a la API
        {showPages
          ? `: ${draft.max_pages} pág. × ${draft.grid * draft.grid} zonas = hasta ${draft.max_pages * draft.grid * draft.grid} llamadas por lectura`
          : ` (${draft.grid * draft.grid} por página)`}
        . Más zonas leen mejor los textos pequeños.
      </p>
      <div className="import-tools">
        <button
          className="btn primary"
          disabled={busy || !dirty}
          onClick={() => void call(() => api.saveVision(draft), "Ajustes del lector con IA guardados.")}
        >
          Guardar ajustes
        </button>
      </div>
      <h4>API key de Anthropic</h4>
      <p>
        Estado: {vision.has_api_key ? <span className="chip ok">guardada</span> : <span className="chip warn">sin API key</span>}{" "}
        <span className="hint">Se guarda en el almacén de credenciales del sistema y nunca se muestra.</span>
      </p>
      {vision.key_store_error && <Message kind="err">{vision.key_store_error}</Message>}
      <div className="import-tools">
        <input type="password" autoComplete="off" placeholder="sk-ant-…" value={apiKey} onChange={(e) => setApiKey(e.target.value.trim())} />
        <button
          className="btn"
          disabled={busy || apiKey.length < 20}
          onClick={() =>
            void call(async () => {
              const v = await api.setVisionKey(apiKey);
              setApiKey("");
              return v;
            }, "API key guardada.")
          }
        >
          Guardar API key
        </button>
        <button className="btn" disabled={busy || !vision.has_api_key} onClick={() => void call(api.deleteVisionKey, "API key borrada.")}>
          Borrar API key
        </button>
      </div>
      {!vision.sdk_available && <Message kind="warnmsg">Falta la librería anthropic en esta instalación: pip install anthropic.</Message>}
      {!vision.pdf_available && <Message kind="warnmsg">Falta la librería pypdfium2: los PDF no se pueden leer.</Message>}
      <p className="hint">
        La API key se crea en console.anthropic.com (API Keys). La IA solo propone: nada se crea ni se mueve sin que lo
        veas, y puedes corregirlo.
      </p>
    </>
  );
}
