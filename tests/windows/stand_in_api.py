"""A stand-in for Anthropic's API on this computer, so that Claude Code itself can
be watched without a login, a cost or a word leaving the machine. It answers each
request of the main run with the next of `steps`: a tool call ("Bash", {...}) or,
after the last, the text "done". It keeps what every tool answered. Not a test."""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class StandIn:
    def __init__(self, steps, final=None):
        self.steps, self.final = list(steps), final
        self.requests, self.answers = [], {}
        outer = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def do_GET(self):
                self._json({})

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
                if not self.path.split("?")[0].endswith("/messages"):
                    return self._json({"input_tokens": 1})
                outer.requests.append(body)
                self._reply(body, outer.next(body))

            def _json(self, obj):
                data = json.dumps(obj).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def _reply(self, body, block):
                stop = "tool_use" if block["type"] == "tool_use" else "end_turn"
                message = {"id": "msg_1", "type": "message", "role": "assistant",
                           "model": body.get("model"), "stop_reason": None, "stop_sequence": None,
                           "usage": {"input_tokens": 10, "output_tokens": 5}}
                if not body.get("stream"):
                    return self._json(dict(message, content=[block], stop_reason=stop))
                if block["type"] == "tool_use":
                    start = dict(block, input={})
                    delta = {"type": "input_json_delta", "partial_json": json.dumps(block["input"])}
                else:
                    start = {"type": "text", "text": ""}
                    delta = {"type": "text_delta", "text": block["text"]}
                events = [("message_start", {"message": dict(message, content=[])}),
                          ("content_block_start", {"index": 0, "content_block": start}),
                          ("content_block_delta", {"index": 0, "delta": delta}),
                          ("content_block_stop", {"index": 0}),
                          ("message_delta", {"delta": {"stop_reason": stop, "stop_sequence": None},
                                             "usage": {"output_tokens": 5}}),
                          ("message_stop", {})]
                data = "".join(f"event: {name}\ndata: {json.dumps(dict(part, type=name))}\n\n"
                               for name, part in events).encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def next(self, body):
        """What to answer: the step after the last one that has a result."""
        for message in body.get("messages", []):
            for block in message["content"] if isinstance(message["content"], list) else []:
                if isinstance(block, dict) and block.get("type") == "tool_result":
                    self.answers[block["tool_use_id"]] = (bool(block.get("is_error")),
                                                          _text(block.get("content")))
        n = 0
        while f"toolu_{n}" in self.answers:
            n += 1
        names = {tool.get("name") for tool in body.get("tools", [])}
        if not names or n > len(self.steps):
            return {"type": "text", "text": "done"}
        if n == len(self.steps):
            if self.final is not None and "StructuredOutput" in names:
                return {"type": "tool_use", "id": f"toolu_{n}", "name": "StructuredOutput",
                        "input": self.final}
            return {"type": "text", "text": "done"}
        name, given = self.steps[n]
        return {"type": "tool_use", "id": f"toolu_{n}", "name": name, "input": given}

    def results(self) -> list:
        return [self.answers.get(f"toolu_{n}") for n in range(len(self.steps))]

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


def _text(content) -> str:
    if isinstance(content, list):
        return "\n".join(str(b.get("text", b.get("type"))) for b in content if isinstance(b, dict))
    return str(content)
