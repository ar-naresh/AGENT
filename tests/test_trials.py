import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pavilion.trials import run


class TrialTests(unittest.TestCase):
    def test_no_edit_is_scored_even_if_model_claims_completion(self):
        with tempfile.TemporaryDirectory() as temp, patch(
            "pavilion.provider.LocalModel.complete", return_value={"content": "Done."}
        ):
            root = Path(temp) / "control"
            results = list(run(root, 8080, "mock"))
            self.assertEqual(len(results), 2)
            for result in results:
                self.assertEqual(result["accepted"], 0)
                record = json.loads((root / result["task"] / "run.json").read_text(encoding="utf-8"))
                self.assertEqual(record["status"], "completed")
                self.assertEqual(record["metrics"]["calls"], 1)
