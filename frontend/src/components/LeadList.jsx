import { ActionStatus, Priority, SourceTag } from "./Badges.jsx";

// Already sorted by score (highest first) by the API.
export default function LeadList({ leads, selectedId, onSelect }) {
  return (
    <section className="panel list">
      <div className="panel-head">
        <h2>Leads</h2>
        <span className="muted">{leads.length} · highest priority first</span>
      </div>
      {leads.length === 0 ? (
        <p className="empty">
          No leads yet. Send some with:
          <code>python3 scripts/generate_fake_leads.py --send http://localhost:8000/webhooks/leads</code>
        </p>
      ) : (
        <table>
          <thead>
            <tr>
              <th>Score</th>
              <th>Lead</th>
              <th>Source</th>
              <th>Stage</th>
              <th>Next action</th>
            </tr>
          </thead>
          <tbody>
            {leads.map((l) => (
              <tr
                key={l.id}
                className={l.id === selectedId ? "selected" : ""}
                onClick={() => onSelect(l.id)}
              >
                <td>
                  <div className="score">
                    <strong>{l.score}</strong>
                    <Priority value={l.priority} />
                  </div>
                </td>
                <td>
                  <div className="name">
                    {l.full_name || "(no name)"}
                    {l.suspicious_input && <span className="badge warn" title="Lead text tried to instruct the AI">⚠ injection</span>}
                  </div>
                  <div className="muted small">{l.city || "–"} · {l.phone || l.email}</div>
                </td>
                <td>
                  {l.sources.map((s) => <SourceTag key={s} source={s} />)}
                </td>
                <td><span className={`stage stage-${l.stage}`}>{l.stage}</span></td>
                <td>
                  {l.latest_action ? (
                    <>
                      <div className="small">{l.latest_action.action_type.replaceAll("_", " ")}</div>
                      <ActionStatus status={l.latest_action.status} />
                    </>
                  ) : (
                    <span className="muted small">–</span>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}
