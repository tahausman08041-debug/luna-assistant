from http.server import BaseHTTPRequestHandler, HTTPServer

class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header('Content-type', 'text/plain')
        self.end_headers()
        self.wfile.write(b'Hello from Orange Pi!')

server = HTTPServer(('0.0.0.0', 5005), Handler)
print("Serving on port 5005...")
server.serve_forever()
