import { useCallback, useEffect, useState } from "react";
import { api } from "../api.js";
import { ActionStatus, Priority, SourceTag } from "./Badges.jsx";
import AgentSteps from "./AgentSteps.jsx";

const OPEN = ["pending_approval", "scheduled"];

function fmt(iso) {
  if (!iso) return "";
  return new Date(iso + "Z").toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short" });
}

export default function LeadDetail({ leadId, onChanged }) {
  const [lead, setLead] = useState(null);
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState(null);

  const load = useCallback(async () => {
    if (!leadId) return;
    try {
      setLead(await api.lead(leadId));
    } catch (e) {
      setNote({ kind: "error", text: e.message });
    }
  }, [leadId]);

  useEffect(() => {
    setLead(null);
    setNote(null);
    load();
    const t = setInterval(load, 3000); // so a STOP reply shows up live
    return () => clearInterval(t);
  }, [load]);

  // The action to show: the open one if any, else the newest.
  const actions = lead ? [...lead.actions].reverse() : [];
  const current = actions.find((a) => OPEN.includes(a.status)) || actions[0];
  const currentId = current?.id;
  const currentMessage = current?.message;
  useEffect(() => setDraft(currentMessage || ""), [currentId, currentMessage]);

  async function act(fn, okText) {
    setBusy(true);
    try {
      const res = await fn();
      setNote({ kind: "ok", text: okText(res) });
      await load();
      onChanged();
    } catch (e) {
      setNote({ kind: "error", text: e.message });
    } finally {
      setBusy(false);
    }
  }

  if (!leadId) {
    return (
      <section className="panel detail empty-detail">
        <p className="muted">Click a lead to see its score, the agent's reasoning and the proposed action.</p>
      </section>
    );
  }
  if (!lead) return <section className="panel detail"><p className="muted">Loading…</p></section>;

  const pending = current?.status === "pending_approval";

  return (
    <section className="panel detail">
      <div className="detail-head">
        <div>
          <h2>{lead.full_name || "(no name)"}</h2>
          <div className="muted small">
            {[lead.phone, lead.email, lead.city].filter(Boolean).join(" · ")}
          </div>
          <div className="chips">
            {lead.sources.map((s) => <SourceTag key={s} source={s} />)}
            <span className="tag">{lead.platform}</span>
            {lead.campaign && <span className="tag">{lead.campaign}</span>}
            <span className={`stage stage-${lead.stage}`}>{lead.stage}</span>
            {lead.opted_out && <span className="badge priority-cold">opted out</span>}
            {lead.suspicious_input && <span className="badge warn">⚠ text tried to instruct the AI</span>}
            <span className="tag">{lead.whatsapp_consent ? "WhatsApp OK" : "no WhatsApp consent"}</span>
          </div>
        </div>
        <div className="big-score">
          <strong>{lead.score}</strong>
          <Priority value={lead.priority} />
        </div>
      </div>

      {note && <div className={`banner ${note.kind}`}>{note.text}</div>}

      <h3>Why this score</h3>
      <ul className="breakdown">
        {lead.score_breakdown.map((b) => (
          <li key={b.factor}>
            <span className={`pts ${b.points ? "" : "zero"}`}>+{b.points}</span>
            <span className="factor">{b.factor}</span>
            <span className="muted">{b.reason}</span>
          </li>
        ))}
      </ul>

      <h3>Proposed action</h3>
      {!current ? (
        <p className="muted">No action yet.</p>
      ) : (
        <div className={`action-card status-border-${current.status}`}>
          <div className="action-top">
            <strong>{current.action_type.replaceAll("_", " ")}</strong>
            <span className="tag">{current.channel}</span>
            <ActionStatus status={current.status} />
            <span className="muted small">
              by {current.decided_by === "llm" ? "AI agent" : current.decided_by}
            </span>
          </div>
          <p className="reason">{current.reason}</p>
          {current.policy_checks?.guardrail_problems?.length > 0 && (
            <p className="banner error small">Message guardrail: {current.policy_checks.guardrail_problems.join("; ")}</p>
          )}
          {current.details?.cancel_reason && (
            <p className="banner error small">Cancelled: {current.details.cancel_reason}</p>
          )}
          {current.details?.fallback_reason && (
            <p className="muted small">Fallback used: {current.details.fallback_reason}</p>
          )}
          {current.scheduled_for && (
            <p className="small">Scheduled for {fmt(current.scheduled_for)} (quiet hours)</p>
          )}
          {current.action_type !== "no_action" && (
            <textarea
              value={draft}
              onChange={(e) => setDraft(e.target.value)}
              disabled={!pending || busy}
              rows={4}
            />
          )}
          {pending && (
            <div className="buttons">
              <button
                className="approve"
                disabled={busy}
                onClick={() =>
                  act(
                    () => api.approve(current.id, draft !== current.message ? draft : null),
                    (r) => (r.status === "executed" ? "Approved: logged as sent (simulated)."
                      : r.status === "scheduled" ? "Approved: scheduled for after quiet hours."
                      : `Not sent: ${r.status} by policy.`)
                  )
                }
              >
                Approve
              </button>
              <button className="reject" disabled={busy} onClick={() => act(() => api.reject(current.id), () => "Rejected.")}>
                Reject
              </button>
            </div>
          )}
          <PolicyChecks checks={current.policy_checks?.checks} when={current.status === "cancelled" ? "when proposed" : ""} />
        </div>
      )}

      <div className="row-between">
        <h3>Agent reasoning</h3>
        <button
          className="ghost"
          disabled={busy}
          onClick={() => act(() => api.runAgent(lead.id), (r) => `Agent ran (${r.mode}): ${r.action.action_type.replaceAll("_", " ")}.`)}
        >
          Run agent again
        </button>
      </div>
      <AgentSteps steps={current?.details?.steps} mode={current?.details?.mode} usage={current?.details?.usage} />

      <h3>History</h3>
      <ul className="timeline">
        {[...lead.events].reverse().map((e) => (
          <li key={`e${e.id}`}>
            <span className="muted small">{fmt(e.created_at)}</span> {e.type.replaceAll("_", " ")}
            {e.source && <span className="muted small"> · {e.source}</span>}
            {e.payload?.text && <span className="quote"> “{e.payload.text}”</span>}
          </li>
        ))}
        {actions.slice(1).map((a) => (
          <li key={`a${a.id}`}>
            <span className="muted small">{fmt(a.created_at)}</span> action: {a.action_type.replaceAll("_", " ")}{" "}
            <ActionStatus status={a.status} />
          </li>
        ))}
      </ul>
    </section>
  );
}

function PolicyChecks({ checks, when }) {
  if (!checks || checks.length === 0) return null;
  return (
    <details className="policy">
      <summary>Policy checks{when ? ` ${when}` : ""} ({checks.filter((c) => c.passed).length}/{checks.length} passed)</summary>
      <ul>
        {checks.map((c) => (
          <li key={c.rule} className={c.passed ? "pass" : "fail"}>
            <span>{c.passed ? "✓" : "✗"}</span> <code>{c.rule}</code> <span className="muted">{c.detail}</span>
          </li>
        ))}
      </ul>
    </details>
  );
}
