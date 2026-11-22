"""Orders and Inventory HTTP services for the incident investigation lab."""
import json
import os
import re
import socket
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from uuid import uuid4

import psycopg
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from telemetry import DEPENDENCIES, DEPENDENCY_LATENCY, LATENCY, REQUESTS, SERVICE, log


class Failure(Exception):
    def __init__(self, status, category):
        self.status, self.category = status, category


def validate_item(data):
    if not isinstance(data, dict):
        raise Failure(400, "invalid_order")
    sku, quantity = data.get("sku"), data.get("quantity")
    if (not isinstance(sku, str) or not re.fullmatch(r"[a-z0-9-]{1,40}", sku)
            or type(quantity) is not int or not 1 <= quantity <= 10):
        raise Failure(400, "invalid_order")
    return sku, quantity


def database(operation, request_id, callback):
    started, outcome = time.monotonic(), "success"
    try:
        # A connection per operation keeps connection failures visible under steady traffic.
        with psycopg.connect(host=os.environ.get("DB_HOST", "postgres"),
                             port=int(os.environ.get("DB_PORT", "5432")),
                             dbname=os.environ.get("DB_NAME", "inventory"),
                             user=os.environ["DB_USER"], password=os.environ["DB_PASSWORD"],
                             connect_timeout=2, application_name="inventory-api",
                             options="-c statement_timeout=5000 -c lock_timeout=3000") as connection:
            return callback(connection)
    except psycopg.Error as error:
        outcome = "error"
        if isinstance(error, (psycopg.errors.LockNotAvailable, psycopg.errors.QueryCanceled)):
            category = "database_timeout"
        elif isinstance(error, psycopg.errors.TooManyConnections):
            category = "database_connections_exhausted"
        else:
            category = "database_unavailable"
        log("Database operation failed", request_id=request_id, dependency="postgres",
            operation=operation, error_category=category, sqlstate=error.sqlstate)
        raise Failure(503, category) from None
    finally:
        DEPENDENCIES.labels(SERVICE, "postgres", operation, outcome).inc()
        DEPENDENCY_LATENCY.labels(SERVICE, "postgres", operation).observe(time.monotonic() - started)


def reserve(data, request_id):
    sku, quantity = validate_item(data)
    order_id = data.get("order_id")
    if not isinstance(order_id, str) or not re.fullmatch(r"[a-f0-9-]{36}", order_id):
        raise Failure(400, "invalid_order_id")

    def transaction(connection):
        # Transaction-scoped lock serializes repeated requests for the same order ID.
        connection.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (order_id,))
        previous = connection.execute(
            "SELECT sku, quantity FROM reservations WHERE order_id = %s", (order_id,)).fetchone()
        if previous:
            if previous != (sku, quantity):
                raise Failure(409, "order_id_conflict")
            return {"order_id": order_id, "status": "reserved"}
        updated = connection.execute(
            "UPDATE products SET stock = stock - %s WHERE sku = %s AND stock >= %s RETURNING sku",
            (quantity, sku, quantity)).fetchone()
        if not updated:
            raise Failure(409, "product_unavailable")
        connection.execute("INSERT INTO reservations (order_id, sku, quantity) VALUES (%s, %s, %s)",
                           (order_id, sku, quantity))
        return {"order_id": order_id, "status": "reserved"}

    return database("reserve", request_id, transaction)


def place_order(data, request_id):
    sku, quantity = validate_item(data)
    order_id = str(uuid4())
    request = urllib.request.Request(os.environ.get("INVENTORY_URL", "http://inventory:8080") + "/reservations",
        data=json.dumps({"sku": sku, "quantity": quantity, "order_id": order_id}).encode(),
        headers={"Content-Type": "application/json", "X-Request-ID": request_id})
    started, outcome = time.monotonic(), "success"
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(request, timeout=8) as response:
            result = json.loads(response.read(4096))
        return {"order_id": result["order_id"], "status": "confirmed"}
    except urllib.error.HTTPError as error:
        outcome = "error"
        if error.code == 409:
            raise Failure(409, "product_unavailable") from None
        log("Inventory returned an error", request_id=request_id, dependency="inventory", status=error.code,
            error_category="dependency_http_error")
        raise Failure(502, "dependency_http_error") from None
    except (urllib.error.URLError, TimeoutError, OSError, ValueError, KeyError) as error:
        outcome = "error"
        reason = getattr(error, "reason", error)
        category = ("dependency_dns_error" if isinstance(reason, socket.gaierror) else
                    "dependency_timeout" if isinstance(reason, TimeoutError) else "dependency_unavailable")
        log("Inventory request failed", request_id=request_id, dependency="inventory", error_category=category)
        raise Failure(504 if category == "dependency_timeout" else 502, category) from None
    finally:
        DEPENDENCIES.labels(SERVICE, "inventory", "reserve", outcome).inc()
        DEPENDENCY_LATENCY.labels(SERVICE, "inventory", "reserve").observe(time.monotonic() - started)


class Handler(BaseHTTPRequestHandler):
    # Do not use the default access log: it includes unsanitized request paths.
    def log_message(self, *_):
        pass

    def setup(self):
        super().setup()
        self.connection.settimeout(10)

    def handle_request(self):
        started = time.monotonic()
        supplied_id = self.headers.get("X-Request-ID", "")
        request_id = supplied_id if re.fullmatch(r"[A-Za-z0-9-]{1,64}", supplied_id) else str(uuid4())
        route = self.path if self.path in {"/orders", "/reservations", "/healthz", "/readyz", "/metrics"} else "other"
        status, category = 200, None
        content_type = "application/json"
        try:
            if self.command == "GET" and route == "/metrics":
                body, content_type = generate_latest(), CONTENT_TYPE_LATEST
            elif self.command == "GET" and route in {"/healthz", "/readyz"}:
                # Readiness tests the process only; dependency failures remain observable as request failures.
                body = {"status": "ok", "service": SERVICE}
            elif self.command == "POST" and ((SERVICE == "orders" and route == "/orders") or
                                              (SERVICE == "inventory" and route == "/reservations")):
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    if not 0 < length <= 4096:
                        raise ValueError()
                    data = json.loads(self.rfile.read(length))
                except (ValueError, UnicodeError):
                    raise Failure(400, "invalid_json") from None
                body = place_order(data, request_id) if SERVICE == "orders" else reserve(data, request_id)
                status = 201
            else:
                raise Failure(404, "not_found")
        except Failure as error:
            status, category = error.status, error.category
            body = {"error": category, "request_id": request_id}
        except Exception:
            status, category = 500, "internal_error"
            body = {"error": category, "request_id": request_id}
        payload = body if isinstance(body, bytes) else json.dumps(body).encode()
        try:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("X-Request-ID", request_id)
            self.end_headers()
            self.wfile.write(payload)
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            pass
        if route not in {"/healthz", "/readyz", "/metrics"}:
            elapsed = time.monotonic() - started
            REQUESTS.labels(SERVICE, self.command, route, str(status)).inc()
            LATENCY.labels(SERVICE, self.command, route).observe(elapsed)
            log("HTTP request completed", request_id=request_id, method=self.command, route=route,
                status=status, duration_seconds=round(elapsed, 4), error_category=category)

    do_GET = handle_request
    do_POST = handle_request


if __name__ == "__main__":
    if SERVICE not in {"orders", "inventory"}:
        raise SystemExit("SERVICE_NAME must be orders or inventory")
    log("Service starting")
    ThreadingHTTPServer(("0.0.0.0", 8080), Handler).serve_forever()
