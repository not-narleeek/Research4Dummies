import { useEffect, useState } from "react";

type Health = { status: string; app: string };

export default function App() {
  const [health, setHealth] = useState<Health | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    fetch("/api/health")
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error(`HTTP ${r.status}`))))
      .then(setHealth)
      .catch((e: unknown) => setError(e instanceof Error ? e.message : String(e)));
  }, []);

  return (
    <main style={{ fontFamily: "monospace", padding: "2rem" }}>
      <h1>Research4Dummies</h1>
      <p>Scaffold ready — P0 starts here.</p>
      {health && (
        <p>
          API: {health.status} ({health.app})
        </p>
      )}
      {error && <p style={{ color: "crimson" }}>API unreachable: {error}</p>}
    </main>
  );
}
