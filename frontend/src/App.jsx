import { useCallback, useEffect, useState } from "react";
import { api } from "./api.js";
import StatsBar from "./components/StatsBar.jsx";
import LeadList from "./components/LeadList.jsx";
import LeadDetail from "./components/LeadDetail.jsx";

const POLL_MS = 3000; // new leads show up on their own during the demo

export default function App() {
  const [stats, setStats] = useState(null);
  const [leads, setLeads] = useState([]);
  const [selectedId, setSelectedId] = useState(null);
  const [error, setError] = useState(null);

  const refresh = useCallback(async () => {
    try {
      const [s, l] = await Promise.all([api.stats(), api.leads()]);
      setStats(s);
      setLeads(l);
      setError(null);
    } catch (e) {
      setError(`Can't reach the API (${e.message}). Is the backend running on port 8000?`);
    }
  }, []);

  useEffect(() => {
    refresh();
    const t = setInterval(refresh, POLL_MS);
    return () => clearInterval(t);
  }, [refresh]);

  return (
    <div className="app">
      <header className="topbar">
        <div>
          <h1>Lead Agent</h1>
          <p className="muted">UrbanNest Homes · leads from Meta & Google Ads · sends are simulated</p>
        </div>
      </header>

      {error && <div className="banner error">{error}</div>}
      <StatsBar stats={stats} />

      <main className="layout">
        <LeadList leads={leads} selectedId={selectedId} onSelect={setSelectedId} />
        <LeadDetail leadId={selectedId} onChanged={refresh} />
      </main>
    </div>
  );
}
