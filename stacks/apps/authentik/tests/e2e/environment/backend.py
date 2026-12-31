from http.server import BaseHTTPRequestHandler, HTTPServer


class Backend(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header(
            "X-Test-Authorization",
            "present" if "Authorization" in self.headers else "absent",
        )
        self.send_header("X-Test-Authorization-Value", self.headers.get("Authorization", "absent"))
        self.end_headers()
        self.wfile.write(b"authenticated-test-backend")


HTTPServer(("0.0.0.0", 8080), Backend).serve_forever()
