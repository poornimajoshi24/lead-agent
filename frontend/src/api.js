// All calls to the FastAPI backend live here.
const BASE = import.meta.env.VITE_API_URL || "http://localhost:8000";

async function request(path, options = {}) {
  const res = await fetch(BASE + path, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(body.detail || `HTTP ${res.status}`);
  return body;
}

export const api = {
  stats: () => request("/stats"),
  leads: () => request("/leads"),
  lead: (id) => request(`/leads/${id}`),
  approve: (actionId, message) =>
    request(`/actions/${actionId}/approve`, { method: "POST", body: JSON.stringify({ message }) }),
  reject: (actionId) => request(`/actions/${actionId}/reject`, { method: "POST" }),
  runAgent: (leadId) => request(`/leads/${leadId}/run-agent`, { method: "POST" }),
};
