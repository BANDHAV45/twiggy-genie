"""Regression tests for public-host configuration and installer idempotence."""
import asyncio
import os
from unittest import TestCase
from unittest.mock import patch

from mcp.server.transport_security import TransportSecurityMiddleware
from starlette.requests import HTTPConnection

from backend.app.mcp.deployment_security import build_transport_security
from scripts.install_phase5 import patch_ignore, patch_main


def request_status(settings, host, origin=None):
    headers = [(b"host", host.encode())]
    if origin is not None:
        headers.append((b"origin", origin.encode()))
    connection = HTTPConnection({"type": "http", "headers": headers})
    result = asyncio.run(
        TransportSecurityMiddleware(settings).validate_request(connection)
    )
    return result.status_code if result is not None else 200


class DeploymentTests(TestCase):
    def settings(self, **env):
        with patch.dict(os.environ, env, clear=True):
            return build_transport_security()

    def test_local_client(self):
        self.assertEqual(request_status(self.settings(), "127.0.0.1:8000"), 200)

    def test_local_browser(self):
        self.assertEqual(request_status(self.settings(), "localhost:8000", "http://localhost:8000"), 200)

    def test_public_host(self):
        self.assertEqual(request_status(self.settings(TWIGGY_PUBLIC_HOST="genie.example.com"),
                                        "genie.example.com", "https://genie.example.com"), 200)

    def test_render_host(self):
        self.assertEqual(request_status(self.settings(RENDER_EXTERNAL_HOSTNAME="genie.onrender.com"),
                                        "genie.onrender.com"), 200)

    def test_untrusted_host_denied(self):
        self.assertEqual(request_status(self.settings(TWIGGY_PUBLIC_HOST="genie.example.com"),
                                        "evil.example.com"), 421)

    def test_untrusted_origin_denied(self):
        self.assertEqual(request_status(self.settings(TWIGGY_PUBLIC_HOST="genie.example.com"),
                                        "genie.example.com", "https://evil.example.com"), 403)

    def test_public_http_origin_denied(self):
        self.assertEqual(request_status(self.settings(TWIGGY_PUBLIC_HOST="genie.example.com"),
                                        "genie.example.com", "http://genie.example.com"), 403)

    def test_invalid_public_configuration(self):
        for value in ("*", "https://example.com", "example.com/a", "example.com:443"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.settings(TWIGGY_PUBLIC_HOST=value)

    def test_no_unsafe_wildcard(self):
        settings = self.settings(TWIGGY_PUBLIC_HOST="genie.example.com")
        self.assertTrue(settings.enable_dns_rebinding_protection)
        self.assertNotIn("*", settings.allowed_hosts)
        self.assertNotIn("*", settings.allowed_origins)

    def test_patch_main_is_idempotent(self):
        original = (
            "from backend.app.mcp.authentication import MCPAuthenticationMiddleware\n"
            "def server():\n"
            "    return FastMCP(\n"
            '        streamable_http_path="/mcp",\n'
            "    )\n"
        )
        modified = patch_main(original)
        self.assertIn("transport_security=build_transport_security()", modified)
        compile(modified, "main.py", "exec")
        self.assertEqual(patch_main(modified), modified)

    def test_patch_rejects_wrong_source(self):
        with self.assertRaises(RuntimeError):
            patch_main("print('not a server')")

    def test_gitignore_preserves_secrets(self):
        modified = patch_ignore(".env\n.venv/\n*.db\n")
        self.assertIn(".env\n", modified)
        self.assertIn("evals/**/results.json", modified)
        self.assertEqual(patch_ignore(modified), modified)
