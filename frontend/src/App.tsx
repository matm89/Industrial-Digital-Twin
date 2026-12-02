import { useEffect, useState } from "react";
import { EquipmentPage } from "./pages/Equipment";
import { MappingPage } from "./pages/Mapping";
import { PlcPage } from "./pages/Plc";
import { SimulationPage } from "./pages/Simulation";

const ROUTES = [
  { id: "equipos", label: "Equipos", page: <EquipmentPage /> },
  { id: "mapping", label: "Mapping PLC", page: <MappingPage /> },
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
      </header>
      <main className="page">{active.page}</main>
    </div>
  );
}
