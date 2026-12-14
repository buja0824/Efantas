"""Test-only TCP forwarder emulating OpenSSH's argv/readiness, not an SSH server."""
import select
import socket
import socketserver
import sys

forward = sys.argv[sys.argv.index('-L') + 1].split(':')
listen_port, remote_port = int(forward[1]), int(forward[3])


class Forward(socketserver.BaseRequestHandler):
    def handle(self):
        try:
            with socket.create_connection(('127.0.0.1', remote_port), timeout=3) as remote:
                remote.settimeout(None)
                peers = [self.request, remote]
                while True:
                    ready, _, _ = select.select(peers, [], [], 1)
                    for current in ready:
                        data = current.recv(65536)
                        if not data:
                            return
                        (remote if current is self.request else self.request).sendall(data)
        except OSError:
            return


server = socketserver.ThreadingTCPServer(('127.0.0.1', listen_port), Forward)
server.daemon_threads = True
print(f'debug1: Local forwarding listening on 127.0.0.1 port {listen_port}.', file=sys.stderr, flush=True)
server.serve_forever()
