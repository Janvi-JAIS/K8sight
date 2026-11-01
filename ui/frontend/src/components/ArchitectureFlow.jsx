import StatusBadge from "./StatusBadge";
import "../styles/architecture-flow.css";

// Renders the pipeline as a vertical flow. Takes the "architecture_stages"
// array straight from /api/overview - it does not invent stage names or
// statuses itself.
export default function ArchitectureFlow({ stages }) {
  if (!stages) return null;
  return (
    <div className="arch-flow">
      {stages.map((stage, i) => (
        <div key={stage.name} className="arch-flow-row">
          <div className="arch-flow-node">
            <div className="arch-flow-name">{stage.name}</div>
            <StatusBadge status={stage.status} small />
            {stage.note && <div className="arch-flow-note">{stage.note}</div>}
          </div>
          {i < stages.length - 1 && <div className="arch-flow-arrow">↓</div>}
        </div>
      ))}
    </div>
  );
}
