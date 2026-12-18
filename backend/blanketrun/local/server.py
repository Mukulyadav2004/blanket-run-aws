"""HTTP server for local mode. Start it with `make local`."""

import logging
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from blanketrun.local.app import LocalApp


class LocalServer(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 128

    def __init__(self, port: int, app: LocalApp):
        super().__init__(("127.0.0.1", port), _RequestHandler)
        self.app = app


class _RequestHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server: LocalServer

    def _serve(self) -> None:
        length = int(self.headers.get("content-length") or 0)
        body = self.rfile.read(length).decode() if length else None
        response = self.server.app.request(self.command, self.path, dict(self.headers.items()), body)
        self.send_response(response.status)
        for name, value in response.headers.items():
            self.send_header(name, value)
        if response.status != 204:
            self.send_header("content-length", str(len(response.body)))
        self.end_headers()
        self.wfile.write(response.body)

    do_GET = do_POST = do_PUT = do_OPTIONS = _serve


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    app = LocalApp(weather=True)
    server = LocalServer(int(os.environ.get("PORT", "8787")), app)  # bind first: fail fast if the port is taken
    app.start()
    try:
        sid = app.seed()
        print(f"Blanket Run (local) on http://localhost:{server.server_port}", flush=True)
        print(f"Seeded session: http://localhost:{server.server_port}/sessions/{sid}/board", flush=True)
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        app.stop()


if __name__ == "__main__":
    main()
