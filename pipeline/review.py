"""Stage 7: a local web page for reviewing taxa and facts. Binds to 127.0.0.1 only."""

from __future__ import annotations

import json
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from .build import apply_decision, assemble, empty_review
from .config import Deck, Store

PAGE = Path(__file__).with_name("review.html")


def deck_summary(store: Store, deck: Deck) -> dict[str, Any]:
    info = {"id": deck.id, "title": deck.title, "rank": deck.target_rank, "root": deck.root_label}
    if not store.exists("02_crosscheck"):
        return {**info, "ready": False}
    taxa = assemble(store, deck)
    return {**info, "ready": True, "taxa": len(taxa),
            "undecided": sum(t["include"] is None for t in taxa),
            "open_facts": sum(1 for t in taxa for f in t["facts"] if f["passed"] and f["status"] is None),
            "no_facts": sum(1 for t in taxa if t["include"] is True
                            and not any(f["status"] == "approved" for f in t["facts"]))}


def make_handler(decks: list[tuple[Store, Deck]]) -> type[BaseHTTPRequestHandler]:
    lock = threading.Lock()
    by_id = {d.id: (s, d) for s, d in decks}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: Any) -> None:  # keep the terminal quiet
            pass

        def _send(self, status: int, body: bytes, ctype: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, status: int, data: Any) -> None:
            self._send(status, json.dumps(data, ensure_ascii=False).encode("utf-8"), "application/json")

        def do_GET(self) -> None:
            path, _, query = self.path.partition("?")
            params = dict(urllib.parse.parse_qsl(query))
            if path in {"/", "/index.html"}:
                self._send(200, PAGE.read_bytes(), "text/html; charset=utf-8")
            elif path == "/api/decks":
                with lock:
                    self._json(200, [deck_summary(s, d) for s, d in decks])
            elif path == "/api/data" and params.get("deck") in by_id:
                store, deck = by_id[params["deck"]]
                with lock:
                    if not store.exists("02_crosscheck"):
                        self._json(409, {"error": f"Run the stages for {deck.id} first."})
                        return
                    source = store.read("02_crosscheck")["source"]
                    self._json(200, {"deck": {"id": deck.id, "title": deck.title, "rank": deck.target_rank,
                                              "checklist": source.get("name", "checklist"),
                                              "trust": source.get("trust", "high")},
                                     "taxa": assemble(store, deck)})
            else:
                self._send(404, b"not found", "text/plain")

        def do_POST(self) -> None:
            if self.path != "/api/decide":
                self._send(404, b"not found", "text/plain")
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
                req = json.loads(self.rfile.read(length) or b"{}")
                store, deck = by_id[req["deck"]]
                with lock:
                    review = store.read("review", default=empty_review())
                    apply_decision(review, req["taxon"], req["field"], req.get("value"), req.get("fact_id"))
                    store.write("review", review)
                    taxon = next(t for t in assemble(store, deck) if t["name"] == req["taxon"])
                self._json(200, taxon)
            except (KeyError, ValueError, StopIteration, json.JSONDecodeError) as err:
                self._json(400, {"error": str(err)})

    return Handler


def serve(decks: list[tuple[Store, Deck]], port: int) -> None:
    server = ThreadingHTTPServer(("127.0.0.1", port), make_handler(decks))
    print(f"Reviewing {len(decks)} decks at http://127.0.0.1:{port}. Press Ctrl+C to stop.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
