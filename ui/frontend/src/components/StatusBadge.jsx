import "../styles/status-badge.css";

// Every status word used anywhere in K8sight funnels through this one
// component, so "Pending" always looks like "Pending" everywhere - no page
// invents its own color for the same word.
const STATUS_STYLES = {
  connected: "badge-green",
  running: "badge-green",
  available: "badge-green",
  implemented: "badge-green",
  pending: "badge-amber",
  planned: "badge-gray",
  unavailable: "badge-red",
};

export default function StatusBadge({ status, small }) {
  const key = (status || "").toLowerCase();
  const cls = STATUS_STYLES[key] || "badge-gray";
  return (
    <span className={`status-badge ${cls} ${small ? "status-badge-sm" : ""}`}>
      {status}
    </span>
  );
}
