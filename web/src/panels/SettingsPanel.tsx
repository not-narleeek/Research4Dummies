import { useCallback, useEffect, useState } from "react";
import {
  connectApiKey,
  connectLocal,
  disconnectProviders,
  fetchOAuthStatus,
  fetchProviders,
  startOAuth,
  type OAuthStatus,
  type ProvidersResponse,
} from "../lib/api";

type ApiProvider = "anthropic" | "openai" | "custom" | "glm";

const API_PROVIDERS: ApiProvider[] = ["anthropic", "glm", "openai", "custom"];

// GLM is OpenAI-compatible; mainland endpoint by default, z.ai for international.
const GLM_BASE_URL = "https://open.bigmodel.cn/api/paas/v4";

export default function SettingsPanel({
  onChanged,
  companion,
  onCompanion,
}: {
  onChanged: () => void;
  /** Whether the companion offers its help on pages the document gets hard. */
  companion: boolean;
  onCompanion: (on: boolean) => void;
}) {
  const [providers, setProviders] = useState<ProvidersResponse | null>(null);

  // API key form
  const [apiProvider, setApiProvider] = useState<ApiProvider>("anthropic");
  const [apiKey, setApiKey] = useState("");
  const [apiModel, setApiModel] = useState("");
  const [apiBaseUrl, setApiBaseUrl] = useState("");

  // Local form
  const [localBaseUrl, setLocalBaseUrl] = useState("http://localhost:11434/v1");
  const [localModel, setLocalModel] = useState("");

  // OAuth
  const [oauth, setOauth] = useState<OAuthStatus>({ state: "idle" });
  const [oauthPolling, setOauthPolling] = useState(false);

  const [busy, setBusy] = useState<"api" | "local" | null>(null);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    try {
      const [listed, oauthStatus] = await Promise.all([fetchProviders(), fetchOAuthStatus()]);
      setProviders(listed);
      setOauth(oauthStatus);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  // Poll OAuth status every 2s while a flow is pending.
  useEffect(() => {
    if (!oauthPolling) return;
    let stop = false;
    const tick = async () => {
      while (!stop) {
        try {
          const s = await fetchOAuthStatus();
          if (stop) return;
          setOauth(s);
          if (s.state === "connected" || s.state === "error") {
            setOauthPolling(false);
            void refresh();
            onChanged();
            return;
          }
        } catch {
          if (stop) return;
        }
        await new Promise<void>((r) => setTimeout(r, 2000));
      }
    };
    void tick();
    return () => {
      stop = true;
    };
  }, [oauthPolling, refresh, onChanged]);

  const run = async (kind: "api" | "local", fn: () => Promise<void>) => {
    setBusy(kind);
    setError(null);
    try {
      await fn();
      await refresh();
      onChanged();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(null);
    }
  };

  const submitApiKey = () =>
    run("api", async () => {
      await connectApiKey({
        provider: apiProvider,
        model: apiModel.trim(),
        base_url:
          apiProvider === "custom"
            ? apiBaseUrl.trim() || undefined
            : apiProvider === "glm"
              ? apiBaseUrl.trim() || GLM_BASE_URL
              : undefined,
        api_key: apiKey,
      });
      setApiKey("");
    });

  const submitLocal = () =>
    run("local", async () => {
      await connectLocal({ base_url: localBaseUrl.trim(), model: localModel.trim() });
    });

  const startOAuthFlow = async () => {
    setError(null);
    try {
      const { authorize_url } = await startOAuth();
      window.open(authorize_url, "_blank");
      setOauth({ state: "pending" });
      setOauthPolling(true);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  };

  const disconnect = () =>
    run("api", async () => {
      await disconnectProviders();
    });

  const active = providers?.active ?? null;

  return (
    <div className="panel-settings">
      <Section label="API KEY">
        {API_PROVIDERS.map((p) => (
          <label key={p} className="radio-row">
            <input
              type="radio"
              name="api-provider"
              checked={apiProvider === p}
              onChange={() => setApiProvider(p)}
            />
            {p}
          </label>
        ))}
        <input
          className="field"
          placeholder="model (e.g. claude-sonnet-4-5)"
          value={apiModel}
          onChange={(e) => setApiModel(e.target.value)}
        />
        {(apiProvider === "custom" || apiProvider === "glm") && (
          <input
            className="field"
            placeholder={
              apiProvider === "glm"
                ? "base_url (bigmodel.cn · z.ai: /api/paas/v4 · Coding Plan: /api/coding/paas/v4)"
                : "base_url (OpenAI-compatible)"
            }
            value={apiBaseUrl}
            onChange={(e) => setApiBaseUrl(e.target.value)}
          />
        )}
        <input
          className="field"
          type="password"
          placeholder="api key"
          value={apiKey}
          onChange={(e) => setApiKey(e.target.value)}
        />
        <button className="btn" onClick={submitApiKey} disabled={busy !== null || !apiKey}>
          {busy === "api" ? "Connecting…" : "Connect"}
        </button>
      </Section>

      <Section label="LOCAL">
        <input
          className="field"
          placeholder="base_url"
          value={localBaseUrl}
          onChange={(e) => setLocalBaseUrl(e.target.value)}
        />
        <input
          className="field"
          placeholder="model"
          value={localModel}
          onChange={(e) => setLocalModel(e.target.value)}
        />
        <button className="btn" onClick={submitLocal} disabled={busy !== null || !localModel}>
          {busy === "local" ? "Connecting…" : "Connect"}
        </button>
      </Section>

      <Section label="WHILE READING">
        <label className="settings-check">
          <input type="checkbox" checked={companion} onChange={(e) => onCompanion(e.target.checked)} />
          Offer help on the pages a document gets hard
        </label>
      </Section>

      <Section label="CLAUDE SUBSCRIPTION">
        <div className="mono oauth-state">state: {oauthPolling ? "pending" : oauth.state}</div>
        {oauth.state === "error" && oauth.detail && (
          <div className="oauth-detail">{oauth.detail}</div>
        )}
        <button className="btn" onClick={startOAuthFlow} disabled={oauthPolling}>
          {oauthPolling ? "Waiting for authorization…" : "Connect with Claude"}
        </button>
      </Section>

      <Section label="ACTIVE">
        <div className="mono">{active ?? "none"}</div>
        {providers?.providers
          .filter((p) => p.connected || p.detail)
          .map((p) => (
            <div key={p.type} className={`provider-row${p.connected ? "" : " failed"}`}>
              <span className="mono">{p.type}</span>
              {p.connected && p.model && <span className="provider-detail">{p.model}</span>}
              {!p.connected && <span className="provider-fail-detail">{p.detail}</span>}
            </div>
          ))}
        <button className="btn btn-danger" onClick={disconnect} disabled={busy !== null || !active}>
          Disconnect
        </button>
      </Section>

      {error && <div className="panel-error">{error}</div>}
    </div>
  );
}

function Section({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <section className="settings-section">
      <h3 className="section-label">{label}</h3>
      {children}
    </section>
  );
}
