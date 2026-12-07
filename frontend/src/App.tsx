import { useEffect, useState } from "react";
import { api } from "./api";
import { EquipmentPage } from "./pages/Equipment";
import { MappingPage } from "./pages/Mapping";
import { OpcUaExplorerPage } from "./pages/OpcUaExplorer";
import { PlcPage } from "./pages/Plc";
import { S7ExplorerPage } from "./pages/S7Explorer";
import { SimulationPage } from "./pages/Simulation";
import type { VersionInfo } from "./types";

const FE_VERSION = __APP_VERSION__;

const ROUTES = [
  { id: "equipos", label: "Equipos", page: <EquipmentPage /> },
  { id: "mapping", label: "Mapping PLC", page: <MappingPage /> },
  { id: "opcua", label: "Explorador OPC UA", page: <OpcUaExplorerPage /> },
  { id: "s7", label: "Explorador S7", page: <S7ExplorerPage /> },
  { id: "plc", label: "Conexión PLC", page: <PlcPage /> },
  { id: "simulacion", label: "Simulación", page: <SimulationPage /> },
] as const;

function currentRoute(): string {
  const id = window.location.hash.replace(/^#\/?/, "");
  return ROUTES.some((r) => r.id === id) ? id : "equipos";
}

export function App() {
  const [route, setRoute] = useState(currentRoute());
  const [online, setOnline] = useState<boolean | null>(null);

  useEffect(() => {
    const onHash = () => setRoute(currentRoute());
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  useEffect(() => {
    const check = () =>
      fetch("/api/v1/health")
        .then((r) => setOnline(r.ok))
        .catch(() => setOnline(false));
    void check();
    const timer = setInterval(() => void check(), 5000);
    return () => clearInterval(timer);
  }, []);

  // versiones: al conectar con el BE; cada 15 s mientras el BE consulta GitHub, luego cada 10 min
  const [version, setVersion] = useState<VersionInfo | null>(null);
  useEffect(() => {
    if (!online) return;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let cancelled = false;
    const load = async () => {
      const info = await api.version().catch(() => null);
      if (cancelled) return;
      setVersion(info);
      const pending = info === null || info.update.state === "checking";
      timer = setTimeout(() => void load(), pending ? 15_000 : 600_000);
    };
    void load();
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [online]);

  const active = ROUTES.find((r) => r.id === route) ?? ROUTES[0];
  return (
    <div className="app">
      <header className="topbar">
        <span className="brand">Industrial Twin</span>
        {ROUTES.map((r) => (
          <a key={r.id} href={`#/${r.id}`} className={r.id === route ? "active" : ""}>
            {r.label}
          </a>
        ))}
        <span className="spacer" />
        <span className="conn">{online === null ? "…" : online ? "● Backend conectado" : "○ Backend sin conexión"}</span>
        <Versions info={online ? version : null} />
      </header>
      <main className="page">{active.page}</main>
    </div>
  );
}

function Versions({ info }: { info: VersionInfo | null }) {
  const be = info?.backend;
  const mismatch = be !== undefined && be !== FE_VERSION;
  const u = info?.update;
  let github: JSX.Element | null = null;
  if (u?.state === "update_available" && u.latest) {
    const how = info?.auto_update
      ? "Reinicia la aplicación para instalarla automáticamente"
      : "Descárgala desde GitHub";
    github = (
      <a className="ver ver-new" href={u.release_url ?? undefined} target="_blank" rel="noreferrer" title={how}>
        ⬆ GitHub v{u.latest}
      </a>
    );
  } else if (u?.state === "up_to_date" && u.latest) {
    github = <span className="ver" title="Última versión publicada en GitHub">GitHub v{u.latest} ✓</span>;
  } else if (u?.state === "checking") {
    github = <span className="ver">GitHub …</span>;
  } else if (u?.state === "error") {
    github = <span className="ver" title={u.message ?? undefined}>GitHub ?</span>;
  }
  return (
    <>
      <span
        className={mismatch ? "ver ver-warn" : "ver"}
        title={mismatch ? "El backend y el frontend tienen versiones distintas" : "Versión del backend"}
      >
        BE v{be ?? "?"}
      </span>
      <span className={mismatch ? "ver ver-warn" : "ver"} title="Versión del frontend">
        FE v{FE_VERSION}
      </span>
      {github}
    </>
  );
}
