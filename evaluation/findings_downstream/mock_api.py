"""A scripted stand-in for the model API on 127.0.0.1, to run the real CLI and the real sandbox without an account.

It answers each request with the next scripted step and keeps the requests, so tests can check exactly which tools and
which text a session would send. It is never reachable in a live stage: runner.session_env passes no base URL.
"""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def sse(events):
    return "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events).encode()


def reply(number, model, step):
    """One assistant message: `step` is final text, or (tool name, arguments)."""
    usage = {"input_tokens": 100, "output_tokens": 1, "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0}
    message = {"id": f"msg_{number}", "type": "message", "role": "assistant", "model": model, "content": []}
    if isinstance(step, str):
        block, delta = {"type": "text", "text": ""}, {"type": "text_delta", "text": step}
    else:
        block = {"type": "tool_use", "id": f"toolu_{number}", "name": step[0], "input": {}}
        delta = {"type": "input_json_delta", "partial_json": json.dumps(step[1])}
    reason = "end_turn" if isinstance(step, str) else "tool_use"
    return sse(
        [
            {
                "type": "message_start",
                "message": {**message, "stop_reason": None, "stop_sequence": None, "usage": usage},
            },
            {"type": "content_block_start", "index": 0, "content_block": block},
            {"type": "content_block_delta", "index": 0, "delta": delta},
            {"type": "content_block_stop", "index": 0},
            {
                "type": "message_delta",
                "delta": {"stop_reason": reason, "stop_sequence": None},
                "usage": {"output_tokens": 20},
            },
            {"type": "message_stop"},
        ]
    )


class MockApi:
    """`with MockApi(steps) as api:` serves api.url; api.requests holds the message requests received."""

    def __init__(self, steps):
        self.steps, self.requests = list(steps), []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers.get("content-length") or 0)) or b"{}")
                if not self.path.split("?")[0].endswith("/v1/messages"):
                    return self.send(404, b"{}", "application/json")
                outer.requests.append(body)
                step = outer.steps[min(len(outer.requests), len(outer.steps)) - 1]
                self.send(200, reply(len(outer.requests), body.get("model"), step), "text/event-stream")

            def do_GET(self):
                self.send(404, b"{}", "application/json")

            do_HEAD = do_GET

            def send(self, code, data, kind):
                self.send_response(code)
                self.send_header("content-type", kind)
                self.send_header("content-length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"

    def __enter__(self):
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *exc):
        self.server.shutdown()
        self.server.server_close()
