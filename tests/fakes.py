"""Stand-ins for Zendesk and Gemini, shared by the tests."""
import itertools
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

from google.genai import errors, types


def article(id=1, title="My Title", body="<p>Hello</p>"):
    """An article as the Zendesk API returns it."""
    return {"id": id, "title": title, "body": body,
            "html_url": f"https://support.optisigns.com/hc/en-us/articles/{id}-My-Title"}


def api_error(code):
    """The exception the Gemini SDK raises for an HTTP error."""
    kind = errors.ServerError if code >= 500 else errors.ClientError
    return kind(code, {"error": {"code": code, "message": "secret detail", "status": "OOPS"}})


class FakeGemini:
    """The few google-genai client methods that Store calls, kept in memory."""

    def __init__(self):
        self.ids = itertools.count(1)
        self.docs = {}  # document name -> types.Document
        self.calls = []  # ("upload" or "delete", document name), in order
        self.upload_error = None  # raised by every upload
        self.indexing_error = None  # reported by every finished operation
        self.after_wait = {}  # document name -> its state the next time we ask
        self.file_search_stores = SimpleNamespace(
            list=lambda: [SimpleNamespace(name="stores/1", display_name="docs-kb")],
            upload_to_file_search_store=self.upload,
            documents=SimpleNamespace(
                list=lambda parent, config: list(self.docs.values()),
                get=self.get,
                delete=self.delete,
            ),
        )

    def upload(self, file_search_store_name, file, config):
        if self.upload_error:
            raise self.upload_error
        name = f"doc-{next(self.ids)}"
        self.calls.append(("upload", name))
        if self.indexing_error:
            return SimpleNamespace(done=True, error=self.indexing_error)
        self.docs[name] = types.Document(
            name=name, state="STATE_ACTIVE", custom_metadata=config["custom_metadata"]
        )
        return SimpleNamespace(done=True, error=None,
                               response=SimpleNamespace(document_name=name))

    def get(self, name):
        if name in self.after_wait:
            self.docs[name].state = types.DocumentState(self.after_wait.pop(name))
        return self.docs[name]

    def delete(self, name, config):
        self.calls.append(("delete", name))
        del self.docs[name]


class GeminiServer(ThreadingHTTPServer):
    """A local HTTP server for the real SDK. It can refuse the step that sends the file.

    An upload is two requests: "start" returns an upload URL, then the bytes go there.
    """

    def __init__(self):
        super().__init__(("127.0.0.1", 0), GeminiHandler)
        self.url = f"http://127.0.0.1:{self.server_port}"
        self.refusals = []  # HTTP statuses for the next attempts to send bytes
        self.always_refuse = None  # an HTTP status for every attempt
        self.sends = 0
        self.lock = threading.Lock()


class GeminiHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, status, body, **headers):
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        for name, value in headers.items():
            self.send_header(name.replace("_", "-"), value)
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        path = self.path.split("?")[0]
        if path.endswith("/fileSearchStores"):
            self.reply(200, {"fileSearchStores": [
                {"name": "fileSearchStores/1", "displayName": "docs-kb"}]})
        elif path.endswith("/documents"):
            self.reply(200, {})  # the store is empty
        else:
            self.reply(200, {"name": "fileSearchStores/1/documents/1", "state": "STATE_ACTIVE"})

    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        if self.headers.get("X-Goog-Upload-Command") == "start":
            return self.reply(200, {}, X_Goog_Upload_URL=f"{self.server.url}/send",
                              X_Goog_Upload_Status="active")
        with self.server.lock:
            self.server.sends += 1
            refusals = self.server.refusals
            status = refusals.pop(0) if refusals else self.server.always_refuse
        if status:
            body = {"error": {"code": status, "message": "secret detail", "status": "OOPS"}}
        else:
            body = {"name": "operations/1", "done": True,
                    "response": {"documentName": "fileSearchStores/1/documents/1"}}
        self.reply(status or 200, body, X_Goog_Upload_Status="final")
