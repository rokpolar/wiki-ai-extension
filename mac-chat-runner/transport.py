"""Authenticated loopback HTTP transport."""

from __future__ import annotations

import json
import secrets
from http.server import BaseHTTPRequestHandler
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ledger import Ledger

PORT = 8765
MAX_BODY = 1_000_000


def handler_for(ledger: Ledger, token: str):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass  # Do not log authorization headers or product contexts.

        def reply(self, status: int, value: dict):
            payload = json.dumps(value, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Cache-Control", "no-store")
            origin = self.headers.get("Origin", "")
            if origin.startswith("moz-extension://"):
                self.send_header("Access-Control-Allow-Origin", origin)
                self.send_header("Vary", "Origin")
            self.end_headers()
            self.wfile.write(payload)

        def do_OPTIONS(self):
            if self.path != "/rpc" or self.headers.get("Host") != f"127.0.0.1:{PORT}":
                self.reply(404, {"error": "not_found"})
                return
            origin = self.headers.get("Origin", "")
            if not origin.startswith("moz-extension://"):
                self.reply(403, {"error": "extension_only"})
                return
            requested_headers = {
                value.strip().lower()
                for value in self.headers.get(
                    "Access-Control-Request-Headers", ""
                ).split(",")
                if value.strip()
            }
            if self.headers.get(
                "Access-Control-Request-Method"
            ) != "POST" or not requested_headers <= {"authorization", "content-type"}:
                self.reply(403, {"error": "invalid_preflight"})
                return
            self.send_response(204)
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Access-Control-Allow-Methods", "POST, OPTIONS")
            self.send_header(
                "Access-Control-Allow-Headers", "Authorization, Content-Type"
            )
            self.send_header("Access-Control-Max-Age", "600")
            self.send_header("Vary", "Origin")
            self.end_headers()

        def do_POST(self):
            if self.path != "/rpc" or self.headers.get("Host") != f"127.0.0.1:{PORT}":
                self.reply(404, {"error": "not_found"})
                return
            origin = self.headers.get("Origin", "")
            if origin and not origin.startswith("moz-extension://"):
                self.reply(403, {"error": "extension_only"})
                return
            if not secrets.compare_digest(
                self.headers.get("Authorization", ""), f"Bearer {token}"
            ):
                self.reply(401, {"error": "invalid_token"})
                return
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= MAX_BODY:
                    raise ValueError("invalid_body_size")
                request = json.loads(self.rfile.read(size))
                if not isinstance(request, dict):
                    raise ValueError("invalid_request")
                self.reply(200, ledger.rpc(request))
            except (ValueError, TypeError) as error:
                self.reply(400, {"error": str(error)})

    return Handler
