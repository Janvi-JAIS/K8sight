"""
Regression tests for Locust shutdown statistics synchronization in K8sight.
Verifies that in-flight requests and failures completed during runner.quit()
are properly flushed to CSV and history files, maintaining exact parity with
terminal summary and eligibility_audit.
"""

from __future__ import annotations

import csv
import time
from pathlib import Path

import pytest

try:
    import gevent
    import locust.stats as stats
    from locust.env import Environment
    from locust import User, task
    HAVE_LOCUST = True
except ImportError:
    HAVE_LOCUST = False

from experiment_kit.generators.stats_sync import apply_stats_sync_patch


@pytest.fixture(autouse=True)
def setup_patch():
    if HAVE_LOCUST:
        apply_stats_sync_patch()


def test_apply_stats_sync_idempotent():
    """Verify apply_stats_sync_patch is safe and idempotent."""
    res1 = apply_stats_sync_patch()
    res2 = apply_stats_sync_patch()
    assert res1 == res2


@pytest.mark.skipif(not HAVE_LOCUST, reason="Locust not installed")
def test_stats_sync_unit_lifecycle(tmp_path):
    """
    Verify aggregate CSV and history reconcile when requests finish during the shutdown window.
    """
    prefix = str(tmp_path / "run_unit")
    env = Environment()
    env.stats.log_request("GET", "/", 120, 200)
    env.stats.log_request("GET", "/", 150, 200)

    writer = stats.StatsCSVFileWriter(env, stats.PERCENTILES_TO_REPORT, prefix, full_history=True)

    # First write at tick 1
    writer.requests_csv_writer.writerow(writer.requests_csv_columns)
    writer._requests_csv_data_start = writer.requests_csv_filehandle.tell()
    writer.stats_history_csv_writer.writerow(writer.stats_history_csv_columns)
    writer.failures_csv_writer.writerow(writer.failures_columns)
    writer.failures_csv_data_start = writer.failures_csv_filehandle.tell()
    writer.exceptions_csv_writer.writerow(writer.exceptions_columns)
    writer.exceptions_csv_data_start = writer.exceptions_csv_filehandle.tell()

    now = time.time()
    writer.requests_csv_filehandle.seek(writer._requests_csv_data_start)
    writer._requests_data_rows(writer.requests_csv_writer)
    writer.requests_csv_filehandle.truncate()
    writer._stats_history_data_rows(writer.stats_history_csv_writer, now)
    writer._last_history_timestamp = int(now)
    writer._last_history_request_count = env.stats.total.num_requests
    writer._last_history_failure_count = env.stats.total.num_failures
    writer.requests_flush()
    writer.stats_history_flush()

    assert env.stats.total.num_requests == 2

    # Simulate 3 in-flight requests completing during shutdown
    env.stats.log_request("GET", "/", 200, 200)
    env.stats.log_request("GET", "/", 250, 200)
    env.stats.log_request("GET", "/", 300, 200)

    terminal_requests = env.stats.total.num_requests
    assert terminal_requests == 5

    # Close files triggers patched flush
    writer.close_files()

    with open(prefix + "_stats.csv", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
        agg = [r for r in rows if r["Name"] == "Aggregated"][0]
        assert int(agg["Request Count"]) == terminal_requests

    with open(prefix + "_stats_history.csv", encoding="utf-8") as f:
        hist_rows = list(csv.DictReader(f))
        agg_hist = [r for r in hist_rows if r["Name"] == "Aggregated"]
        assert len(agg_hist) == 2
        last_hist = agg_hist[-1]
        assert int(last_hist["Total Request Count"]) == terminal_requests
        assert int(agg_hist[1]["Timestamp"]) > int(agg_hist[0]["Timestamp"])


@pytest.mark.skipif(not HAVE_LOCUST, reason="Locust not installed")
def test_stats_sync_no_requests_during_shutdown_no_duplicate(tmp_path):
    """
    Verify that if no requests finish during shutdown, history is not duplicated.
    """
    prefix = str(tmp_path / "run_idle")
    env = Environment()
    env.stats.log_request("GET", "/", 120, 200)

    writer = stats.StatsCSVFileWriter(env, stats.PERCENTILES_TO_REPORT, prefix, full_history=True)
    writer.requests_csv_writer.writerow(writer.requests_csv_columns)
    writer._requests_csv_data_start = writer.requests_csv_filehandle.tell()
    writer.stats_history_csv_writer.writerow(writer.stats_history_csv_columns)
    writer.failures_csv_writer.writerow(writer.failures_columns)
    writer.failures_csv_data_start = writer.failures_csv_filehandle.tell()
    writer.exceptions_csv_writer.writerow(writer.exceptions_columns)
    writer.exceptions_csv_data_start = writer.exceptions_csv_filehandle.tell()

    now = time.time()
    writer.requests_csv_filehandle.seek(writer._requests_csv_data_start)
    writer._requests_data_rows(writer.requests_csv_writer)
    writer.requests_csv_filehandle.truncate()
    writer._stats_history_data_rows(writer.stats_history_csv_writer, now)
    writer._last_history_timestamp = int(now)
    writer._last_history_request_count = env.stats.total.num_requests
    writer._last_history_failure_count = env.stats.total.num_failures
    writer.requests_flush()
    writer.stats_history_flush()

    # No requests arrive during shutdown
    writer.close_files()

    with open(prefix + "_stats_history.csv", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
        agg_hist = [r for r in rows if r["Name"] == "Aggregated"]
        assert len(agg_hist) == 1, "Idle shutdown must not append duplicate history row"


@pytest.mark.skipif(not HAVE_LOCUST, reason="Locust not installed")
def test_stats_sync_with_inflight_greenlet(tmp_path):
    """
    Test end-to-end greenlet runner shutdown where users have requests in flight.
    """
    prefix = str(tmp_path / "run_inflight")

    class LatencyUser(User):
        wait_time = lambda self: 0.05
        @task
        def do_work(self):
            # simulate 0.25s request latency
            gevent.sleep(0.25)
            self.environment.stats.log_request("GET", "/", 250, 100)

    env = Environment(user_classes=[LatencyUser])
    runner = env.create_local_runner()
    writer = stats.StatsCSVFileWriter(env, stats.PERCENTILES_TO_REPORT, prefix, full_history=True)
    writer_greenlet = gevent.spawn(writer.stats_writer)

    # Spawn 3 users for 0.8s so requests are actively in-flight
    runner.start(3, 5)
    gevent.sleep(0.8)

    # Trigger shutdown while users are active
    runner.quit()

    terminal_requests = env.stats.total.num_requests
    terminal_failures = env.stats.total.num_failures
    assert terminal_requests > 0

    writer.close_files()
    writer_greenlet.kill(block=True)

    with open(prefix + "_stats.csv", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
        agg = [r for r in rows if r["Name"] == "Aggregated"][0]
        assert int(agg["Request Count"]) == terminal_requests
        assert int(agg["Failure Count"]) == terminal_failures

    with open(prefix + "_stats_history.csv", encoding="utf-8") as f:
        hist_rows = list(csv.DictReader(f))
        last_hist = [r for r in hist_rows if r["Name"] == "Aggregated"][-1]
        assert int(last_hist["Total Request Count"]) == terminal_requests
        assert int(last_hist["Total Failure Count"]) == terminal_failures


@pytest.mark.skipif(not HAVE_LOCUST, reason="Locust not installed")
def test_stats_sync_failures_reconciliation(tmp_path):
    """
    Verify failure count occurring during shutdown is properly reconciled.
    """
    prefix = str(tmp_path / "run_fails")
    env = Environment()
    env.stats.log_request("GET", "/err", 100, 0)
    env.stats.log_error("GET", "/err", Exception("Initial Fail"))

    writer = stats.StatsCSVFileWriter(env, stats.PERCENTILES_TO_REPORT, prefix, full_history=True)
    writer.requests_csv_writer.writerow(writer.requests_csv_columns)
    writer._requests_csv_data_start = writer.requests_csv_filehandle.tell()
    writer.stats_history_csv_writer.writerow(writer.stats_history_csv_columns)
    writer.failures_csv_writer.writerow(writer.failures_columns)
    writer.failures_csv_data_start = writer.failures_csv_filehandle.tell()
    writer.exceptions_csv_writer.writerow(writer.exceptions_columns)
    writer.exceptions_csv_data_start = writer.exceptions_csv_filehandle.tell()

    now = time.time()
    writer.requests_csv_filehandle.seek(writer._requests_csv_data_start)
    writer._requests_data_rows(writer.requests_csv_writer)
    writer.requests_csv_filehandle.truncate()
    writer._stats_history_data_rows(writer.stats_history_csv_writer, now)
    writer._last_history_timestamp = int(now)
    writer._last_history_request_count = env.stats.total.num_requests
    writer._last_history_failure_count = env.stats.total.num_failures
    writer.failures_csv_filehandle.seek(writer.failures_csv_data_start)
    writer._failures_data_rows(writer.failures_csv_writer)
    writer.failures_csv_filehandle.truncate()
    writer.requests_flush()
    writer.stats_history_flush()
    writer.failures_flush()

    assert env.stats.total.num_failures == 1

    # In-flight failure during shutdown
    env.stats.log_request("GET", "/err", 150, 0)
    env.stats.log_error("GET", "/err", Exception("Shutdown Fail"))

    assert env.stats.total.num_failures == 2
    writer.close_files()

    with open(prefix + "_stats.csv", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
        agg = [r for r in rows if r["Name"] == "Aggregated"][0]
        assert int(agg["Failure Count"]) == 2

    with open(prefix + "_stats_history.csv", encoding="utf-8") as f:
        hist_rows = list(csv.DictReader(f))
        last_hist = [r for r in hist_rows if r["Name"] == "Aggregated"][-1]
        assert int(last_hist["Total Failure Count"]) == 2


@pytest.mark.skipif(not HAVE_LOCUST, reason="Locust not installed")
def test_eligibility_audit_compatibility(tmp_path):
    """
    Test that files produced by the patched lifecycle pass eligibility_audit reconciliation.
    """
    from dataset_schema_v1.eligibility_audit import _request_and_percentile_evidence

    run_dir = tmp_path / "test_run_dir"
    run_dir.mkdir()
    prefix = str(run_dir / "locust")

    env = Environment()
    for _ in range(10):
        env.stats.log_request("GET", "/", 100, 200)

    writer = stats.StatsCSVFileWriter(env, stats.PERCENTILES_TO_REPORT, prefix, full_history=True)
    writer.requests_csv_writer.writerow(writer.requests_csv_columns)
    writer._requests_csv_data_start = writer.requests_csv_filehandle.tell()
    writer.stats_history_csv_writer.writerow(writer.stats_history_csv_columns)
    writer.failures_csv_writer.writerow(writer.failures_columns)
    writer.failures_csv_data_start = writer.failures_csv_filehandle.tell()
    writer.exceptions_csv_writer.writerow(writer.exceptions_columns)
    writer.exceptions_csv_data_start = writer.exceptions_csv_filehandle.tell()

    # In-flight requests during shutdown
    env.stats.log_request("GET", "/", 100, 200)
    env.stats.log_request("GET", "/", 100, 200)

    stderr_file = run_dir / "locust_stderr.log"
    with open(stderr_file, "w", encoding="utf-8") as f:
        f.write("Type     Name     # reqs      # fails |    Avg     Min     Max    Med |   req/s  failures/s\n")
        f.write("--------|--------|-------|-------------|-------|-------|-------|-------|--------|-----------\n")
        f.write("GET      /            12     0(0.00%) |    100     100     100    100 |    1.00        0.00\n")
        f.write("--------|--------|-------|-------------|-------|-------|-------|-------|--------|-----------\n")
        f.write("         Aggregated   12     0(0.00%) |    100     100     100    100 |    1.00        0.00\n")
        f.write("\n")
        f.write("Response time percentiles (approximated)\n")
        f.write("Type     Name     50%    66%    75%    80%    90%    95%    98%    99%  99.9% 99.99%   100% # reqs\n")
        f.write("--------|--------|------|------|------|------|------|------|------|------|------|------|------|------\n")
        f.write("GET      /        100    100    100    100    100    100    100    100    100    100    100     12\n")
        f.write("--------|--------|------|------|------|------|------|------|------|------|------|------|------|------\n")
        f.write("         Aggregated 100  100    100    100    100    100    100    100    100    100    100     12\n")

    writer.close_files()

    evidence = _request_and_percentile_evidence(run_dir)
    assert evidence["status"] == "matched"
    assert evidence["terminal"]["request_count"] == 12
    assert evidence["csv"]["request_count"] == 12
    assert evidence["final_history"]["request_count"] == 12
