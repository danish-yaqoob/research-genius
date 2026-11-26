import json
import os
import tempfile
import threading
import time
import unittest
from http.client import HTTPConnection
from pathlib import Path
from unittest.mock import patch

from app.literature import lookup
from app.providers import ProviderError, Registry, structured
from app.server import make_server


class AdapterTests(unittest.TestCase):
    def test_adapters_translate_provider_payload_and_usage(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "models.json"
            entries = {provider: {"provider": provider, "model": "fixture", "base_url": "https://model.example/v1",
                                  "key_env": "RG_TEST_KEY"}
                       for provider in ("openai", "anthropic", "deepseek", "qwen", "compatible", "local")}
            path.write_text(json.dumps({"models": entries}), encoding="utf-8")
            registry = Registry(path)
            for provider in entries:
                with self.subTest(provider=provider), patch.dict(os.environ, {"RG_TEST_KEY": "fixture-token"}):
                    alternate = provider == "anthropic"
                    response = ({"content": [{"type": "text", "text": "{}"}], "usage": {"input_tokens": 9, "output_tokens": 3}}
                                if alternate else {"choices": [{"message": {"content": "{}"}}],
                                                   "usage": {"prompt_tokens": 9, "completion_tokens": 3}})
                    with patch("app.providers.retrieve", return_value=json.dumps(response).encode()) as request:
                        self.assertEqual(("{}", (9, 3)), registry.complete(provider, "system", "task", 256, 2))
                    url, headers, payload, timeout = request.call_args.args
                    self.assertTrue(url.endswith("/messages" if alternate else "/chat/completions"))
                    self.assertIn("x-api-key" if alternate else "Authorization", headers)
                    self.assertEqual(256, payload["max_completion_tokens" if provider == "openai" else "max_tokens"])
                    self.assertEqual(2, timeout)

    def test_malformed_json_is_rejected(self):
        for invalid in ("text", "[]", '[1]', '{"amount":NaN}', '{"huge":1e999}'):
            with self.subTest(invalid=invalid), self.assertRaises(ProviderError):
                structured(invalid)

    def test_index_metadata_only_and_unicode_query(self):
        fixture = {"message": {"items": [{"title": ["A fixture title"], "author": [{"given": "A", "family": "Author"}],
                                         "issued": {"date-parts": [[2024]]}, "DOI": "10.1000/fixture",
                                         "URL": "https://doi.org/10.1000/fixture"}]}}
        with patch("app.literature.retrieve", return_value=json.dumps(fixture).encode()) as remote, patch(
                "app.literature.arxiv", return_value=[]), patch("app.literature.openalex", return_value=[]), patch(
                "app.literature.semantic_scholar", return_value=[]):
            references, errors = lookup(["prime gaps", "素数间隔", "простые числа"])
        self.assertEqual([], errors)
        self.assertEqual(1, len(references))
        self.assertEqual(["A Author"], references[0]["authors"])
        self.assertIn("%E7%B4%A0", remote.call_args_list[1].args[0])


class HttpTests(unittest.TestCase):
    def test_full_project_lifecycle_over_http(self):
        with tempfile.TemporaryDirectory() as folder:
            server = make_server("127.0.0.1", 0, Path(folder) / "http.sqlite3", None, seed=False)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            client = HTTPConnection("127.0.0.1", server.server_port, timeout=5)

            def call(method, path, body=None, headers=None):
                client.request(method, path, body=json.dumps(body) if body is not None else None,
                               headers={"Content-Type": "application/json", **(headers or {})})
                response = client.getresponse()
                data = response.read()
                return response.status, json.loads(data) if path.startswith("/api/") else data

            def wait_for(path, check):
                deadline = time.monotonic() + 6
                while time.monotonic() < deadline:
                    status, result = call("GET", path)
                    self.assertEqual(200, status)
                    if check(result):
                        return result
                    time.sleep(.03)
                self.fail("Timed out waiting for a workflow transition.")

            try:
                self.assertIn(b"ResearchGenius", call("GET", "/")[1])
                self.assertEqual(403, call("POST", "/api/projects", {}, {"Origin": "https://example.org"})[0])
                status, project = call("POST", "/api/projects", {"title": "HTTP fixture", "question": "Compare small cases.", "lanes": 2})
                self.assertEqual(201, status)
                path = "/api/projects/" + project["id"]
                planned = wait_for(path, lambda value: value["state"] == "awaiting_approval")
                self.assertEqual(2, len(planned["lanes"]))
                self.assertEqual(200, call("POST", path + "/approve", {})[0])
                self.assertEqual(202, call("POST", path + "/round", {})[0])
                result = wait_for(path, lambda value: value["rounds"] and value["rounds"][0]["state"] == "completed")
                self.assertEqual(0, result["usage"]["calls"])
                self.assertTrue(call("GET", path + "/records?q=domain")[1])
                self.assertTrue(call("GET", path + "/export")[1]["records"])
                self.assertEqual(200, call("PATCH", path + "/settings", {"interval": 30, "auto": True})[0])
                self.assertEqual(200, call("POST", path + "/stop", {})[0])
                self.assertEqual("stopped", call("GET", path)[1]["state"])
            finally:
                client.close()
                server.shutdown()
                thread.join(2)
                server.server_close()
                server.workbench.close()

