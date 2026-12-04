// Presencia de la pestaña: el ejecutable se cierra cuando se cierra la última pestaña.
// sendBeacon sobrevive al cierre de la página, a diferencia de fetch normal.

function newClientId(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  // sin contexto seguro (http por IP de la red) no hay randomUUID
  return `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12)}`;
}

const clientId = newClientId();
const base = `/api/v1/session/clients/${clientId}`;

function beacon(url: string): void {
  if (typeof navigator.sendBeacon === "function" && navigator.sendBeacon(url)) return;
  void fetch(url, { method: "POST", keepalive: true }).catch(() => undefined);
}

export function trackSession(): void {
  beacon(base);
  // pageshow con persisted: la página vuelve de la caché atrás/adelante del navegador
  window.addEventListener("pageshow", (e) => {
    if (e.persisted) beacon(base);
  });
  window.addEventListener("pagehide", () => beacon(`${base}/close`));
}
