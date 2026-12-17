"""Bounded, opt-in speech worker contracts. These never load trained weights."""
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import wave

from pavilion.voice import ParadeeOutput, Transcriber


def silent_wav(seconds=1):
    source = BytesIO()
    with wave.open(source, "wb") as audio:
        audio.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        audio.writeframes(bytes(32000 * seconds))
    return source.getvalue()


class VoiceTests(unittest.TestCase):
    def test_activation_needs_explicit_local_model_and_config(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {"PAVILION_PARADEE": tmp}):
            folder = Path(tmp)
            self.assertIsNone(ParadeeOutput.configured())
            (folder / "onnx").mkdir()
            (folder / "onnx" / "paradee_int8.onnx").touch()
            self.assertIsNone(ParadeeOutput.configured())
            (folder / "config.json").touch()
            self.assertEqual(ParadeeOutput.configured(), ParadeeOutput(folder))

    def test_invalid_voice_or_input_never_launches_worker(self):
        with patch("pavilion.voice.subprocess.run") as worker:
            for text, voice in [("", "af_heart"), ("z" * 401, "bf_isabella"), ("hi", []), ("hello", "unlisted")]:
                with self.assertRaises(ValueError):
                    ParadeeOutput(Path.cwd()).synthesize(text, voice)
            worker.assert_not_called()

    def test_private_output_worker_and_cleanup(self):
        spoken = "test result contents"
        wav = silent_wav()
        def simulate(command, **options):
            self.assertIn("-I", command)
            self.assertNotIn(spoken, " ".join(command))
            self.assertNotIn("NVIDIA_API_KEY", options["env"])
            self.assertEqual(options["env"]["HF_HUB_OFFLINE"], "1")
            self.assertEqual(options["timeout"], 25)
            self.assertEqual(json.loads(options["input"]), ["af_heart", spoken])
            Path(command[-1]).write_bytes(wav)

        with patch.dict(os.environ, {"NVIDIA_API_KEY": "fixture"}), patch(
            "pavilion.voice.subprocess.run", side_effect=simulate
        ) as worker:
            self.assertEqual(ParadeeOutput(Path.cwd()).synthesize(spoken, "af_heart"), wav)
            self.assertFalse(Path(worker.call_args.args[0][-1]).exists())

    def test_timeouts_and_cleanup(self):
        with patch("pavilion.voice.subprocess.run", side_effect=subprocess.TimeoutExpired("fixture", 1)) as worker:
            with self.assertRaisesRegex(ValueError, "transcription timed out"):
                Transcriber(Path("tool"), Path("weights")).transcribe(silent_wav(), "ta")
            command = worker.call_args.args[0]
            self.assertFalse(Path(command[command.index("-f") + 1]).exists())
            with self.assertRaisesRegex(ValueError, "synthesis timed out"):
                ParadeeOutput(Path.cwd()).synthesize("hi", "af_heart")
