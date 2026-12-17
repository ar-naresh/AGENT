from unittest import TestCase
from unittest.mock import Mock, patch
from pavilion import chat
from pavilion.screen import Desktop


class Workflows(TestCase):
    def setUp(self):
        self.d = Desktop()
        self.d.available = True
        self.d.binding = "bound"
        self.d.target = (1, 2, "test")
        self.d._pause = Mock()
        self.d._win32 = Mock()
        self.d._win32.return_value.IsWindow.return_value = False
        self.d.click = Mock()

    def test_preflight(self):
        for script in [
            "click 1 2\nshell",
            "tab\n" * 13,
            "type " + "x" * 257,
            "wait-color 2 2",
            "click 9 8 #FFFFFF",
            "pause 10",
            "pause 2500",
            "wait-change 1 2 0 5",
        ]:
            with self.assertRaises(ValueError):
                self.d.run_plan(script, "bound", True)
        self.d.click.assert_not_called()

    def test_approval(self):
        for consent, binding in [(False, "bound"), (True, "stale"), ("yes", "bound")]:
            with self.assertRaises(ValueError):
                self.d.run_plan("tab", binding, consent)
        self.d.click.assert_not_called()

    def test_observe(self):
        self.d.click.side_effect = [{"matched": False}, {"matched": True}, {}]
        result = self.d.run_plan("wait-color 1 2 #FFFFFF\ntype hello", "bound", True)
        self.assertEqual(result["steps"], 2)
        self.assertEqual(result["steps_completed"], 2)
        self.assertEqual(self.d.click.call_count, 3)
        self.d.click.assert_called_with(0, 0, True, "type", "hello")

    def test_break_records_recovery_report(self):
        self.d.click.side_effect = [{}, ValueError("Lost focus")]
        with self.assertRaisesRegex(ValueError, "step 2"):
            self.d.run_plan("click 2 3\nenter\ntab", "bound", True)
        self.assertEqual(self.d.click.call_count, 2)
        self.assertFalse(self.d.running)
        self.assertEqual(self.d.last_report["steps_completed"], 1)
        self.assertEqual(self.d.last_report["failed_step"], 2)
        self.assertEqual(self.d.last_report["remaining_script"], "enter\ntab")

    def test_stop(self):
        self.d._win32 = Mock()
        self.d.stop_plan()
        with self.assertRaisesRegex(ValueError, "cancelled"):
            Desktop._pause(self.d, .2)

    def test_wait_change_pause_and_verify_change(self):
        with patch.object(self.d, "_capture_digest", side_effect=["base", "before", "before", "after", "after", "after"]):
            result = self.d.run_plan("pause 250\nwait-change 0 0 100 100\nverify-change", "bound", True)
            self.assertEqual(result["steps_completed"], 3)
            self.assertTrue(result["changed"])
            self.assertTrue(result["verified"])

        with patch.object(self.d, "_capture_digest", side_effect=["same", "same"]):
            with self.assertRaisesRegex(ValueError, "step 1"):
                self.d.run_plan("verify-change", "bound", True)

    def test_vision_drafting_and_chat_marker(self):
        draft = Desktop.draft_from_steps(
            [
                {"action": "click", "x": 500, "y": 250},
                {"action": "type", "text": "Hello"},
                {"action": "wait-change"},
                {"action": "pause", "ms": 300},
                {"action": "verify-change"},
            ],
            target_width=800,
            target_height=600,
            normalized=True,
        )
        self.assertEqual(draft["steps"], 5)
        self.assertTrue(draft["scaled"])
        self.assertEqual(
            draft["script"],
            "click 400 150\ntype Hello\nwait-change\npause 300\nverify-change",
        )
        unscaled = Desktop.draft_from_steps([{"action": "click", "x": 100, "y": 200}], normalized=True)
        self.assertTrue(unscaled["warnings"])
        self.assertFalse(unscaled["scaled"])

        text, parsed = chat.workflow('Try this draft.\n[[workflow:[{"action":"click","x":100,"y":200},{"action":"enter"}]]]')
        self.assertEqual(text, "Try this draft.")
        self.assertEqual(len(parsed), 2)

    def test_target_validation_rejects_minimized_and_size_change(self):
        user = Mock()
        user.IsWindow.return_value = 1
        user.IsWindowVisible.return_value = 1
        user.IsIconic.return_value = 1
        self.d.target = (10, 20, "App")
        with self.assertRaisesRegex(ValueError, "minimized"):
            self.d._validate_target(user)

        user.IsIconic.return_value = 0
        user.GetForegroundWindow.return_value = 10
        user.GetWindowTextLengthW.return_value = 3
        with patch("pavilion.screen.Desktop._window_title", return_value="App"), \
             patch("pavilion.screen.Desktop._window_class", return_value="Edit"), \
             patch.object(user, "GetWindowThreadProcessId", side_effect=lambda h, p: setattr(p._obj, "value", 20)), \
             patch.object(user, "GetClientRect", side_effect=lambda h, r: (setattr(r._obj, "right", 400), setattr(r._obj, "bottom", 300), 1)[2]):
            self.d.target_meta = {"handle": 10, "class_name": "Edit", "width": 500, "height": 300}
            with self.assertRaisesRegex(ValueError, "size changed"):
                self.d._validate_target(user, require_size=True)
