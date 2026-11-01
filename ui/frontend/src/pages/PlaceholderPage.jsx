import Card from "../components/Card";
import "../styles/page.css";

// Used by every nav page not yet built out. Never shows fake data - just
// says plainly what this page will show and which endpoint it will call.
export default function PlaceholderPage({ title, endpoint, description }) {
  return (
    <div className="page">
      <h1>{title}</h1>
      <Card title="Not yet built in this increment">
        <p>{description}</p>
        {endpoint && (
          <p className="muted">
            Backend endpoint already implemented and ready: <code>{endpoint}</code>
          </p>
        )}
      </Card>
    </div>
  );
}
