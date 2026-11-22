"""Generate bounded, repeatable order traffic and expose client-side metrics."""
import json
import os
import time
import urllib.error
import urllib.request
from uuid import uuid4

from prometheus_client import start_http_server

from telemetry import LATENCY, REQUESTS, SERVICE, log


def main():
    start_http_server(8080)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    products = ("keyboard", "mouse", "monitor")
    interval = float(os.environ.get("REQUEST_INTERVAL_SECONDS", "1"))
    if interval < .1:
        raise SystemExit("REQUEST_INTERVAL_SECONDS must be at least 0.1")
    number = 0
    while True:
        request_id, started = str(uuid4()), time.monotonic()
        request = urllib.request.Request(os.environ.get("ORDERS_URL", "http://orders:8080") + "/orders",
            data=json.dumps({"sku": products[number % len(products)], "quantity": 1}).encode(),
            headers={"Content-Type": "application/json", "X-Request-ID": request_id})
        status = "transport_error"
        try:
            with opener.open(request, timeout=10) as response:
                response.read(4096)
                status = str(response.status)
        except urllib.error.HTTPError as error:
            status = str(error.code)
            error.close()
        except (urllib.error.URLError, TimeoutError, OSError):
            pass
        elapsed = time.monotonic() - started
        REQUESTS.labels(SERVICE, "POST", "/orders", status).inc()
        LATENCY.labels(SERVICE, "POST", "/orders").observe(elapsed)
        log("Order attempt completed", request_id=request_id, dependency="orders", status=status,
            duration_seconds=round(elapsed, 4))
        number += 1
        time.sleep(max(0, interval - elapsed))


if __name__ == "__main__":
    main()
