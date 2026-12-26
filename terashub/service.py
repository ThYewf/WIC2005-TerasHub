"""Disposable dual-stack tenant identity services used by acceptance experiments."""
import http.server
import socket
import sys
import threading

class Server(http.server.ThreadingHTTPServer):address_family=socket.AF_INET6
class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body=(sys.argv[1]+'\n').encode()
        self.send_response(200);self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)
    def log_message(self,*args):pass

if __name__=='__main__':
    servers=[Server(('::',p),Handler) for p in (80,8080,9090)]
    for s in servers:threading.Thread(target=s.serve_forever,daemon=True).start()
    threading.Event().wait()
