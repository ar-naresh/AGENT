import unittest
from pavilion.routing import choose, prioritize
from pavilion.agent import READ_TOOLS

class RoutingTests(unittest.TestCase):
    def test_match(self):
        self.assertEqual(choose("Fix the dashboard layout"), ["visual-qa", "debug"])
        self.assertEqual(choose("பிழை"), ["debug", "mixed-language"])
        self.assertEqual(choose("Fix bug and refactor counter.py pannu"), ["debug", "refactor", "mixed-language"])
        self.assertEqual(choose("Excel report"), ["gta-workbook"])
        self.assertEqual(choose("fix this", ""), [])
        self.assertEqual(choose("fix this", "performance"), ["performance"])
        self.assertEqual(choose("where?", image=True), ["screen-guide"])

    def test_no_elevation(self):
        tools = list(READ_TOOLS)
        names = prioritize(tools, "fix browser MCP", ["debug", "visual-qa"])
        self.assertEqual(names, ["find_context", "read_file"])
        self.assertCountEqual(READ_TOOLS, tools)
