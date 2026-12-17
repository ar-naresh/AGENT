from unittest import TestCase
from unittest.mock import Mock
from pavilion.screen import Desktop

class Workflows(TestCase):
    def setUp(self):
        self.d=Desktop()
        self.d.available=True
        self.d.binding="bound"
        self.d.target=(1,2,"test")
        self.d._pause=Mock()
        self.d.click=Mock()

    def test_preflight(self):
        for script in ["click 1 2\nshell", "tab\n"*13, "type "+"x"*257, "wait-color 2 2", "click 9 8 #FFFFFF"]:
            with self.assertRaises(ValueError):
                self.d.run_plan(script,"bound",True)
        self.d.click.assert_not_called()

    def test_approval(self):
        for consent,binding in [(False,"bound"),(True,"stale"),("yes","bound")]:
            with self.assertRaises(ValueError):
                self.d.run_plan("tab",binding,consent)
        self.d.click.assert_not_called()

    def test_observe(self):
        self.d.click.side_effect=[{"matched":False},{"matched":True},{}]
        result=self.d.run_plan("wait-color 1 2 #FFFFFF\ntype hello","bound",True)
        self.assertEqual(result["steps"],2)
        self.assertEqual(self.d.click.call_count,3)
        self.d.click.assert_called_with(0,0,True,"type","hello")

    def test_break(self):
        self.d.click.side_effect=ValueError("Lost focus")
        with self.assertRaisesRegex(ValueError,"step 1"):
            self.d.run_plan("click 2 3\nenter","bound",True)
        self.d.click.assert_called_once()
        self.assertFalse(self.d.running)

    def test_stop(self):
        self.d._win32=Mock()
        self.d.stop_plan()
        with self.assertRaisesRegex(ValueError,"cancelled"):
            Desktop._pause(self.d,.2)
