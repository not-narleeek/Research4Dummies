import { useEffect, useState } from "react";
import PdfViewer from "./viewer/PdfViewer";
import SettingsPanel from "./panels/SettingsPanel";
import AgentPanel from "./panels/AgentPanel";
import { fetchProviders, type ProvidersResponse } from "./lib/api";

type Tab = "agent" | "settings";

export default function App() {
  const [tab, setTab] = useState<Tab>("agent");
  const [providers, setProviders] = useState<ProvidersResponse | null>(null);

  const refreshProviders = () => {
    fetchProviders()
      .then(setProviders)
      .catch(() => setProviders({ active: null, providers: [] }));
  };
  useEffect(refreshProviders, []);

  const active = providers?.active ?? null;

  return (
    <div className="app-root">
      <div className="viewer-fill">
        <PdfViewer />
      </div>
      <aside className="sidebar">
        <div className="sidebar-tabs">
          <button
            className={`sidebar-tab ${tab === "agent" ? "active" : ""}`}
            onClick={() => setTab("agent")}
          >
            AGENT
          </button>
          <button
            className={`sidebar-tab ${tab === "settings" ? "active" : ""}`}
            onClick={() => setTab("settings")}
          >
            SETTINGS
          </button>
        </div>
        <div className="sidebar-body">
          {tab === "agent" ? (
            <AgentPanel activeProvider={active} />
          ) : (
            <SettingsPanel onChanged={refreshProviders} />
          )}
        </div>
      </aside>
    </div>
  );
}
