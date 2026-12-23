"""Stand-in for the cluster's TLS front (an ingress or an OpenShift edge route): HTTPS in, HTTP to LB_UPSTREAM."""
import http.client
import os
import urllib.parse


class LoadBalancer:
    def get_lb(self):
        self.proxy()

    def post_lb(self):
        self.proxy()

    def proxy(self):
        up = urllib.parse.urlparse(os.environ["LB_UPSTREAM"])
        conn = http.client.HTTPConnection(up.hostname, up.port or 80, timeout=300)
        headers = {k: v for k, v in self.headers.items() if k.lower() not in ("connection", "keep-alive")}
        headers["X-Forwarded-Proto"] = "https"
        headers["X-Forwarded-Host"] = self.headers.get("Host", "")
        headers["X-Forwarded-For"] = self.client_address[0]
        conn.request(self.command, self.path, body=self.body() or None, headers=headers)
        r = conn.getresponse()
        self.send_response(r.status)
        chunked = r.getheader("Transfer-Encoding", "").lower() == "chunked"
        for k, v in r.getheaders():
            if k.lower() not in ("transfer-encoding", "connection", "keep-alive"):
                # a folded upstream header must not become a second header line downstream
                self.send_header(k.replace("\r", "").replace("\n", ""), v.replace("\r", "").replace("\n", ""))
        if chunked or r.getheader("Content-Length") is None:
            self.send_header("Connection", "close")
            self.close_connection = True
        self.end_headers()
        while True:
            chunk = r.read1(65536) if hasattr(r, "read1") else r.read(65536)
            if not chunk:
                break
            self.wfile.write(chunk)
            self.wfile.flush()
        conn.close()
