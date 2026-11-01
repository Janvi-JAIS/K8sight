import { useEffect, useState } from "react";
import { api } from "../services/api";
import Card from "../components/Card";
import DataSourceTag from "../components/DataSourceTag";
import "../styles/page.css";

function pct(value) {
  return `${(value * 100).toFixed(2)}%`;
}

function num(value) {
  return Number(value).toFixed(2);
}

export default function MlAnalysis() {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);

  useEffect(() => {
    Promise.all([api.mlClassification(), api.mlForecasting()])
      .then(([classification, forecasting]) => {
        setData({ classification, forecasting });
      })
      .catch((e) => setError(e.message));
  }, []);

  if (error) {
    return (
      <div className="page">
        <h1>ML Analysis</h1>
        <Card title="Backend not reachable">
          <p>{error}</p>
          <p className="muted">
            Check that the FastAPI backend is running on port 8000.
          </p>
        </Card>
      </div>
    );
  }

  if (!data) {
    return (
      <div className="page">
        <h1>ML Analysis</h1>
        <p className="muted">Loading ML results...</p>
      </div>
    );
  }

  const classification = data.classification;
  const forecasting = data.forecasting;

  const selectedModel = classification.metrics.selection.selected;
  const selectedMetrics =
    classification.metrics.models[selectedModel];

  const classResults =
    classification.metrics.selected_model_test_metrics ||
    classification.metrics.selected_model_per_class || {};

  const classRows = Object.entries(classResults).filter(
    ([key]) =>
      !["accuracy", "macro avg", "weighted avg"].includes(key)
  );

  const confusionMatrix = classification.confusion_matrix || [];

  const predictionColumns =
    confusionMatrix.length > 0
      ? Object.keys(confusionMatrix[0]).filter((key) => key !== "")
      : [];

  const forecastPatterns =
    Object.entries(forecasting.metrics.per_pattern || {});

  return (
    <div className="page">
      <h1>ML Analysis</h1>
      <p className="page-subtitle">
        Five-class workload classification and CPU forecasting evaluated across multi-run benchmark datasets.
      </p>

      <div className="grid grid-3">
        <Card title="Selected Classifier">
          <div className="big-number">
            {selectedModel.replaceAll("_", " ")}
          </div>
          <DataSourceTag kind="file" />
        </Card>

        <Card title="Accuracy">
          <div className="big-number">
            {pct(selectedMetrics.accuracy)}
          </div>
          <span className="muted">
            {classification.metrics.validation?.test_windows
              ? `${classification.metrics.validation.test_windows} held-out test windows`
              : "held-out validation"}
          </span>
        </Card>

        <Card title="Macro-F1">
          <div className="big-number">
            {num(selectedMetrics.macro_f1)}
          </div>
          <span className="muted">classification metric</span>
        </Card>

        <Card title="Forecast Horizon">
          <div className="big-number">
            {forecasting.metrics.horizon_seconds}s
          </div>
          <span className="muted">
            {forecasting.metrics.horizon_steps} forecast steps
          </span>
        </Card>

        <Card title="Workload Patterns">
          <div className="big-number">
            {forecastPatterns.length}
          </div>
          <span className="muted">patterns forecasted</span>
        </Card>

        <Card title="Balanced Accuracy">
          <div className="big-number">
            {pct(selectedMetrics.balanced_accuracy)}
          </div>
          <span className="muted">classification metric</span>
        </Card>
      </div>

      <Card title="Classifier Model Comparison">
        <table className="status-table">
          <thead>
            <tr>
              <td><strong>Model</strong></td>
              <td><strong>Accuracy</strong></td>
              <td><strong>Balanced Accuracy</strong></td>
              <td><strong>Macro-F1</strong></td>
            </tr>
          </thead>
          <tbody>
            {Object.entries(classification.metrics.models).map(
              ([model, metrics]) => (
                <tr key={model}>
                  <td>{model.replaceAll("_", " ")}</td>
                  <td>{pct(metrics.accuracy)}</td>
                  <td>{pct(metrics.balanced_accuracy)}</td>
                  <td>{num(metrics.macro_f1)}</td>
                </tr>
              )
            )}
          </tbody>
        </table>

        <p className="muted">
          Selected model: {selectedModel.replaceAll("_", " ")}
          {classification.metrics.selection?.rule ? ` (${classification.metrics.selection.rule})` : ""}
        </p>
        {classification.metrics.validation?.scheme && (
          <p className="muted">
            Validation: {classification.metrics.validation.scheme}
            {classification.metrics.validation.train_windows && classification.metrics.validation.test_windows && (
              <> · {classification.metrics.validation.train_windows} train windows, {classification.metrics.validation.test_windows} test windows</>
            )}
            {classification.metrics.validation.zero_run_overlap && " · zero run overlap"}
          </p>
        )}
        <DataSourceTag kind="file" />
      </Card>

      <Card title="Per-Class Classification Performance">
        <table className="status-table">
          <thead>
            <tr>
              <td><strong>Pattern</strong></td>
              <td><strong>Precision</strong></td>
              <td><strong>Recall</strong></td>
              <td><strong>F1</strong></td>
              <td><strong>Support</strong></td>
            </tr>
          </thead>
          <tbody>
            {classRows.map(([pattern, metrics]) => (
              <tr key={pattern}>
                <td>{pattern}</td>
                <td>{pct(metrics.precision)}</td>
                <td>{pct(metrics.recall)}</td>
                <td>{pct(metrics["f1-score"])}</td>
                <td>{metrics.support}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>

      <Card title="Confusion Matrix">
        <table className="status-table">
          <thead>
            <tr>
              <td><strong>Actual \ Predicted</strong></td>
              {predictionColumns.map((column) => (
                <td key={column}>
                  <strong>{column.replace("pred_", "")}</strong>
                </td>
              ))}
            </tr>
          </thead>
          <tbody>
            {confusionMatrix.map((row, index) => (
              <tr key={index}>
                <td>
                  <strong>
                    {row[""].replace("true_", "")}
                  </strong>
                </td>
                {predictionColumns.map((column) => (
                  <td key={column}>{row[column]}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </Card>

      <Card title="Forecasting Results">
        <table className="status-table">
          <thead>
            <tr>
              <td><strong>Pattern</strong></td>
              <td><strong>Selected Model</strong></td>
              <td><strong>MAE</strong></td>
              <td><strong>RMSE</strong></td>
              <td><strong>Naive MAE</strong></td>
            </tr>
          </thead>
          <tbody>
            {forecastPatterns.map(([pattern, result]) => (
              <tr key={pattern}>
                <td>{pattern}</td>
                <td>{result.selected}</td>
                <td>{num(result.mae)} m</td>
                <td>{num(result.rmse)} m</td>
                <td>{num(result.naive_mae)} m</td>
              </tr>
            ))}
          </tbody>
        </table>

        <p className="muted">
          Target: {forecasting.metrics.target} | Horizon:{" "}
          {forecasting.metrics.horizon_seconds} seconds
        </p>
        <DataSourceTag kind="file" />
      </Card>

      <Card title="Model Limitations">
        <div style={{ marginBottom: "12px" }}>
          <strong style={{ fontSize: "0.85rem", color: "var(--text)" }}>Classification Limitations:</strong>
          {Array.isArray(classification.limitations) && classification.limitations.length > 0 ? (
            <ul style={{ margin: "6px 0 0 18px", padding: 0 }}>
              {classification.limitations.map((lim, index) => (
                <li key={index} className="muted" style={{ marginBottom: "4px", fontSize: "0.82rem" }}>{lim}</li>
              ))}
            </ul>
          ) : (
            <p className="muted">{classification.limitation}</p>
          )}
        </div>
        <div>
          <strong style={{ fontSize: "0.85rem", color: "var(--text)" }}>Forecasting Limitations:</strong>
          <p className="muted" style={{ marginTop: "4px" }}>{forecasting.limitation}</p>
        </div>
      </Card>
    </div>
  );
}
