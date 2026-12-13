// Honest system status: every label is derived from what the backend reports.

const AI_LABEL = {
  active: { text: "Local AI active", dot: "good" },
  ready: { text: "Local AI ready", dot: "good" },
  loading: { text: "Model loading", dot: "warn pulse" },
  model_missing: { text: "Model not installed", dot: "bad" },
  unavailable: { text: "Ollama not running", dot: "bad" },
};

export function describeStatus(status, backendUp) {
  if (!backendUp) return { text: "NEXUS backend offline", dot: "bad" };
  if (!status) return { text: "Connecting", dot: "warn pulse" };
  return AI_LABEL[status.ai_state] || AI_LABEL.unavailable;
}

export default function StatusPill({ status, backendUp, generating, onClick }) {
  const ai = generating ? { text: "Generating", dot: "good pulse" } : describeStatus(status, backendUp);
  const network = status?.network;
  const model = status?.active_model?.replace(":latest", "");
  return (
    <button className="status-pill" onClick={onClick} title="Open system settings">
      <span className={`dot ${ai.dot}`} />
      <span>{ai.text}</span>
      {model && backendUp && <><span className="sep detail" /><span className="detail">{model}</span></>}
      {network && network !== "unknown" && (
        <><span className="sep detail" /><span className="detail">{network === "online" ? "Online" : "Offline"}</span></>
      )}
    </button>
  );
}
