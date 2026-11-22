"""Bounded metric labels and structured logs shared by the application processes."""
from datetime import datetime, timezone
import json
import os

from prometheus_client import Counter, Histogram

SERVICE = os.environ.get("SERVICE_NAME", "orders")
BUCKETS = (.005, .01, .025, .05, .1, .25, .5, 1, 2, 5, 10)
REQUESTS = Counter("application_http_requests_total", "Completed HTTP requests",
                   ["service", "method", "route", "status"])
LATENCY = Histogram("application_http_request_duration_seconds", "HTTP handling duration",
                    ["service", "method", "route"], buckets=BUCKETS)
DEPENDENCIES = Counter("application_dependency_requests_total", "Dependency operations",
                       ["service", "dependency", "operation", "outcome"])
DEPENDENCY_LATENCY = Histogram("application_dependency_duration_seconds", "Dependency duration",
                               ["service", "dependency", "operation"], buckets=BUCKETS)


def log(message, **fields):
    # Callers pass only explicit safe fields, never exception text, URLs, or payloads.
    print(json.dumps({"timestamp": datetime.now(timezone.utc).isoformat(),
                      "service": SERVICE, "message": message, **fields}), flush=True)
