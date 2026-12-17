from pathlib import Path
from socket import socket
import subprocess
import sys
import tempfile
import time
import unittest
from urllib.error import HTTPError, URLError
from urllib.request import urlopen

from pavilion.resources import ResourceCatalog


FIXTURE = """
import sys

from mcp.server.fastmcp import FastMCP

port = int(sys.argv[1])
transport = sys.argv[2]
server = FastMCP("fixture", host="127.0.0.1", port=port)
@server.resource("notes://fixture")
def documentation() -> str:
    return "Configured resource"

@server.tool()
def double(number: int) -> int:
    return number * 2

@server.prompt()
def greet(name: str) -> str:
    return "Greet " + name

server.run(transport=transport)
"""


class TransportTest(unittest.TestCase):
    def test_http_and_sse_support_resources_tools_and_prompts(self):
        try:
            import mcp
        except ImportError:
            self.skipTest("MCP optional dependency is unavailable.")
        for mode, kind, route in (("streamable-http", "http", "/mcp"), ("sse", "sse", "/sse")):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as directory:
                script = Path(directory) / "server.py"
                script.write_text(FIXTURE, encoding="utf-8")
                with socket() as address:
                    address.bind(("127.0.0.1", 0))
                    port = address.getsockname()[1]
                url = f"http://127.0.0.1:{port}"
                with subprocess.Popen(
                    [sys.executable, str(script), str(port), mode],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                ) as child:
                    try:
                        for _ in range(80):
                            try:
                                with urlopen(url + "/ready", timeout=0.2):
                                    break
                            except HTTPError:
                                break
                            except (URLError, TimeoutError):
                                time.sleep(0.08)
                        else:
                            self.fail("MCP test server did not start.")
                        client = ResourceCatalog()
                        client.add_remote("fixture", kind, url + route)
                        catalog = client.request("fixture", action="discover")
                        self.assertEqual(catalog["tools"][0]["name"], "double")
                        self.assertEqual(client.request("fixture", "notes://fixture")["text"], "Configured resource")
                        self.assertIn("12", client.request("fixture", action="tool", item="double", arguments={"number": 6})["text"])
                        self.assertEqual(client.request("fixture", action="prompt", item="greet", arguments={"name": "Naresh"})["text"], "Greet Naresh")
                    finally:
                        if child.poll() is None:
                            child.terminate()
                            child.wait(timeout=8)


if __name__ == "__main__":
    unittest.main()
