// Turns each stored agent step into one readable line.
function summary(step) {
  const r = step.result || {};
  switch (step.tool) {
    case "get_lead":
      return `Read the lead: allowed channels ${(r.allowed_channels || []).join(", ") || "none"}`;
    case "get_score":
      return `Score ${r.score} (${r.priority}): ${r.summary || ""}`;
    case "get_history":
      return `Looked at history: ${(r.events || []).length} events, ${(r.past_actions || []).length} past actions`;
    case "check_policy":
      return `Checked ${step.args?.channel}: ${r.outcome}${r.reasons?.length ? " (" + r.reasons.join("; ") + ")" : ""}`;
    case "propose_action":
      if (r.error) return `Proposal rejected: ${r.error}`;
      if (r.accepted === false) return `Proposed ${step.args?.action_type}: blocked by policy (${(r.blocked_by_policy || []).join("; ")})`;
      return `Proposed ${step.args?.action_type}: accepted (${r.outcome})`;
    case "fallback":
      return `Fallback rules used (${r.why}) → ${r.decision}`;
    case null:
    case undefined:
      return "Answered without using a tool";
    default:
      return r.error ? `${step.tool}: ${r.error}` : step.tool;
  }
}

export default function AgentSteps({ steps, mode, usage }) {
  if (!steps || steps.length === 0) return <p className="muted">No agent run yet.</p>;
  return (
    <>
      <p className="muted small">
        {mode === "llm" ? "Decided by the AI agent (max 5 steps)" : "Decided by the rule-based fallback"}
      </p>
      {usage && usage.llm_calls > 0 && (
        <p className="usage small">
          {usage.model} · {usage.llm_calls} AI calls · {usage.prompt_tokens + usage.completion_tokens} tokens ·{" "}
          {usage.seconds}s{usage.retries ? ` · ${usage.retries} rate-limit retries` : ""}
        </p>
      )}
      <ol className="steps">
        {steps.map((s, i) => (
          <li key={i} className={s.tool === "fallback" ? "fallback" : ""}>
            <span className="step-no">{s.step}</span>
            <div>
              <code>{s.tool || "thinking"}</code>
              <div>{summary(s)}</div>
              {s.thought && s.tool !== "fallback" && <div className="muted small">“{s.thought}”</div>}
            </div>
          </li>
        ))}
      </ol>
    </>
  );
}
