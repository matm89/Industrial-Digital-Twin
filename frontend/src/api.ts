import type {
  ComponentType,
  Connection,
  CredentialStatus,
  MappingView,
  SignalMapping,
  Plant,
  Signal,
  SimEvent,
  SimSignals,
  SimState,
  Template,
  ValidationReport,
  Component,
  Json,
  PlcConnectResult,
  PlcSettings,
  PlcStatus,
  SensorKindInfo,
  ForcingsView,
  VersionInfo,
  OpcUaBrowseItem,
  OpcUaNodeCheck,
  OpcUaEndpoint,
  CertificateInfo,
  S7CheckReport,
  S7SymbolsView,
  ImportRules,
  ImportPreview,
  ImportApplyItem,
  ImportApplyResult,
  ImportReader,
  VisionSettings,
  VisionStatus,
  SynopticView,
  SynopticLocateResult,
} from "./types";
import { loadSchemas } from "./schema";

export class ApiError extends Error {
  constructor(
    public status: number,
    public code: string,
    message: string,
    public details?: unknown,
  ) {
    super(message);
  }
}

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  const response = await fetch(`/api/v1${path}`, {
    method,
    // X-Industrial-Twin: el backend rechaza cambios sin ella (una web ajena no puede añadirla)
    headers: {
      "X-Industrial-Twin": "1",
      ...(body === undefined ? {} : { "Content-Type": "application/json" }),
    },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (response.status === 204) return undefined as T;
  const data: unknown = await response.json().catch(() => null);
  if (!response.ok) {
    const err = (data as { error?: { code: string; message: string; details?: unknown } } | null)
      ?.error;
    if (err) throw new ApiError(response.status, err.code, err.message, err.details);
    throw new ApiError(response.status, "http_error", `Error ${response.status}`);
  }
  return data as T;
}

export const api = {
  version: () => request<VersionInfo>("GET", "/version"),
  plant: () => request<Plant>("GET", "/plant"),
  validation: () => request<ValidationReport>("GET", "/plant/validation"),
  signals: () => request<Signal[]>("GET", "/plant/signals"),
  componentTypes: () => request<ComponentType[]>("GET", "/catalog/component-types"),
  templates: () => request<Template[]>("GET", "/catalog/templates"),
  addFromTemplate: (templateId: string, id: string, name?: string, overrides?: Record<string, Json>) =>
    request<Component>("POST", "/plant/components/from-template", {
      template_id: templateId,
      id,
      ...(name ? { name } : {}),
      ...(overrides ? { overrides } : {}),
    }),
  duplicateEquipment: (body: {
    source_id: string;
    id: string;
    name?: string;
    sensors?: { source_id: string; id: string }[];
  }) => request<Plant>("POST", "/plant/duplicate", body),
  updateComponent: (c: Component) =>
    request<Component>("PUT", `/plant/components/${encodeURIComponent(c.id)}`, c),
  addAnalogInput: (id: string, kind: string, name?: string) =>
    request<Record<string, Json>>("POST", "/plant/analog-inputs", { id, kind, ...(name ? { name } : {}) }),
  addDigitalInput: (id: string, kind: string, name?: string) =>
    request<Record<string, Json>>("POST", "/plant/digital-inputs", { id, kind, ...(name ? { name } : {}) }),
  sensorKinds: () => request<Record<string, SensorKindInfo>>("GET", "/plant/sensor-kinds"),
  digitalSensorKinds: () =>
    request<Record<string, SensorKindInfo>>("GET", "/plant/digital-sensor-kinds"),
  processVariables: () => request<Record<string, string[]>>("GET", "/plant/process-variables"),
  createSensor: (digital: boolean, s: Record<string, Json>) =>
    request<Record<string, Json>>("POST", `/plant/${digital ? "digital-sensors" : "sensors"}`, s),
  updateSensor: (digital: boolean, s: Record<string, Json>) =>
    request<Record<string, Json>>(
      "PUT",
      `/plant/${digital ? "digital-sensors" : "sensors"}/${encodeURIComponent(String(s.id))}`,
      s,
    ),
  deleteSensor: (digital: boolean, id: string) =>
    request<void>("DELETE", `/plant/${digital ? "digital-sensors" : "sensors"}/${encodeURIComponent(id)}`),
  schemas: () => loadSchemas(),
  deleteComponent: (id: string) => request<void>("DELETE", `/plant/components/${id}`),
  addConnection: (c: Connection) => request<Connection>("POST", "/plant/connections", c),
  deleteConnection: (id: string) => request<void>("DELETE", `/plant/connections/${id}`),
  mapping: () => request<MappingView>("GET", "/mapping"),
  saveMapping: (m: SignalMapping) =>
    request<MappingView>("PUT", `/mapping/signals/${encodeURIComponent(m.signal_id)}`, m),
  deleteMapping: (signalId: string) =>
    request<void>("DELETE", `/mapping/signals/${encodeURIComponent(signalId)}`),
  mappingValidation: () => request<ValidationReport>("GET", "/mapping/validate"),
  plc: () => request<PlcStatus>("GET", "/plc"),
  plcConfig: () => request<PlcSettings>("GET", "/plc/config"),
  savePlcConfig: (c: PlcSettings) => request<PlcSettings>("PUT", "/plc/config", c),
  plcConnect: () => request<PlcConnectResult>("POST", "/plc/connect"),
  plcDisconnect: () => request<PlcStatus>("POST", "/plc/disconnect"),
  opcuaCredential: (url: string, username: string) =>
    request<CredentialStatus>("GET", `/plc/credentials/opcua?${new URLSearchParams({ url, username })}`),
  saveOpcuaCredential: (url: string, username: string, password: string) =>
    request<CredentialStatus>("PUT", "/plc/credentials/opcua", { url, username, password }),
  deleteOpcuaCredential: (url: string, username: string) =>
    request<CredentialStatus>("DELETE", `/plc/credentials/opcua?${new URLSearchParams({ url, username })}`),
  opcuaBrowse: (nodeId?: string) =>
    request<OpcUaBrowseItem[]>(
      "GET",
      `/plc/opcua/browse${nodeId ? `?${new URLSearchParams({ node_id: nodeId })}` : ""}`,
    ),
  opcuaCheck: () => request<OpcUaNodeCheck[]>("GET", "/plc/opcua/check"),
  s7Symbols: () => request<S7SymbolsView>("GET", "/plc/s7/symbols"),
  s7Import: (files: { name: string; content_base64: string }[]) =>
    request<S7SymbolsView>("POST", "/plc/s7/symbols/import", { files }),
  s7BlockNumber: (name: string, number: number | null) =>
    request<S7SymbolsView>("PUT", "/plc/s7/symbols/block-number", { name, number }),
  s7Clear: (source?: string) =>
    request<S7SymbolsView>("DELETE", `/plc/s7/symbols${source ? `?${new URLSearchParams({ source })}` : ""}`),
  s7Check: () => request<S7CheckReport>("GET", "/plc/s7/check"),
  importRules: () => request<ImportRules>("GET", "/plant/import/rules"),
  saveImportRules: (rules: ImportRules) => request<ImportRules>("PUT", "/plant/import/rules", rules),
  resetImportRules: () => request<ImportRules>("POST", "/plant/import/rules/reset"),
  importPreview: (
    input: { file: { name: string; content_base64: string } } | { text: string },
    reader: ImportReader = "text",
  ) => request<ImportPreview>("POST", "/plant/import/preview", { ...input, reader }),
  visionStatus: () => request<VisionStatus>("GET", "/plant/import/vision"),
  saveVision: (settings: VisionSettings) => request<VisionStatus>("PUT", "/plant/import/vision", settings),
  setVisionKey: (apiKey: string) =>
    request<VisionStatus>("PUT", "/plant/import/vision/api-key", { api_key: apiKey }),
  deleteVisionKey: () => request<VisionStatus>("DELETE", "/plant/import/vision/api-key"),
  importApply: (items: ImportApplyItem[]) =>
    request<ImportApplyResult>("POST", "/plant/import/apply", { items }),
  opcuaEndpoints: (url: string) =>
    request<OpcUaEndpoint[]>("GET", `/plc/opcua/endpoints?${new URLSearchParams({ url })}`),
  clientCertificate: () => request<CertificateInfo | null>("GET", "/plc/opcua/client-certificate"),
  generateClientCertificate: (body: {
    common_name?: string;
    application_uri?: string;
    hostnames?: string[];
    days?: number;
    key_size?: number;
  }) => request<CertificateInfo>("POST", "/plc/opcua/client-certificate/generate", body),
  importClientCertificate: (certificate: string, private_key: string, key_password?: string) =>
    request<CertificateInfo>("PUT", "/plc/opcua/client-certificate", {
      certificate,
      private_key,
      ...(key_password ? { key_password } : {}),
    }),
  deleteClientCertificate: () => request<{ deleted: boolean }>("DELETE", "/plc/opcua/client-certificate"),
  clientCertificateUrl: (format: "der" | "pem") =>
    `/api/v1/plc/opcua/client-certificate/download?format=${format}`,
  trustedServers: () => request<CertificateInfo[]>("GET", "/plc/opcua/trusted"),
  trustServer: (url: string, thumbprint_sha256: string) =>
    request<CertificateInfo>("POST", "/plc/opcua/trusted", { url, thumbprint_sha256 }),
  untrustServer: (thumbprint: string) =>
    request<{ deleted: boolean }>("DELETE", `/plc/opcua/trusted/${encodeURIComponent(thumbprint)}`),
  plcWriteEnabled: (enabled: boolean) =>
    request<PlcStatus>("PUT", "/plc/write-enabled", { enabled }),
  sim: () => request<SimState>("GET", "/simulation"),
  simAction: (action: "load" | "start" | "pause" | "resume" | "reset" | "step") =>
    request<SimState>("POST", `/simulation/${action}`, action === "step" ? {} : undefined),
  simConfig: (tick_s: number, speed: number) =>
    request<SimState>("PUT", "/simulation/config", { tick_s, speed }),
  simInputs: (inputs: Record<string, boolean | number>) =>
    request<SimState>("PUT", "/simulation/inputs", { inputs }),
  simSignals: () => request<SimSignals>("GET", "/simulation/signals"),
  simEvents: () => request<SimEvent[]>("GET", "/simulation/events"),
  synoptic: () => request<SynopticView>("GET", "/synoptic"),
  synopticDrawing: (file: { name: string; content_base64: string }, page = 1) =>
    request<SynopticView>("POST", "/synoptic/drawing", { file, page }),
  synopticBackgroundUrl: (text: boolean, revision: number) =>
    `/api/v1/synoptic/background?text=${text}&r=${revision}`,
  synopticPlace: (target: string, p: { x: number; y: number; scale?: number; hidden?: boolean }) =>
    request<SynopticView>("PUT", `/synoptic/placements/${encodeURIComponent(target)}`, p),
  synopticUnplace: (target: string) =>
    request<SynopticView>("DELETE", `/synoptic/placements/${encodeURIComponent(target)}`),
  synopticPage: (page: number) => request<SynopticView>("POST", "/synoptic/page", { page }),
  synopticSettings: (symbol_scale: number) => request<SynopticView>("PUT", "/synoptic/settings", { symbol_scale }),
  synopticClear: () => request<SynopticView>("DELETE", "/synoptic"),
  synopticLocate: () => request<SynopticLocateResult>("POST", "/synoptic/locate"),
  forcings: () => request<ForcingsView>("GET", "/simulation/forcings"),
  forceAnalog: (
    id: string,
    body: { simulated_value?: number | null; fault?: string; line_fault?: string },
  ) => request<ForcingsView>("PUT", `/simulation/forcings/analog/${encodeURIComponent(id)}`, body),
  forceDigital: (id: string, body: { forced?: boolean | null; fault?: string; line_fault?: string }) =>
    request<ForcingsView>("PUT", `/simulation/forcings/digital/${encodeURIComponent(id)}`, body),
  clearForcings: () => request<ForcingsView>("POST", "/simulation/forcings/clear"),
};

export function describeError(error: unknown): string {
  if (error instanceof ApiError) {
    const details = Array.isArray(error.details)
      ? ` (${(error.details as { message?: string; loc?: string[] }[])
          .map((d) => {
            const field = d.loc && d.loc.length > 1 ? `${d.loc.slice(1).join(".")}: ` : "";
            return `${field}${d.message ?? ""}`;
          })
          .join("; ")})`
      : "";
    return `${error.message}${details}`;
  }
  return error instanceof Error ? error.message : String(error);
}
