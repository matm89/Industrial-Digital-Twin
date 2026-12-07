import { useCallback, useEffect, useState } from "react";
import { api, describeError } from "../api";
import { Filter, Message, Modal } from "../components";
import type { CertificateInfo, OpcUaEndpoint, OpcUaMode, OpcUaPolicy } from "../types";

/** Políticas que admite el gemelo, de la más moderna a la más antigua. */
export const POLICIES: { id: OpcUaPolicy; label: string }[] = [
  { id: "None", label: "None (sin cifrar)" },
  { id: "Aes256Sha256RsaPss", label: "Aes256_Sha256_RsaPss" },
  { id: "Aes128Sha256RsaOaep", label: "Aes128_Sha256_RsaOaep" },
  { id: "Basic256Sha256", label: "Basic256Sha256" },
  { id: "Basic256", label: "Basic256 (obsoleta)" },
  { id: "Basic128Rsa15", label: "Basic128Rsa15 (obsoleta)" },
];
const POLICY_LABEL = Object.fromEntries(POLICIES.map((p) => [p.id, p.label])) as Record<string, string>;
const MODE_LABEL: Record<OpcUaMode, string> = {
  None: "Ninguno",
  Sign: "Firmar",
  SignAndEncrypt: "Firmar y cifrar",
};

const short = (t: string) => t.slice(0, 16).replace(/(..)(?=.)/g, "$1:");
const colons = (t: string) => t.replace(/(..)(?=.)/g, "$1:").toUpperCase();
const day = (iso: string) => new Date(iso).toLocaleDateString();

/** Lee un fichero de certificado o clave: PEM tal cual; DER, en base64. */
async function readCertFile(file: File): Promise<string> {
  const bytes = new Uint8Array(await file.arrayBuffer());
  const text = new TextDecoder("utf-8", { fatal: false }).decode(bytes);
  if (text.includes("-----BEGIN")) return text;
  let bin = "";
  bytes.forEach((b) => (bin += String.fromCharCode(b)));
  return btoa(bin);
}

function CertDetails({ cert }: { cert: CertificateInfo }) {
  return (
    <table className="kv">
      <tbody>
        <tr><th>Sujeto</th><td>{cert.subject}</td></tr>
        {!cert.self_signed && <tr><th>Emisor</th><td>{cert.issuer}</td></tr>}
        <tr><th>URI de aplicación</th><td>{cert.application_uri ?? "—"}</td></tr>
        {cert.hostnames.length > 0 && <tr><th>Equipos</th><td>{cert.hostnames.join(", ")}</td></tr>}
        <tr>
          <th>Validez</th>
          <td>
            {day(cert.not_before)} – {day(cert.not_after)}{" "}
            {cert.expired && <span className="chip bad">caducado</span>}
          </td>
        </tr>
        <tr><th>Huella SHA-256</th><td className="mono">{colons(cert.thumbprint_sha256)}</td></tr>
        <tr><th>Huella SHA-1</th><td className="mono">{colons(cert.thumbprint_sha1)}</td></tr>
        {cert.key_size && <tr><th>Clave</th><td>RSA {cert.key_size} bits</td></tr>}
      </tbody>
    </table>
  );
}

interface Props {
  url: string;
  policy: OpcUaPolicy;
  mode: OpcUaMode;
  hasUser: boolean;
  disabled: boolean;
  onChange: (policy: OpcUaPolicy, mode: OpcUaMode) => void;
}

/**
 * Seguridad OPC UA en «Conexión PLC»: elegir política y modo entre los que ofrece el servidor,
 * certificado de cliente (generar, importar, descargar) y confiar el certificado del servidor.
 */
export function OpcUaSecurityPanel({ url, policy, mode, hasUser, disabled, onChange }: Props) {
  const [endpoints, setEndpoints] = useState<OpcUaEndpoint[] | null>(null);
  const [client, setClient] = useState<CertificateInfo | null | undefined>(undefined);
  const [trusted, setTrusted] = useState<CertificateInfo[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [info, setInfo] = useState<string | null>(null);
  const [show, setShow] = useState<CertificateInfo | null>(null);
  const [importing, setImporting] = useState(false);
  const [generating, setGenerating] = useState(false);
  const validUrl = url.startsWith("opc.tcp://");
  const secure = policy !== "None";

  const reload = useCallback(async () => {
    try {
      const [c, t] = await Promise.all([api.clientCertificate(), api.trustedServers()]);
      setClient(c);
      setTrusted(t);
    } catch (e) {
      setError(describeError(e));
    }
  }, []);

  useEffect(() => void reload(), [reload]);
  useEffect(() => setEndpoints(null), [url]);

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
    }
  }

  const discover = () => run(async () => setEndpoints(await api.opcuaEndpoints(url)));

  const trust = (cert: CertificateInfo) =>
    run(async () => {
      await api.trustServer(url, cert.thumbprint_sha256);
      setInfo("Certificado del servidor confiado.");
      setShow(null);
      await reload();
      setEndpoints(await api.opcuaEndpoints(url));
    });

  const untrust = (thumb: string) =>
    run(async () => {
      await api.untrustServer(thumb);
      await reload();
      if (endpoints) setEndpoints(await api.opcuaEndpoints(url));
    });

  const removeClient = () =>
    run(async () => {
      await api.deleteClientCertificate();
      setInfo("Certificado de cliente borrado.");
      await reload();
    });

  // certificado del servidor del endpoint elegido (para confiarlo sin buscarlo en la tabla)
  const selected = endpoints?.find((e) => e.security_policy === policy && e.security_mode === mode);
  const offered = endpoints === null || selected !== undefined || !secure;
  const trustedThumbs = new Set(trusted.map((t) => t.thumbprint_sha256));

  return (
    <div className="opc-sec">
      <p className="hint">Seguridad OPC UA</p>
      <Filter label="Política de seguridad">
        <select
          value={policy}
          disabled={disabled}
          onChange={(e) => {
            const p = e.target.value as OpcUaPolicy;
            onChange(p, p === "None" ? "None" : mode === "None" ? "SignAndEncrypt" : mode);
          }}
        >
          {POLICIES.map((p) => (
            <option key={p.id} value={p.id}>{p.label}</option>
          ))}
        </select>
      </Filter>
      <Filter label="Modo">
        <select
          value={mode}
          disabled={disabled || !secure}
          onChange={(e) => onChange(policy, e.target.value as OpcUaMode)}
        >
          {!secure && <option value="None">Ninguno</option>}
          {secure && <option value="SignAndEncrypt">Firmar y cifrar (SignAndEncrypt)</option>}
          {secure && <option value="Sign">Solo firmar (Sign)</option>}
        </select>
      </Filter>
      <div className="tab-actions">
        <span className="hint">Lee del servidor las políticas, modos y su certificado.</span>
        <button className="btn" disabled={busy || !validUrl} onClick={() => void discover()}>
          Consultar servidor
        </button>
      </div>

      {error && <Message kind="err">{error}</Message>}
      {info && <Message kind="okmsg">{info}</Message>}
      {hasUser && !secure && (
        <Message kind="warnmsg">
          Con la política None el usuario y la contraseña viajan sin cifrar. Usa una política con
          «Firmar y cifrar» si el servidor la ofrece.
        </Message>
      )}
      {!offered && (
        <Message kind="warnmsg">
          El servidor no ofrece {POLICY_LABEL[policy]} / {MODE_LABEL[mode]}. Elige uno de la tabla.
        </Message>
      )}

      {endpoints && (
        <div className="grid-wrap" style={{ marginBottom: 8 }}>
          <table className="grid">
            <thead>
              <tr>
                <th>Política</th><th>Modo</th><th>Nivel</th><th>Usuarios</th><th>Certificado del servidor</th><th />
              </tr>
            </thead>
            <tbody>
              {endpoints.map((e) => {
                const active = e.security_policy === policy && e.security_mode === mode;
                return (
                  <tr key={`${e.security_policy_uri}|${e.security_mode}`} className={active ? "sel" : ""}>
                    <td>
                      {e.security_policy ? POLICY_LABEL[e.security_policy] : e.security_policy_uri.split("#")[1]}
                      {!e.supported && <span className="chip bad">no soportada</span>}
                    </td>
                    <td>{MODE_LABEL[e.security_mode] ?? e.security_mode}</td>
                    <td className="num">{e.security_level}</td>
                    <td>{e.user_tokens.join(", ")}</td>
                    <td>
                      {e.server_certificate && e.security_mode !== "None" ? (
                        <>
                          <button className="btn link" onClick={() => setShow(e.server_certificate)}>
                            {short(e.server_certificate.thumbprint_sha256)}…
                          </button>{" "}
                          <span className={`chip ${e.trusted ? "ok" : "warn"}`}>
                            {e.trusted ? "confiado" : "sin confiar"}
                          </span>
                        </>
                      ) : (
                        "—"
                      )}
                    </td>
                    <td>
                      <button
                        className="btn"
                        disabled={disabled || !e.supported || active}
                        onClick={() => e.security_policy && onChange(e.security_policy, e.security_mode)}
                      >
                        {active ? "En uso" : "Usar"}
                      </button>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      {secure && selected?.server_certificate && !selected.trusted && (
        <Message kind="warnmsg">
          El certificado del servidor no está confiado: revisa su huella y pulsa{" "}
          <button className="btn link" onClick={() => setShow(selected.server_certificate)}>Ver y confiar…</button>
        </Message>
      )}

      {secure && (
        <>
          <p className="hint">Certificado de cliente del gemelo</p>
          {client === undefined ? null : client === null ? (
            <Message kind="warnmsg">
              No hay certificado de cliente. Genéralo o impórtalo para conectar con {POLICY_LABEL[policy]}.
            </Message>
          ) : (
            <CertDetails cert={client} />
          )}
          <div className="tab-actions" style={{ flexWrap: "wrap" }}>
            {client && (
              <>
                <a className="btn" href={api.clientCertificateUrl("der")} download>Descargar .der</a>
                <a className="btn" href={api.clientCertificateUrl("pem")} download>Descargar .pem</a>
                <button className="btn" disabled={busy} onClick={() => void removeClient()}>Borrar</button>
              </>
            )}
            <button className="btn" disabled={busy} onClick={() => setImporting(true)}>Importar…</button>
            <button className="btn" disabled={busy} onClick={() => setGenerating(true)}>
              {client ? "Generar otro…" : "Generar certificado…"}
            </button>
          </div>
          <p className="hint">
            La clave privada se guarda cifrada en la carpeta de datos y su contraseña en el almacén de
            credenciales del sistema; la app nunca la muestra ni la devuelve. Da de confianza el
            certificado descargado en el servidor (en TIA Portal: certificados de cliente de confianza
            del servidor OPC UA).
          </p>
        </>
      )}

      {trusted.length > 0 && (
        <>
          <p className="hint">Certificados de servidor confiados</p>
          <table className="kv">
            <tbody>
              {trusted.map((t) => (
                <tr key={t.thumbprint_sha256}>
                  <th className="mono">{short(t.thumbprint_sha256)}…</th>
                  <td>
                    {t.subject} {t.expired && <span className="chip bad">caducado</span>}{" "}
                    <button className="btn link" disabled={busy} onClick={() => void untrust(t.thumbprint_sha256)}>
                      dejar de confiar
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}

      {show && (
        <Modal
          title="Certificado del servidor"
          onClose={() => setShow(null)}
          footer={
            <>
              <button className="btn" onClick={() => setShow(null)}>Cerrar</button>
              {trustedThumbs.has(show.thumbprint_sha256) ? (
                <button className="btn" disabled={busy} onClick={() => void untrust(show.thumbprint_sha256).then(() => setShow(null))}>
                  Dejar de confiar
                </button>
              ) : (
                <button className="btn primary" disabled={busy} onClick={() => void trust(show)}>
                  Confiar en este certificado
                </button>
              )}
            </>
          }
        >
          <CertDetails cert={show} />
          <p className="hint">
            Compara la huella con la que muestra el servidor (en TIA Portal: propiedades de la CPU →
            OPC UA → Servidor → Seguridad, certificado del servidor). Confía solo si coinciden: así nadie
            en la red puede suplantar al PLC.
          </p>
        </Modal>
      )}

      {importing && (
        <ImportDialog
          onClose={() => setImporting(false)}
          onDone={async (c) => {
            setImporting(false);
            setInfo(`Certificado de cliente importado (${c.subject}).`);
            await reload();
          }}
        />
      )}
      {generating && (
        <GenerateDialog
          replacing={!!client}
          onClose={() => setGenerating(false)}
          onDone={async (c) => {
            setGenerating(false);
            setInfo(`Certificado de cliente generado (${c.application_uri}). Descárgalo y confíalo en el servidor.`);
            await reload();
          }}
        />
      )}
    </div>
  );
}

function GenerateDialog(props: {
  replacing: boolean;
  onClose: () => void;
  onDone: (c: CertificateInfo) => Promise<void>;
}) {
  const [name, setName] = useState("");
  const [uri, setUri] = useState("");
  const [hosts, setHosts] = useState("");
  const [days, setDays] = useState("730");
  const [bits, setBits] = useState("2048");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function go() {
    setBusy(true);
    setError(null);
    try {
      const hostnames = hosts.split(/[\s,;]+/).filter(Boolean);
      const c = await api.generateClientCertificate({
        ...(name.trim() ? { common_name: name.trim() } : {}),
        ...(uri.trim() ? { application_uri: uri.trim() } : {}),
        ...(hostnames.length ? { hostnames } : {}),
        days: Number(days),
        key_size: Number(bits),
      });
      await props.onDone(c);
    } catch (e) {
      setError(describeError(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal
      title="Generar certificado de cliente"
      onClose={props.onClose}
      footer={
        <>
          <button className="btn" onClick={props.onClose}>Cancelar</button>
          <button className="btn primary" disabled={busy} onClick={() => void go()}>Generar</button>
        </>
      }
    >
      <div className="sform">
        <Filter label="Nombre (CN)">
          <input value={name} placeholder="IndustrialTwin@<equipo>" onChange={(e) => setName(e.target.value)} />
        </Filter>
        <Filter label="URI de aplicación">
          <input value={uri} placeholder="urn:<equipo>:IndustrialTwin" onChange={(e) => setUri(e.target.value)} />
        </Filter>
        <Filter label="Equipos (DNS o IP)">
          <input value={hosts} placeholder="este equipo" onChange={(e) => setHosts(e.target.value)} />
        </Filter>
        <Filter label="Validez (días)">
          <input value={days} onChange={(e) => setDays(e.target.value)} />
        </Filter>
        <Filter label="Clave RSA">
          <select value={bits} onChange={(e) => setBits(e.target.value)}>
            <option value="2048">2048 bits</option>
            <option value="3072">3072 bits</option>
            <option value="4096">4096 bits</option>
          </select>
        </Filter>
      </div>
      <p className="hint">
        Certificado autofirmado de aplicación OPC UA. Deja los campos vacíos para usar los valores de este equipo.
        {props.replacing && " Sustituye al actual: tendrás que volver a confiarlo en el servidor."}
      </p>
      {error && <Message kind="err">{error}</Message>}
    </Modal>
  );
}

function ImportDialog(props: { onClose: () => void; onDone: (c: CertificateInfo) => Promise<void> }) {
  const [cert, setCert] = useState<File | null>(null);
  const [key, setKey] = useState<File | null>(null);
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function go() {
    if (!cert || !key) return;
    setBusy(true);
    setError(null);
    try {
      const c = await api.importClientCertificate(
        await readCertFile(cert),
        await readCertFile(key),
        password || undefined,
      );
      await props.onDone(c);
    } catch (e) {
      setError(describeError(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal
      title="Importar certificado de cliente"
      onClose={props.onClose}
      footer={
        <>
          <button className="btn" onClick={props.onClose}>Cancelar</button>
          <button className="btn primary" disabled={busy || !cert || !key} onClick={() => void go()}>Importar</button>
        </>
      }
    >
      <div className="sform">
        <Filter label="Certificado (.der, .crt, .pem)">
          <input type="file" accept=".der,.crt,.cer,.pem" onChange={(e) => setCert(e.target.files?.[0] ?? null)} />
        </Filter>
        <Filter label="Clave privada (.pem, .key, .der)">
          <input type="file" accept=".pem,.key,.der" onChange={(e) => setKey(e.target.files?.[0] ?? null)} />
        </Filter>
        <Filter label="Contraseña de la clave">
          <input type="password" autoComplete="new-password" value={password} placeholder="si está cifrada" onChange={(e) => setPassword(e.target.value)} />
        </Filter>
      </div>
      <p className="hint">
        Clave RSA en PKCS#8 o PKCS#1 (PEM o DER). El certificado debe llevar la URI de aplicación en
        SubjectAltName. La clave se guarda cifrada y no se puede volver a descargar.
      </p>
      {error && <Message kind="err">{error}</Message>}
    </Modal>
  );
}
