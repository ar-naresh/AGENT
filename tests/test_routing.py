import unittest
from pavilion.routing import choose, infer_mode, prioritize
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
        self.assertEqual(choose("Create a 3D model and export STL with Sculta"), ["sculta-3d"])

    def test_no_elevation(self):
        tools = list(READ_TOOLS)
        names = prioritize(tools, "fix browser MCP", ["debug", "visual-qa"])
        self.assertEqual(names, ["find_context", "read_file"])
        self.assertCountEqual(READ_TOOLS, tools)

    def test_infer_mode_routing(self):
        self.assertEqual(infer_mode("Fix bug in counter.py", has_project=False)[0], "chat")
        self.assertEqual(infer_mode("Create a 3D bracket and export gear.stl", has_project=False, has_sculta=True)[0], "plan")
        self.assertEqual(infer_mode("Who are you?", has_project=True)[0], "chat")
        self.assertEqual(infer_mode("Explain counter.py architecture", has_project=True)[0], "plan")
        self.assertEqual(infer_mode("Review auth.py for issues", has_project=True)[0], "plan")
        self.assertEqual(infer_mode("Fix bug in counter.py", has_project=True)[0], "code")
        self.assertEqual(infer_mode("counter.py la bug fix pannu", has_project=True)[0], "code")
        self.assertEqual(infer_mode("புதிய கோப்பு உருவாக்கு", has_project=True)[0], "code")
        self.assertEqual(infer_mode("Create a 3D gear and export part.stl with Sculta", has_project=True, has_sculta=True)[0], "plan")
        self.assertEqual(infer_mode("Create a 3D gear and wire it into app.py", has_project=True, has_sculta=True)[0], "code")
