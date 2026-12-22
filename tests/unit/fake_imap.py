"""A tiny read-only mail server on this computer, for tests. It knows one mailbox, records every command, and holds made-up mail."""
import socketserver
import threading
from email.message import EmailMessage
from email.utils import format_datetime


def mail(sender, subject, body, when, mid, bulk=False, auth=""):
    m = EmailMessage()
    m["From"], m["To"], m["Subject"], m["Date"], m["Message-ID"] = sender, "dana.example@example.com", subject, format_datetime(when), f"<{mid}@example.com>"
    if bulk:
        m["List-Unsubscribe"] = "<https://example.com/u>"
    if auth:
        m["Authentication-Results"] = auth
    m.set_content(body)
    return m.as_bytes()


class FakeImap(socketserver.ThreadingTCPServer):
    allow_reuse_address = daemon_threads = True

    def __init__(self, messages, user="dana.example@example.com", password="abcdefghijklmnop"):
        super().__init__(("127.0.0.1", 0), Handler)
        self.messages, self.user, self.password, self.log = messages, user, password, []
        self.port = self.server_address[1]
        threading.Thread(target=self.serve_forever, daemon=True).start()


class Handler(socketserver.StreamRequestHandler):
    def say(self, b):
        self.wfile.write(b + b"\r\n")

    def handle(self):
        self.say(b"* OK [CAPABILITY IMAP4rev1] ready")
        while True:
            line = self.rfile.readline()
            if not line:
                return
            tag, _, rest = line.strip().partition(b" ")
            cmd = rest.split(b" ")[0].upper()
            self.server.log.append(b"LOGIN" if cmd == b"LOGIN" else rest)
            if cmd == b"LOGIN":
                got = rest.decode().split(" ", 2)
                if [x.strip('"') for x in got[1:]] != [self.server.user, self.server.password]:
                    self.say(tag + b" NO [AUTHENTICATIONFAILED] Invalid credentials")
                    continue
                self.say(tag + b" OK signed in")
            elif cmd == b"CAPABILITY":
                self.say(b"* CAPABILITY IMAP4rev1")
                self.say(tag + b" OK done")
            elif cmd in (b"EXAMINE", b"SELECT"):
                self.say(b"* %d EXISTS" % len(self.server.messages))
                self.say(tag + b" OK [READ-ONLY] opened")
            elif cmd in (b"SEARCH", b"UID"):
                self.say(b"* SEARCH " + b" ".join(str(i + 1).encode() for i in range(len(self.server.messages))))
                self.say(tag + b" OK done")
            elif cmd == b"FETCH":
                n = int(rest.split(b" ")[1])
                raw = self.server.messages[n - 1]
                self.wfile.write(b"* %d FETCH (BODY[]<0> {%d}\r\n" % (n, len(raw)) + raw + b")\r\n")
                self.say(tag + b" OK done")
            elif cmd == b"LOGOUT":
                self.say(b"* BYE")
                self.say(tag + b" OK done")
                return
            else:
                self.say(tag + b" OK done")
