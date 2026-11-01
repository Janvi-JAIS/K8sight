import { useEffect, useState } from "react";
import { api } from "../services/api";
import Card from "../components/Card";
import StatusBadge from "../components/StatusBadge";
import "../styles/page.css";

// This page IS fully wired - /api/system does a real file/folder existence
// check, so this page's statuses are honest today, not a placeholder.
export default function System() {
  const [data, setData] = useState(null);
  useEffect(() => { api.system().then(setData).catch(() => setData(null)); }, []);

  return (
    <div className="page">
      <h1>System</h1>
      <p className="page-subtitle">Component status - checked against real files where possible.</p>
      <Card>
        <table className="status-table">
          <tbody>
            {data?.components.map((c) => (
              <tr key={c.name}>
                <td>{c.name}</td>
                <td><StatusBadge status={c.status} /></td>
                <td className="muted">{c.note || ""}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>
    </div>
  );
}
