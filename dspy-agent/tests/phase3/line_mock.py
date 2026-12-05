"""Local stand-in for the LINE Messaging API, used only by the Phase 3 run.
Records every reply/push; a reply with token 'expired' gets 400 like LINE does."""
import json
from http.server import BaseHTTPRequestHandler, HTTPServer

received = []


class Handler(BaseHTTPRequestHandler):
    def _send(self, code, body):
        data = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self._send(200, received if self.path == "/_received" else {})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        kind = self.path.rsplit("/", 1)[-1]
        if kind == "reply" and body.get("replyToken") == "expired":
            return self._send(400, {"message": "Invalid reply token"})
        received.append({"kind": kind, "body": body, "auth": self.headers.get("Authorization", "").startswith("Bearer ")})
        self._send(200, {})

    def log_message(self, *args):
        pass


HTTPServer(("0.0.0.0", 8080), Handler).serve_forever()
