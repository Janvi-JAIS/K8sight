import "../styles/status-badge.css";

// K8sight's core rule: never let a value on screen look live when it isn't.
// This tiny component is the enforcement point - every data panel wraps its
// value with one of these so the person looking at it always knows what
// kind of number they're looking at.
const LABELS = {
  file: { text: "MODEL / FILE OUTPUT", cls: "tag-blue" },
  static: { text: "STATIC (NOT LIVE)", cls: "tag-gray" },
  historical: { text: "HISTORICAL EXPERIMENT DATA", cls: "tag-blue" },
  live: { text: "LIVE", cls: "tag-green" },
  placeholder: { text: "PLACEHOLDER", cls: "tag-amber" },
  pending: { text: "PENDING", cls: "tag-amber" },
  planned: { text: "PLANNED", cls: "tag-gray" },
};

export default function DataSourceTag({ kind }) {
  const cfg = LABELS[kind] || LABELS.placeholder;
  return <span className={`data-source-tag ${cfg.cls}`}>{cfg.text}</span>;
}
