import json
import ssl
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit


class Provider(BaseHTTPRequestHandler):
    model_requests = 0

    def log_message(self, format, *args):
        pass

    def respond_json(self, payload):
        body = json.dumps(payload).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path.startswith("/kubernetes"):
            self.respond_kubernetes()
        elif self.path == "/model-requests":
            self.respond_json({"count": type(self).model_requests})
        elif self.path == "/catalog.json":
            self.respond_json({"services": []})
        elif self.path.startswith("/api/v1/query?"):
            self.respond_json({"status": "success", "data": {"resultType": "vector", "result": [
                {"metric": {"__name__": "up"}, "value": [1, "1"]},
            ]}})
        elif self.path == "/":
            self.respond_json({"version": {"number": "3.9.0", "distribution": "opensearch"}, "tagline": "The OpenSearch Project: https://opensearch.org/"})
        elif self.path.split("?")[0].endswith("/_search"):
            self.respond_search()
        else:
            self.send_error(404)

    def respond_kubernetes(self):
        if self.headers.get("Authorization") != "Bearer smoke-kube-canary":
            self.send_error(403)
            return
        path = urlsplit(self.path).path.removeprefix("/kubernetes")
        if path == "/version":
            self.respond_json({"major": "1", "minor": "35", "gitVersion": "v1.35.8"})
        elif path == "/api":
            self.respond_json({"kind": "APIVersions", "apiVersion": "v1", "versions": ["v1"], "serverAddressByClientCIDRs": []})
        elif path == "/apis":
            self.respond_json({"kind": "APIGroupList", "apiVersion": "v1", "groups": []})
        elif path == "/api/v1":
            self.respond_json({"kind": "APIResourceList", "apiVersion": "v1", "groupVersion": "v1", "resources": [
                {"name": name, "singularName": "", "namespaced": namespaced, "kind": kind, "verbs": ["get", "list", "watch"]}
                for name, kind, namespaced in [("pods", "Pod", True), ("events", "Event", True), ("services", "Service", True),
                                               ("namespaces", "Namespace", False), ("nodes", "Node", False)]
            ]})
        elif path.endswith("/pods"):
            self.respond_json({"kind": "PodList", "apiVersion": "v1", "metadata": {"resourceVersion": "1"}, "items": [
                {"apiVersion": "v1", "kind": "Pod", "metadata": {"name": "smoke-app", "namespace": "application"},
                 "spec": {"containers": [{"name": "app", "image": "busybox:1.37.0"}]}, "status": {"phase": "Running"}},
            ]})
        elif path.endswith("/namespaces"):
            self.respond_json({"kind": "NamespaceList", "apiVersion": "v1", "items": [
                {"apiVersion": "v1", "kind": "Namespace", "metadata": {"name": "application"}},
            ]})
        elif path.endswith("/events"):
            self.respond_json({"kind": "EventList", "apiVersion": "v1", "items": []})
        else:
            self.send_error(403)

    def respond_search(self):
        import base64
        expected = "Basic " + base64.b64encode(b"lab_log_reader:smoke-log-canary").decode()
        if self.headers.get("Authorization") != expected:
            self.send_error(401)
            return
        self.respond_json({"took": 1, "timed_out": False, "_shards": {"total": 1, "successful": 1, "failed": 0},
                           "hits": {"total": {"value": 1, "relation": "eq"}, "hits": [
                               {"_index": "lab-logs-smoke", "_source": {"event": {"message": "smoke evidence"}}},
                           ]}})

    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        if self.path.split("?")[0] == "/api/v1/query":
            self.respond_json({"status": "success", "data": {"resultType": "vector", "result": [
                {"metric": {"__name__": "up"}, "value": [1, "1"]},
            ]}})
            return
        request = json.loads(body)
        if self.path.split("?")[0].endswith("/_search"):
            if request.get("size", 0) > 50:
                self.send_error(400)
                return
            self.respond_search()
            return
        if any(secret in json.dumps(request) for secret in ("smoke-model-canary", "smoke-password-canary", "smoke-log-canary", "smoke-kube-canary")):
            self.send_error(400)
            return
        type(self).model_requests += 1
        if self.path == "/v1/responses":
            self.respond_openai(request)
            return
        message = {
            "id": "msg_smoke", "type": "message", "role": "assistant",
            "model": request["model"], "content": [], "stop_reason": None,
            "stop_sequence": None, "usage": {"input_tokens": 1, "output_tokens": 1},
        }
        events = [
            ("message_start", {"message": message}),
            ("content_block_start", {"index": 0, "content_block": {"type": "text", "text": ""}}),
            ("content_block_delta", {"index": 0, "delta": {"type": "text_delta", "text": "READY"}}),
            ("content_block_stop", {"index": 0}),
            ("message_delta", {"delta": {"stop_reason": "end_turn", "stop_sequence": None}, "usage": {"output_tokens": 1}}),
            ("message_stop", {}),
        ]
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        for kind, fields in events:
            payload = json.dumps({"type": kind, **fields})
            self.wfile.write(f"event: {kind}\ndata: {payload}\n\n".encode())
        self.wfile.flush()

    def respond_openai(self, request):
        content = {"type": "output_text", "text": "READY", "annotations": []}
        item = {"id": "msg_smoke", "type": "message", "role": "assistant", "status": "completed", "content": [content]}
        response = {
            "id": "resp_smoke", "object": "response", "created_at": 1,
            "model": request["model"], "status": "completed", "output": [item],
            "usage": {"input_tokens": 1, "output_tokens": 1, "total_tokens": 2},
            "error": None, "incomplete_details": None,
        }
        events = [
            ("response.created", {"response": {**response, "status": "in_progress", "output": []}}),
            ("response.output_item.added", {"output_index": 0, "item": {**item, "status": "in_progress", "content": []}}),
            ("response.content_part.added", {"item_id": item["id"], "output_index": 0, "content_index": 0, "part": {**content, "text": ""}}),
            ("response.output_text.delta", {"item_id": item["id"], "output_index": 0, "content_index": 0, "delta": "READY", "logprobs": []}),
            ("response.output_text.done", {"item_id": item["id"], "output_index": 0, "content_index": 0, "text": "READY", "logprobs": []}),
            ("response.content_part.done", {"item_id": item["id"], "output_index": 0, "content_index": 0, "part": content}),
            ("response.output_item.done", {"output_index": 0, "item": item}),
            ("response.completed", {"response": response}),
        ]
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        for sequence, (kind, fields) in enumerate(events):
            payload = json.dumps({"type": kind, "sequence_number": sequence, **fields})
            self.wfile.write(f"event: {kind}\ndata: {payload}\n\n".encode())
        self.wfile.flush()


secure_server = ThreadingHTTPServer(("0.0.0.0", 8443), Provider)
tls_context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
tls_context.load_cert_chain("/opt/smoke/provider.crt", "/opt/smoke/provider.key")
secure_server.socket = tls_context.wrap_socket(secure_server.socket, server_side=True)
threading.Thread(target=secure_server.serve_forever, daemon=True).start()
ThreadingHTTPServer(("0.0.0.0", 8080), Provider).serve_forever()
