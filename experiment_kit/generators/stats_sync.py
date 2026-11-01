"""
Stats CSV synchronization for Locust shutdown parity in K8sight.

Ensures that aggregate CSV statistics (locust_stats.csv) and full history
(locust_stats_history.csv) capture all requests and failures completed during
virtual user shutdown, maintaining exact parity with Locust's terminal summary.
"""

from __future__ import annotations

import logging
import time

logger = logging.getLogger(__name__)

_PATCHED = False


def apply_stats_sync_patch() -> bool:
    """
    Apply shutdown flush patch to Locust StatsCSVFileWriter if Locust is available.
    Returns True if patch was applied or already applied, False if Locust is not available.
    """
    global _PATCHED
    if _PATCHED:
        return True

    try:
        import gevent
        import locust.stats as stats
    except ImportError:
        return False

    if getattr(stats.StatsCSVFileWriter, "_k8sight_sync_patched", False):
        _PATCHED = True
        return True

    orig_close_files = stats.StatsCSVFileWriter.close_files

    def patched_stats_writer(self):
        self.requests_csv_writer.writerow(self.requests_csv_columns)
        self._requests_csv_data_start = self.requests_csv_filehandle.tell()
        self.stats_history_csv_writer.writerow(self.stats_history_csv_columns)
        self.failures_csv_writer.writerow(self.failures_columns)
        self.failures_csv_data_start = self.failures_csv_filehandle.tell()
        self.exceptions_csv_writer.writerow(self.exceptions_columns)
        self.exceptions_csv_data_start = self.exceptions_csv_filehandle.tell()

        last_flush_time = 0.0
        try:
            while not self.requests_csv_filehandle.closed:
                now = time.time()
                self.requests_csv_filehandle.seek(self._requests_csv_data_start)
                self._requests_data_rows(self.requests_csv_writer)
                self.requests_csv_filehandle.truncate()

                self._stats_history_data_rows(self.stats_history_csv_writer, now)
                self._last_history_timestamp = int(now)
                self._last_history_request_count = self.environment.stats.total.num_requests
                self._last_history_failure_count = self.environment.stats.total.num_failures

                self.failures_csv_filehandle.seek(self.failures_csv_data_start)
                self._failures_data_rows(self.failures_csv_writer)
                self.failures_csv_filehandle.truncate()
                self.exceptions_csv_filehandle.seek(self.exceptions_csv_data_start)
                self._exceptions_data_rows(self.exceptions_csv_writer)
                self.exceptions_csv_filehandle.truncate()

                if now - last_flush_time > stats.CSV_STATS_FLUSH_INTERVAL_SEC:
                    self.requests_flush()
                    self.stats_history_flush()
                    self.failures_flush()
                    self.exceptions_flush()
                    last_flush_time = now

                gevent.sleep(stats.CSV_STATS_INTERVAL_SEC)
        except (KeyboardInterrupt, ValueError, OSError):
            pass

    def patched_close_files(self):
        now = time.time()
        try:
            # 1. Requests CSV rewrite
            req_start = getattr(self, "_requests_csv_data_start", getattr(self, "requests_csv_data_start", None))
            if req_start is not None and not self.requests_csv_filehandle.closed:
                try:
                    self.requests_csv_filehandle.seek(req_start)
                    self._requests_data_rows(self.requests_csv_writer)
                    self.requests_csv_filehandle.truncate()
                    self.requests_flush()
                except Exception as exc:
                    logger.error("Error flushing requests CSV on shutdown: %s", exc, exc_info=True)

            # 2. Stats History CSV append (only if counts changed or no prior write)
            if not self.stats_history_csv_filehandle.closed:
                try:
                    total = self.environment.stats.total
                    curr_req = total.num_requests
                    curr_fail = total.num_failures
                    last_req = getattr(self, "_last_history_request_count", None)
                    last_fail = getattr(self, "_last_history_failure_count", None)
                    last_ts = getattr(self, "_last_history_timestamp", None)

                    if curr_req != last_req or curr_fail != last_fail or last_ts is None:
                        ts = int(now)
                        if last_ts is not None and ts <= last_ts:
                            ts = last_ts + 1
                        self._stats_history_data_rows(self.stats_history_csv_writer, ts)
                        self._last_history_timestamp = ts
                        self._last_history_request_count = curr_req
                        self._last_history_failure_count = curr_fail
                        self.stats_history_flush()
                except Exception as exc:
                    logger.error("Error flushing history CSV on shutdown: %s", exc, exc_info=True)

            # 3. Failures CSV rewrite
            fail_start = getattr(self, "failures_csv_data_start", None)
            if fail_start is not None and not self.failures_csv_filehandle.closed:
                try:
                    self.failures_csv_filehandle.seek(fail_start)
                    self._failures_data_rows(self.failures_csv_writer)
                    self.failures_csv_filehandle.truncate()
                    self.failures_flush()
                except Exception as exc:
                    logger.error("Error flushing failures CSV on shutdown: %s", exc, exc_info=True)

            # 4. Exceptions CSV rewrite
            exc_start = getattr(self, "exceptions_csv_data_start", None)
            if exc_start is not None and not self.exceptions_csv_filehandle.closed:
                try:
                    self.exceptions_csv_filehandle.seek(exc_start)
                    self._exceptions_data_rows(self.exceptions_csv_writer)
                    self.exceptions_csv_filehandle.truncate()
                    self.exceptions_flush()
                except Exception as exc:
                    logger.error("Error flushing exceptions CSV on shutdown: %s", exc, exc_info=True)
        finally:
            orig_close_files(self)

    stats.StatsCSVFileWriter.stats_writer = patched_stats_writer
    stats.StatsCSVFileWriter.close_files = patched_close_files
    stats.StatsCSVFileWriter._k8sight_sync_patched = True
    _PATCHED = True
    return True
