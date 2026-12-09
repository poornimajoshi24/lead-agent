const CARDS = [
  { key: "total_leads", label: "Total leads" },
  { key: "hot_leads", label: "Hot leads (70+)" },
  { key: "actions_pending", label: "Actions pending" },
  { key: "blocked_by_policy", label: "Blocked by policy" },
];

export default function StatsBar({ stats }) {
  return (
    <section className="stats">
      {CARDS.map((c) => (
        <div key={c.key} className={`stat stat-${c.key}`}>
          <div className="stat-value">{stats ? stats[c.key] : "–"}</div>
          <div className="stat-label">{c.label}</div>
        </div>
      ))}
    </section>
  );
}
