"""Integration checks against disposable Orders, Inventory, and PostgreSQL containers."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
import time
import unittest
import urllib.error
import urllib.request
from uuid import uuid4

import psycopg


ORDERS = os.environ.get("TEST_ORDERS_URL", "http://orders:8080")
INVENTORY = os.environ.get("TEST_INVENTORY_URL", "http://inventory:8080")


def post(url, data, request_id="integration-test"):
    body = data if isinstance(data, bytes) else json.dumps(data).encode()
    request = urllib.request.Request(url, data=body,
        headers={"Content-Type": "application/json", "X-Request-ID": request_id})
    try:
        response = urllib.request.urlopen(request, timeout=12)
    except urllib.error.HTTPError as error:
        response = error
    with response:
        return response.status, json.load(response), response.headers


class ApplicationTests(unittest.TestCase):
    def connect(self):
        return psycopg.connect(host="postgres", dbname="inventory", user="postgres",
                               password=os.environ["TEST_DB_PASSWORD"], autocommit=True)

    def stock(self, sku):
        with self.connect() as connection:
            return connection.execute("SELECT stock FROM products WHERE sku = %s", (sku,)).fetchone()[0]

    def test_order_flows_through_both_services(self):
        before = self.stock("keyboard")
        status, result, headers = post(ORDERS + "/orders", {"sku": "keyboard", "quantity": 1})
        self.assertEqual(status, 201)
        self.assertEqual(result["status"], "confirmed")
        self.assertEqual(headers["X-Request-ID"], "integration-test")
        self.assertEqual(self.stock("keyboard"), before - 1)

    def test_concurrent_duplicate_reservations_only_reduce_stock_once(self):
        before = self.stock("mouse")
        item = {"sku": "mouse", "quantity": 2, "order_id": str(uuid4())}
        with ThreadPoolExecutor(max_workers=4) as executor:
            results = list(executor.map(lambda _: post(INVENTORY + "/reservations", item), range(4)))
        self.assertTrue(all(result[0] == 201 for result in results))
        self.assertEqual(self.stock("mouse"), before - 2)
        item["quantity"] = 3
        self.assertEqual(post(INVENTORY + "/reservations", item)[0], 409)
        self.assertEqual(self.stock("mouse"), before - 2)

    def test_invalid_requests_and_missing_products(self):
        for quantity in (True, 0, 11, "1"):
            with self.subTest(quantity=quantity):
                self.assertEqual(post(ORDERS + "/orders", {"sku": "keyboard", "quantity": quantity})[0], 400)
        self.assertEqual(post(ORDERS + "/orders", b'{invalid')[0], 400)
        self.assertEqual(post(ORDERS + "/orders", {"sku": "unknown", "quantity": 1})[0], 409)

    def test_database_lock_times_out_and_recovers_without_stock_loss(self):
        before = self.stock("monitor")
        connection = self.connect()
        connection.autocommit = False
        try:
            connection.execute("UPDATE products SET stock = stock WHERE sku = 'monitor'")
            started = time.monotonic()
            status, result, _ = post(INVENTORY + "/reservations",
                {"sku": "monitor", "quantity": 1, "order_id": str(uuid4())})
            self.assertEqual(status, 503)
            self.assertEqual(result["error"], "database_timeout")
            self.assertGreater(time.monotonic() - started, 2)
        finally:
            connection.rollback()
            connection.close()
        self.assertEqual(self.stock("monitor"), before)
        self.assertEqual(post(ORDERS + "/orders", {"sku": "monitor", "quantity": 1})[0], 201)

    def test_metrics_include_service_and_dependency_evidence(self):
        post(ORDERS + "/orders", {"sku": "keyboard", "quantity": 1})
        for url in (ORDERS, INVENTORY):
            with urllib.request.urlopen(url + "/metrics", timeout=5) as response:
                metrics = response.read().decode()
            self.assertIn('application_http_requests_total{', metrics)
            self.assertIn('application_dependency_duration_seconds_bucket{', metrics)


if __name__ == "__main__":
    unittest.main()
