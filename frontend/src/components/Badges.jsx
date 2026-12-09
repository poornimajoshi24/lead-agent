export function Priority({ value }) {
  return <span className={`badge priority-${value}`}>{value}</span>;
}

export function SourceTag({ source }) {
  return <span className={`tag source-${source}`}>{source === "meta" ? "Meta" : "Google"}</span>;
}

const STATUS_TEXT = {
  pending_approval: "waiting for approval",
  scheduled: "scheduled (quiet hours)",
  executed: "sent (simulated)",
  rejected: "rejected",
  blocked: "blocked by policy",
  cancelled: "cancelled",
  no_action: "no action",
};

export function ActionStatus({ status }) {
  return <span className={`status status-${status}`}>{STATUS_TEXT[status] || status}</span>;
}
