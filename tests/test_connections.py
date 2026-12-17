import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from unittest.mock import patch

from pavilion.connections import ConnectedModel, Connection, Connections, PRESETS, ProviderError
from pavilion.provider import DEFAULT_MODEL
from pavilion.screen import Desktop, validate_image
import test_pavilion


TOOLS = [{"type": "function", "function": {"name": "read_file", "description": "Read",
          "parameters": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}}}]
MESSAGES = [{"role": "system", "content": "Conserve scope."}, {"role": "user", "content": "Read index."}]


class ConnectionsTest(unittest.TestCase):
    def setUp(self):
        self.manager = Connections()

    def create(self, preset, **kwargs):
        return self.manager.add({"preset": preset, "key": "session-fixture-secret", **kwargs})

    def wire(self, model, messages=MESSAGES, tools=TOOLS):
        request = model.make_request(messages, tools)
        return request, json.loads(request.data)

    def test_catalog_routes_keys_only_to_expected_host(self):
        for name, preset in PRESETS.items():
            if name == "custom" or not preset.url:
                continue
            with self.subTest(preset=name):
                connection = self.create(name)
                model = ConnectedModel("model-name", connection)
                request, body = self.wire(model)
                self.assertTrue(request.full_url.startswith(preset.url))
                self.assertNotIn("session-fixture-secret", request.full_url)
                self.assertNotIn("session-fixture-secret", json.dumps(connection.metadata()))
                self.assertNotIn("session-fixture-secret", json.dumps(body))
                if preset.auth != "none":
                    self.assertIn("session-fixture-secret", str(request.header_items()))

    def test_unsafe_endpoint_and_secret_url_rejected(self):
        for url in ("http://example.org/openai", "https://foo:secret@example.com", "https://example.com/?key=secret"):
            with self.subTest(url=url), self.assertRaises(ProviderError):
                self.create("custom", endpoint=url)
        self.create("azure", endpoint="https://fixture.openai.azure.com/api?api-version=2026-01-01")

    def test_anthropic_normalizes_function_use_and_result(self):
        model = ConnectedModel("claude-example", self.create("anthropic"))
        answer = model.parse_payload({"content": [
            {"type": "tool_use", "id": "tool_1", "name": "read_file", "input": {"path": "index.py"}},
        ]})
        turn = {"role": "assistant", "content": None, "tool_calls": answer["tool_calls"]}
        result = {"role": "tool", "tool_call_id": "tool_1", "content": "ok"}
        _, body = self.wire(model, [*MESSAGES, turn, result])
        self.assertEqual(body["messages"][-1]["content"][0]["tool_use_id"], "tool_1")
        self.assertEqual(body["tools"][0]["input_schema"]["required"], ["path"])

    def test_gemini_keeps_function_signature_and_response_id(self):
        model = ConnectedModel("models/gemini-example", self.create("gemini"))
        answer = model.parse_payload({"candidates": [{"content": {"parts": [
            {"functionCall": {"id": "gem_1", "name": "read_file", "args": {"path": "index"}}, "thoughtSignature": "opaque"},
        ]}}]})
        turn = {"role": "assistant", "content": None, "tool_calls": answer["tool_calls"], "wire": answer["wire"]}
        result = {"role": "tool", "tool_call_id": "gem_1", "content": "ok"}
        request, body = self.wire(model, [*MESSAGES, turn, result])
        self.assertTrue(request.full_url.endswith("/models/gemini-example:generateContent"))
        self.assertEqual(body["contents"][-2]["parts"][0]["thoughtSignature"], "opaque")
        self.assertEqual(body["contents"][-1]["parts"][0]["functionResponse"]["id"], "gem_1")
        self.assertIn("parametersJsonSchema", body["tools"][0]["functionDeclarations"][0])

    def test_openai_responses_replays_encrypted_reasoning_and_call(self):
        model = ConnectedModel("openai-fixture", self.create("openai"))
        reply = {"output": [
            {"type": "reasoning", "id": "rs_1", "encrypted_content": "opaque"},
            {"type": "function_call", "id": "fc_1", "call_id": "call_1", "name": "read_file", "arguments": '{"path":"index"}'},
        ]}
        with patch.object(model, "open", return_value=io.BytesIO(json.dumps(reply).encode())):
            first = model.complete(MESSAGES, TOOLS)
        turn = {"role": "assistant", "content": None, "tool_calls": first["tool_calls"], "wire": first["wire"]}
        result = {"role": "tool", "tool_call_id": "call_1", "content": "ok"}
        _, body = self.wire(model, [*MESSAGES, turn, result])
        self.assertFalse(body["store"])
        self.assertEqual(body["input"][1]["encrypted_content"], "opaque")
        self.assertEqual(body["input"][-1]["call_id"], "call_1")

    def test_screen_attachment_is_converted_per_protocol(self):
        image = "data:image/jpeg;base64,/9j/2Q=="
        validate_image(image)
        prompt = [{"type": "text", "text": "Describe the screen."}, {"type": "image_url", "image_url": {"url": image}}]
        for preset in ("openai", "gemini", "anthropic", "nvidia"):
            with self.subTest(preset=preset):
                model = ConnectedModel("vision-fixture", self.create(preset))
                _, body = self.wire(model, [MESSAGES[0], {"role": "user", "content": prompt}], [])
                self.assertIn("/9j/2Q==", json.dumps(body))
        with self.assertRaises(ValueError):
            validate_image("data:image/jpeg;base64,YWJj")
        with self.assertRaisesRegex(ValueError, "Confirm"):
            Desktop().click(1, 1, False)

    def test_workspace_memory_is_included_only_when_selected(self):
        fixture = test_pavilion.PavilionTests()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        agent = fixture.agent()
        agent.store.save_workspace_note("Prefer isolated worktrees.")
        observed = []
        class Inspect:
            model = "fixture"
            def complete(self, messages, tools):
                observed.append(messages)
                return {"content": "ok"}
        with patch("pavilion.agent.Demo", return_value=Inspect()):
            default = agent.start("Assess", "plan", "demo", DEFAULT_MODEL, False)
            fixture.finish(agent, default)
            chosen = agent.start("Assess", "plan", "demo", DEFAULT_MODEL, False, use_memory=True)
            fixture.finish(agent, chosen)
        self.assertNotIn("Prefer isolated worktrees.", json.dumps(observed[0]))
        self.assertIn("Prefer isolated worktrees.", json.dumps(observed[1]))
        self.assertNotIn("Prefer isolated worktrees.", agent.store.get(chosen)["prompt"])

    def test_ui_api_connection_list_and_run_database_do_not_return_keys(self):
        fixture = test_pavilion.PavilionTests()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        agent = fixture.agent()
        with fixture.running_server(agent) as url:
            with urlopen(url) as response:
                token = response.read().decode().split('name="pavilion-token" content="')[1].split('"')[0]

            def api(path, body=None):
                req = Request(url + path, data=json.dumps(body).encode() if body is not None else None,
                              headers={"X-Pavilion-Token": token, "Content-Type": "application/json"})
                with contextlib.closing(urlopen(req)) as response:
                    return json.load(response)

            connected = api("/api/connections", {"preset": "openai", "key": "test-key-for-this-connection"})
            self.assertNotIn("test-key-for-this-connection", json.dumps(api("/api/connections")))
            with self.assertRaises(HTTPError):
                api("/api/runs", {"prompt": "Run", "provider": "connected", "connection": connected["id"]})
            with patch.object(ConnectedModel, "complete", return_value={"content": "fixture done"}):
                result = api("/api/runs", {"prompt": "Run", "model": "example", "provider": "connected",
                             "connection": connected["id"], "cloudAllowed": True})
                run = fixture.finish(agent, result["id"])
            self.assertEqual(run["answer"], "fixture done")
            self.assertNotIn("test-key-for-this-connection", json.dumps(run))
            with self.assertRaises(HTTPError):
                api("/api/mcp/action", {"server": "example", "action": "tool", "item": "change"})
            api("/api/connections/remove", {"id": connected["id"]})
            self.assertEqual(api("/api/connections")["connections"], [])

    def test_protocol_refusal_and_empty_error_mapping(self):
        gem = ConnectedModel("gemini-2.5", Connection("g", "Gem", "gemini", PRESETS["gemini"].url, "x-goog-api-key", "k"))
        with self.assertRaisesRegex(ProviderError, "declined"):
            gem.parse_payload({"candidates": [{"finishReason": "SAFETY", "content": {"parts": []}}]})
        ant = ConnectedModel("claude", Connection("a", "Ant", "anthropic", PRESETS["anthropic"].url, "x-api-key", "k"))
        with self.assertRaisesRegex(ProviderError, "invalid completion"):
            ant.parse_payload({"content": [], "stop_reason": "end_turn"})


if __name__ == "__main__":
    unittest.main()
