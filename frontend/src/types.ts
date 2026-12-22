export type Json = string | number | boolean | null | Json[] | { [key: string]: Json };

export interface Component {
  kind: string;
  id: string;
  name: string;
  [param: string]: Json | undefined;
}

export interface ComponentType {
  kind: string;
  label: string;
  summary: string;
  ports: string[];
  multi_port: boolean;
}

export interface Connection {
  id: string;
  source: string;
  target: string;
}

export interface Sensor {
  id: string;
  name: string;
  tag?: string | null;
  kind: string;
  target?: string | null;
  signal: "4-20mA" | "0-10V";
  range_min: number;
  range_max: number;
  mode: string;
  line_fault: string;
}

export interface DigitalSensor {
  id: string;
  name: string;
  kind: string;
  target?: string | null;
  setpoint?: number | null;
  contact?: "NO" | "NC" | null;
  initial_state?: boolean;
  mode: string;
  fault: string;
  line_fault: string;
}

export interface Plant {
  name: string;
  components: Component[];
  connections: Connection[];
  sensors: Sensor[];
  digital_sensors: DigitalSensor[];
}

export interface Issue {
  severity: "error" | "warning";
  code: string;
  message: string;
  path: string;
}

export interface ValidationReport {
  valid: boolean;
  issues: Issue[];
}

export interface Signal {
  id: string;
  source: string;
  owner_id: string;
  direction: "command" | "feedback";
  data_type: "bool" | "real";
  unit?: string | null;
  description: string;
  // solo sensores analógicos
  range_min?: number | null;
  range_max?: number | null;
  electrical_signal?: "4-20mA" | "0-10V" | null;
}

export interface Template {
  id: string;
  kind: string;
  name: string;
  description: string;
  builtin: boolean;
}

export type Transport = "s7" | "opcua" | "plcsim";

export interface SignalMapping {
  signal_id: string;
  transport: Transport;
  direction: "plc_to_twin" | "twin_to_plc";
  plc_type: string;
  enabled: boolean;
  access: string;
  area?: string | null;
  db_number?: number | null;
  byte_offset?: number | null;
  bit_offset?: number | null;
  node_id?: string | null;
  symbol?: string | null;
  scaling?: Scaling | null;
  analog_input?: AnalogInputRaw | null;
  invert?: boolean;
  bad_raw?: number | null;
  plc_tag?: string | null;
}

export interface Scaling {
  si_min: number;
  si_max: number;
  raw_min: number;
  raw_max: number;
  clamp: boolean;
}

export interface MappingView {
  revision: number;
  digest: string;
  mapping: { name: string; mappings: SignalMapping[] };
}

/** Cómo ve el PLC una entrada analógica: crudo de la escala y valores de fallo (4-20 mA). */
export interface AnalogInputRaw {
  raw_min: number;
  raw_max: number;
  open_circuit_raw: number | null;
  short_circuit_raw: number | null;
}

export interface SimState {
  status: "unloaded" | "idle" | "running" | "paused" | "faulted";
  time_s: number;
  looping: boolean;
  config: { tick_s: number; speed: number };
  stats: {
    steps: number;
    overruns: number;
    compute_time_s: number | null;
    realtime_factor: number | null;
    last_error: string | null;
    plc_comm_lost?: string[];
    /** Órdenes leídas del PLC en el último paso (mandan sobre la entrada manual). */
    plc_commands?: Record<string, boolean | number>;
    /** Última escritura al PLC de cada señal: estado y motivo. */
    plc_writes?: Record<string, { status: string; message: string }>;
  };
}

export interface Reading {
  value: number | boolean | null;
  quality?: string;
  diagnostic?: string | null;
  // analógicos: señal eléctrica (mA en 4-20 mA, V en 0-10 V)
  electrical?: number | null;
  electrical_unit?: string | null;
  // digitales: condición real del proceso y avería del interruptor
  process_condition?: boolean;
  fault?: string;
}

export interface SimSignals {
  time_s: number;
  signals: Record<string, number | boolean | null>;
  analog: Record<string, Reading>;
  digital: Record<string, Reading>;
  process: Record<string, Record<string, number>>;
}

export interface SimEvent {
  code: string;
  component_id: string;
  message: string;
}

export interface SensorKindInfo {
  description: string;
  variable: string | null;
  unit: string | null;
  targets: string[];
  fluids?: string[] | null;
  gas_variable?: string | null;
  plant_input?: boolean;
  default_range?: [number, number] | null;
  gas_unit?: string | null;
  trips_when?: "above" | "below" | null;
  default_contact?: string;
  operator?: boolean;
}

export interface PlcSettings {
  s7: { host: string; rack: number; slot: number; port: number } | null;
  opcua: {
    url: string;
    username: string | null;
    password_env: string | null;
    security_policy: OpcUaPolicy;
    security_mode: OpcUaMode;
  } | null;
  plcsim: { instance: string; api_dll: string | null } | null;
  timeout_s: number;
  reconnect_s: number;
  poll_s: number;
  stale_after_s: number;
  on_comm_loss: "hold" | "safe_state";
}

export interface PlcLinkStatus {
  running: boolean;
  write_enabled: boolean;
  cycles: number;
  cycle_ms: number | null;
  last_read_age_s: number | null;
  comm_lost: string[];
  transports: Record<string, { connected: boolean; last_error: string | null }>;
  fatal: string | null;
}

export interface PlcStatus {
  connected: boolean;
  write_enabled: boolean;
  link: PlcLinkStatus | null;
  mapping_changed: boolean;
  libraries: Record<string, boolean>;
  config: PlcSettings;
}

export interface PlcConnectResult {
  status: PlcStatus;
  first_connection_errors: Record<string, string>;
}

export interface AnalogForcing {
  id: string;
  name: string;
  kind: string;
  target: string | null;
  unit: string;
  signal: string;
  mode: string;
  simulated_value: number | null;
  fault: string;
  line_fault: string;
  altered: boolean;
}

export interface DigitalForcing {
  id: string;
  name: string;
  tag: string | null;
  kind: string;
  target: string | null;
  is_operator: boolean;
  forced: boolean | null;
  fault: string;
  line_fault: string;
  altered: boolean;
}

export interface ForcingsView {
  analog: AnalogForcing[];
  digital: DigitalForcing[];
  altered: number;
}

export type UpdateState = "disabled" | "unknown" | "checking" | "up_to_date" | "update_available" | "error";

export interface VersionInfo {
  backend: string;
  packaged: boolean;
  auto_update: boolean;
  update: {
    current: string;
    latest: string | null;
    state: UpdateState;
    release_url: string | null;
    checked_at: string | null;
    message: string | null;
  };
}

/** Contraseña OPC UA de un servidor y usuario: la API solo dice si está guardada. */
export interface CredentialStatus {
  url: string;
  username: string;
  stored: boolean;
}

/** Hijo de un nodo del servidor OPC UA (explorador). */
export interface OpcUaBrowseItem {
  node_id: string;
  stable_id: string;
  browse_name: string;
  display_name: string;
  node_class: string;
  data_type: string | null;
  value: boolean | number | string | null;
  has_children: boolean;
}

export type OpcUaCheckStatus = "ok" | "invalid_format" | "not_found" | "not_variable" | "type_mismatch";

/** Comprobación del NodeId de una señal del mapping contra el servidor. */
export interface OpcUaNodeCheck {
  signal_id: string;
  node_id: string;
  plc_type: string;
  enabled: boolean;
  status: OpcUaCheckStatus;
  message: string;
  node_class: string | null;
  data_type: string | null;
  value: boolean | number | string | null;
  compatible_plc_types: string[];
}

/** Variable importada de TIA Portal para el explorador S7 (direcciones ya calculadas). */
export interface S7SymbolView {
  path: string[];
  name: string;
  data_type: string;
  area: "I" | "Q" | "M" | "DB" | null;
  block: string | null;
  db_number: number | null;
  byte_offset: number | null;
  bit_offset: number | null;
  address: string;
  comment: string | null;
  source: string;
  plc_types: string[];
  linkable: boolean;
  reason: string | null;
}

export interface S7BlockView {
  name: string;
  number: number | null;
  optimized: boolean;
  source: string;
  symbols: number;
}

export interface S7SymbolsView {
  blocks: S7BlockView[];
  symbols: S7SymbolView[];
  warnings: string[];
  sources: string[];
}

export type S7CheckStatus = "ok" | "not_in_import" | "type_mismatch" | "optimized_db" | "read_error";

export interface S7Check {
  signal_id: string;
  address: string;
  plc_type: string;
  enabled: boolean;
  status: S7CheckStatus;
  message: string;
  symbol: string | null;
  symbol_type: string | null;
  read: boolean;
  value: boolean | number | null;
}

export interface S7CheckReport {
  plc: "read" | "not_configured" | "unreachable" | "unavailable";
  plc_message: string | null;
  items: S7Check[];
}

export type OpcUaPolicy =
  | "None"
  | "Basic128Rsa15"
  | "Basic256"
  | "Basic256Sha256"
  | "Aes128Sha256RsaOaep"
  | "Aes256Sha256RsaPss";
export type OpcUaMode = "None" | "Sign" | "SignAndEncrypt";

/** Datos públicos de un certificado X.509 (la clave privada nunca llega al navegador). */
export interface CertificateInfo {
  thumbprint_sha256: string;
  thumbprint_sha1: string;
  subject: string;
  issuer: string;
  self_signed: boolean;
  not_before: string;
  not_after: string;
  expired: boolean;
  application_uri: string | null;
  hostnames: string[];
  key_size: number | null;
}

/** Un endpoint que anuncia el servidor OPC UA. */
export interface OpcUaEndpoint {
  endpoint_url: string;
  security_policy: OpcUaPolicy | null;
  security_policy_uri: string;
  security_mode: OpcUaMode;
  security_level: number;
  supported: boolean;
  deprecated: boolean;
  user_tokens: string[];
  server_certificate: CertificateInfo | null;
  trusted: boolean;
}

// --- importación de equipos (listado de equipos / P&ID) ----------------------------------------
export type ImportAction = "template" | "analog_input" | "digital_input" | "ignore";

export interface ImportRule {
  code: string;
  match: "exact" | "prefix" | "contains";
  action: ImportAction;
  template_id: string | null;
  analog_kind: string | null;
  digital_kind: string | null;
  overrides: Record<string, Json>;
  description: string;
}

export interface ImportRules {
  schema_version: 1;
  rules: ImportRule[];
}

export type ImportStatus = "new" | "exists" | "duplicate" | "unknown" | "ignored" | "invalid";

export interface ImportPreviewItem {
  tag: string;
  id: string | null;
  name: string;
  row: number | null;
  code: string | null;
  rule_code: string | null;
  action: ImportAction | null;
  template_id: string | null;
  analog_kind: string | null;
  digital_kind: string | null;
  overrides: Record<string, Json>;
  status: ImportStatus;
  message: string;
  selected: boolean;
  /** Página del PDF o plano (1 = primera). */
  page: number | null;
  /** Confianza 0-1: lectura del tag × encaje de la regla. */
  confidence: number;
  /** Pista del lector: símbolo que ve la IA, burbuja ISA unida, cajetín… */
  hint: string;
}

export interface ImportPreview {
  source: string;
  detail: string;
  items: ImportPreviewItem[];
  counts: Record<ImportStatus, number>;
  unknown_codes: Record<string, number>;
  warnings: string[];
  reader: ImportReader;
  low_confidence: number;
}

/** text: texto del fichero, sin red. vision: IA opcional (planos escaneados o imágenes). */
export type ImportReader = "text" | "vision";

export interface VisionSettings {
  schema_version: 1;
  enabled: boolean;
  model: string;
  effort: "low" | "medium" | "high";
  max_pages: number;
  grid: number;
}

export interface VisionStatus {
  settings: VisionSettings;
  has_api_key: boolean;
  key_store_error: string | null;
  pdf_available: boolean;
  sdk_available: boolean;
}

export interface ImportApplyItem {
  id: string;
  name: string;
  action: "template" | "analog_input" | "digital_input";
  template_id?: string | null;
  analog_kind?: string | null;
  digital_kind?: string | null;
  overrides?: Record<string, Json>;
}

export interface ImportApplyResult {
  created: string[];
  components: number;
  analog_inputs: number;
  digital_inputs: number;
}

// ───────────── Vista SCADA (sinóptico sobre el P&ID) ─────────────

export type SynopticKind = "water_tank" | "gas_tank" | "valve" | "motor" | "compressor" | "sensor" | "digital_sensor";

export interface SynopticLayout {
  schema_version: 1;
  revision: number;
  source_name: string | null;
  kind: "none" | "pdf_vector" | "pdf_raster" | "image";
  media_type: string | null;
  text_removed: boolean;
  page: number;
  page_count: number;
  width_px: number;
  height_px: number;
  symbol_scale: number;
}

export interface SynopticTarget {
  target: string;
  kind: SynopticKind;
  /** Válvula: on_off / proportional; sensor: PT, LT… */
  subkind: string | null;
  name: string;
}

export interface SynopticItem extends SynopticTarget {
  x: number;
  y: number;
  scale: number;
  source: "manual" | "text" | "vision";
  hidden: boolean;
}

/** Tag del plano que no es ningún equipo de la planta, con su posición. */
export interface SynopticFreeTag {
  tag: string;
  x: number;
  y: number;
}

export interface SynopticView {
  layout: SynopticLayout;
  items: SynopticItem[];
  unplaced: SynopticTarget[];
  unknown_tags: string[];
  free_tags?: SynopticFreeTag[];
}

export interface SynopticLocateResult {
  view: SynopticView;
  asked: number;
  found: number;
  detail: string;
}
