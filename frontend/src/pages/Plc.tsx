import { useCallback, useEffect, useRef, useState } from "react";
import { api, describeError } from "../api";
import { Filter, HeadField, Message, Modal } from "../components";
import { PlcHelp } from "./PlcHelp";
import { OpcUaSecurityPanel } from "./OpcUaSecurity";
import type { OpcUaMode, OpcUaPolicy, PlcSettings, PlcStatus } from "../types";

interface Form {
  useS7: boolean;
  host: string;
  rack: string;
  slot: string;
  s7port: string;
  useOpc: boolean;
  url: string;
  username: string;
  passwordEnv: string; // compatibilidad: ya no se edita en pantalla, se conserva si existía
  secPolicy: OpcUaPolicy;
  secMode: OpcUaMode;
  useSim: boolean;
  instance: string;
  apiDll: string;
  timeout: string;
  reconnect: string;
  poll: string;
  stale: string;
  policy: "hold" | "safe_state";
}

function toForm(c: PlcSettings): Form {
  return {
    useS7: c.s7 !== null,
    host: c.s7?.host ?? "",
    rack: String(c.s7?.rack ?? 0),
    slot: String(c.s7?.slot ?? 1),
    s7port: String(c.s7?.port ?? 102),
    useOpc: c.opcua !== null,
    url: c.opcua?.url ?? "",
    username: c.opcua?.username ?? "",
    passwordEnv: c.opcua?.password_env ?? "",
    secPolicy: c.opcua?.security_policy ?? "None",
    secMode: c.opcua?.security_mode ?? "None",
    useSim: c.plcsim !== null,
    instance: c.plcsim?.instance ?? "",
    apiDll: c.plcsim?.api_dll ?? "",
    timeout: String(c.timeout_s),
    reconnect: String(c.reconnect_s),
    poll: String(c.poll_s),
    stale: String(c.stale_after_s),
    policy: c.on_comm_loss,
  };
}

function toSettings(f: Form): PlcSettings {
  return {
    s7: f.useS7
      ? { host: f.host.trim(), rack: Number(f.rack), slot: Number(f.slot), port: Number(f.s7port) }
      : null,
    opcua: f.useOpc
      ? {
          url: f.url.trim(),
          username: f.username.trim() || null,
          // solo se conserva una variable ITWIN_OPCUA_* (la contraseña va al almacén del sistema)
          password_env: /^ITWIN_OPCUA_[A-Z0-9_]+$/.test(f.passwordEnv.trim()) ? f.passwordEnv.trim() : null,
          security_policy: f.secPolicy,
          security_mode: f.secMode,
        }
      : null,
    plcsim: f.useSim ? { instance: f.instance.trim(), api_dll: f.apiDll.trim() || null } : null,
    timeout_s: Number(f.timeout),
    reconnect_s: Number(f.reconnect),
    poll_s: Number(f.poll),
    stale_after_s: Number(f.stale),
    on_comm_loss: f.policy,
  };
}

const NAMES: Record<string, string> = { s7: "S7comm", opcua: "OPC UA", plcsim: "PLCSIM Advanced" };

export function PlcPage() {
  const [status, setStatus] = useState<PlcStatus | null>(null);
  const [form, setForm] = useState<Form | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [info, setInfo] = useState<string | null>(null);
  const [firstErrors, setFirstErrors] = useState<Record<string, string>>({});
  const [confirmWrite, setConfirmWrite] = useState(false);
  const [writable, setWritable] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [password, setPassword] = useState("");
  const [pwStored, setPwStored] = useState<boolean | null>(null);
  const [help, setHelp] = useState(false);
  const alive = useRef(true);

  const poll = useCallback(async () => {
    try {
      const s = await api.plc();
      if (alive.current) setStatus(s);
    } catch (e) {
      if (alive.current) setError(describeError(e));
    }
  }, []);

  const loadForm = useCallback(async () => {
    try {
      const c = await api.plcConfig();
      if (alive.current) setForm(toForm(c));
    } catch (e) {
      if (alive.current) setError(describeError(e));
    }
  }, []);

  useEffect(() => {
    alive.current = true;
    void loadForm();
    void poll();
    const timer = setInterval(() => void poll(), 1000);
    return () => {
      alive.current = false;
      clearInterval(timer);
    };
  }, [poll, loadForm]);

  const connected = status?.connected ?? false;
  const credUrl = form?.useOpc ? form.url.trim() : "";
  const credUser = form?.useOpc ? form.username.trim() : "";

  // ¿Hay contraseña guardada para este servidor y usuario? (la API nunca la devuelve)
  useEffect(() => {
    setPwStored(null);
    if (!credUrl.startsWith("opc.tcp://") || !credUser) return;
    let cancelled = false;
    const timer = setTimeout(() => {
      api
        .opcuaCredential(credUrl, credUser)
        .then((c) => !cancelled && setPwStored(c.stored))
        .catch(() => !cancelled && setPwStored(null));
    }, 300);
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [credUrl, credUser]);
  const set = <K extends keyof Form>(key: K, value: Form[K]) =>
    setForm((f) => (f ? { ...f, [key]: value } : f));

  async function run(action: () => Promise<void>) {
    setBusy(true);
    setError(null);
    setInfo(null);
    try {
      await action();
    } catch (e) {
      setError(describeError(e));
    } finally {
      setBusy(false);
      await poll();
    }
  }

  const save = () =>
    run(async () => {
      if (!form) return;
      await api.savePlcConfig(toSettings(form));
      setInfo("Configuración guardada.");
    });

  const connect = () =>
    run(async () => {
      if (!form) return;
      await api.savePlcConfig(toSettings(form)); // conecta con lo que se ve en pantalla
      const result = await api.plcConnect();
      setFirstErrors(result.first_connection_errors);
      setStatus(result.status);
    });

  const disconnect = () =>
    run(async () => {
      await api.plcDisconnect();
      setFirstErrors({});
      await loadForm();
    });

  const savePassword = () =>
    run(async () => {
      const c = await api.saveOpcuaCredential(credUrl, credUser, password);
      setPassword("");
      setPwStored(c.stored);
      setInfo(`Contraseña guardada para ${credUser} en ${credUrl}.`);
    });

  const deletePassword = () =>
    run(async () => {
      const c = await api.deleteOpcuaCredential(credUrl, credUser);
      setPwStored(c.stored);
      setInfo(`Contraseña borrada para ${credUser} en ${credUrl}.`);
    });

  async function askWrite() {
    try {
      const m = await api.mapping();
      setWritable(
        m.mapping.mappings.filter(
          (x) => x.enabled && x.direction === "twin_to_plc" && x.access === "write_allowed",
        ).length,
      );
    } catch {
      setWritable(null);
    }
    setConfirmWrite(true);
  }

  const link = status?.link ?? null;
  const lost = link?.comm_lost ?? [];
  const num = (key: keyof Form, label: string, hint?: string) => (
    <Filter label={label}>
      <input
        value={String(form?.[key] ?? "")}
        disabled={connected}
        title={hint}
        onChange={(e) => set(key, e.target.value as never)}
      />
    </Filter>
  );

  return (
    <div className="stack">
      <div className="panel-title">Conexión con el PLC</div>
      <div className="head-grid">
        <HeadField label="Estado">
          {!connected ? "Desconectado" : lost.length ? `Sin comunicación (${lost.join(", ")})` : "Conectado"}
        </HeadField>
        <HeadField label="Escritura al PLC">
          <span className={`chip ${status?.write_enabled ? "faulted" : ""}`}>
            {status?.write_enabled ? "HABILITADA" : "vetada"}
          </span>
        </HeadField>
        <HeadField label="Pasadas">{link?.cycles ?? "—"}</HeadField>
        <HeadField label="Ciclo">{link?.cycle_ms != null ? `${link.cycle_ms.toFixed(1)} ms` : "—"}</HeadField>
        <HeadField label="Última lectura">
          {link?.last_read_age_s != null ? `hace ${link.last_read_age_s.toFixed(2)} s` : "—"}
        </HeadField>
        <HeadField label="Si falla el enlace">
          {status?.config.on_comm_loss === "safe_state" ? "Estado seguro" : "Mantener órdenes"}
        </HeadField>
      </div>

      <div className="toolbar">
        <button className="btn primary" disabled={busy || connected || !form} onClick={() => void connect()}>
          Conectar
        </button>
        <button className="btn" disabled={busy || !connected} onClick={() => void disconnect()}>
          Desconectar
        </button>
        <span className="sep" />
        {status?.write_enabled ? (
          <button className="btn danger" disabled={busy} onClick={() => void run(async () => void (await api.plcWriteEnabled(false)))}>
            Vetar escritura
          </button>
        ) : (
          <button className="btn" disabled={busy || !connected} onClick={() => void askWrite()}>
            Habilitar escritura…
          </button>
        )}
        <span className="info">La escritura se veta sola al desconectar y nunca se guarda.</span>
      </div>

      {help && <PlcHelp onClose={() => setHelp(false)} />}

      {error && <Message kind="err">{error}</Message>}
      {info && <Message kind="okmsg">{info}</Message>}
      {status?.mapping_changed && (
        <Message kind="warnmsg">El mapping cambió desde que se conectó: desconecta y vuelve a conectar para aplicarlo.</Message>
      )}
      {link?.fatal && <Message kind="err">Error interno del enlace: {link.fatal}</Message>}
      {Object.entries(firstErrors).map(([t, msg]) => (
        <Message key={t} kind="warnmsg">
          {NAMES[t] ?? t}: no se pudo conectar a la primera ({msg}). El enlace sigue reintentando.
        </Message>
      ))}

      <div className="cols">
        <div className="card">
          <h4>Configuración {connected && "(desconecta para editar)"}</h4>
          {form && (
            <div className="sform">
              <label className="hint check">
                <input type="checkbox" checked={form.useS7} disabled={connected} onChange={(e) => set("useS7", e.target.checked)} />
                S7comm (marcas y DB)
                {status && !status.libraries.s7 && " · falta python-snap7"}
              </label>
              {form.useS7 && (
                <>
                  {num("host", "Host / IP")}
                  {num("rack", "Rack")}
                  {num("slot", "Slot")}
                  {num("s7port", "Puerto")}
                </>
              )}
              <label className="hint check">
                <input type="checkbox" checked={form.useOpc} disabled={connected} onChange={(e) => set("useOpc", e.target.checked)} />
                OPC UA
                {status && !status.libraries.opcua && " · falta asyncua"}
              </label>
              {form.useOpc && (
                <>
                  {num("url", "URL", "opc.tcp://host:puerto")}
                  {num("username", "Usuario", "opcional")}
                  {credUser && (
                    <>
                      <Filter label="Contraseña">
                        <input
                          type="password"
                          autoComplete="new-password"
                          value={password}
                          placeholder={pwStored ? "•••••• guardada (escribe para cambiarla)" : "sin guardar"}
                          onChange={(e) => setPassword(e.target.value)}
                        />
                      </Filter>
                      <div className="tab-actions">
                        <span className="hint">
                          {pwStored === null
                            ? "Indica una URL opc.tcp:// válida"
                            : pwStored
                              ? "Guardada para este servidor y usuario"
                              : "No hay contraseña guardada para este servidor y usuario"}
                        </span>
                        <button className="btn" disabled={busy || !pwStored} onClick={() => void deletePassword()}>
                          Borrar
                        </button>
                        <button
                          className="btn"
                          disabled={busy || !password || !credUrl.startsWith("opc.tcp://")}
                          onClick={() => void savePassword()}
                        >
                          Guardar contraseña
                        </button>
                      </div>
                      <p className="hint">
                        Se guarda cifrada en el almacén de credenciales del sistema (en Windows, el
                        Administrador de credenciales), una por servidor y usuario. Nunca se escribe
                        en los ficheros del proyecto ni se puede leer desde la app.
                      </p>
                    </>
                  )}
                  <OpcUaSecurityPanel
                    url={credUrl}
                    policy={form.secPolicy}
                    mode={form.secMode}
                    hasUser={!!credUser}
                    disabled={connected}
                    onChange={(p, m) => setForm((f) => (f ? { ...f, secPolicy: p, secMode: m } : f))}
                  />
                </>
              )}
              <label className="hint check">
                <input type="checkbox" checked={form.useSim} disabled={connected} onChange={(e) => set("useSim", e.target.checked)} />
                PLCSIM Advanced (Windows)
                {status && !status.libraries.plcsim && " · no disponible (Windows + pythonnet)"}
              </label>
              {form.useSim && (
                <>
                  {num("instance", "Instancia", "Nombre en el Control Panel de PLCSIM")}
                  {num("apiDll", "DLL de la API", "vacío = versión instalada más reciente")}
                </>
              )}
              <p className="hint">Tiempos</p>
              {num("timeout", "Timeout (s)")}
              {num("reconnect", "Espera reconexión (s)")}
              {num("poll", "Sondeo (s)")}
              {num("stale", "Lectura caduca (s)")}
              <Filter label="Si falla el enlace">
                <select value={form.policy} disabled={connected} onChange={(e) => set("policy", e.target.value as Form["policy"])}>
                  <option value="hold">Mantener las últimas órdenes</option>
                  <option value="safe_state">Estado seguro (como pérdida de alimentación)</option>
                </select>
              </Filter>
              <div className="tab-actions" style={{ marginTop: 8 }}>
                <button className="btn" title="Cómo configurar cada conexión" onClick={() => setHelp(true)}>
                  ⓘ Cómo configurar
                </button>
                <button className="btn" disabled={busy || connected} onClick={() => void loadForm()}>Descartar</button>
                <button className="btn primary" disabled={busy || connected} onClick={() => void save()}>Guardar</button>
              </div>
            </div>
          )}
        </div>

        <div className="card">
          <h4>Transportes</h4>
          <div className="grid-wrap">
            <table className="grid">
              <thead><tr><th className="num" /><th>Transporte</th><th>Enlace</th><th>Último error</th></tr></thead>
              <tbody>
                {link &&
                  Object.entries(link.transports).map(([name, t], i) => (
                    <tr key={name}>
                      <td className="num">{i + 1}</td>
                      <td>{NAMES[name] ?? name}</td>
                      <td className="c">
                        <span className={`chip ${t.connected ? "running" : "faulted"}`}>
                          {t.connected ? "conectado" : "sin enlace"}
                        </span>
                      </td>
                      <td>{t.last_error ?? ""}</td>
                    </tr>
                  ))}
              </tbody>
            </table>
            {!link && <div className="empty">Sin conexión. Configura y pulsa Conectar.</div>}
          </div>
          <p className="hint">
            Se conectan solo los transportes que usa el mapping activo. Los valores de rack, slot,
            puertos y NodeId los defines tú; aquí no hay valores por defecto de PLC.
          </p>
        </div>
      </div>

      {confirmWrite && (
        <Modal
          title="Habilitar escritura al PLC"
          onClose={() => setConfirmWrite(false)}
          footer={
            <>
              <button className="btn" onClick={() => setConfirmWrite(false)}>Cancelar</button>
              <button
                className="btn danger"
                onClick={() => {
                  setConfirmWrite(false);
                  void run(async () => void (await api.plcWriteEnabled(true)));
                }}
              >
                Habilitar escritura
              </button>
            </>
          }
        >
          <p style={{ marginTop: 0 }}>
            El gemelo escribirá en el PLC las medidas simuladas de las señales con acceso «escritura
            autorizada» en el mapping
            {writable !== null && ` (${writable} ahora)`}. Solo durante esta conexión.
          </p>
          <p className="hint">
            El PLC conserva el control, los enclavamientos y la seguridad: comprueba que esas
            direcciones no alimentan lógica real de la instalación.
          </p>
        </Modal>
      )}
    </div>
  );
}
