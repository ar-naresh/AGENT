"""Bounded, opt-in speech worker contracts. These never load trained weights."""
from io import BytesIO, StringIO
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import wave

from pavilion.listener import Listener
from pavilion.voice import LocalWhisperTranscriber, ParadeeOutput, Transcriber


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

    def test_listener_drains_events_on_exit_and_validates_diagnose(self):
        listener = Listener()
        with self.assertRaisesRegex(ValueError, "Confirm"):
            listener.action({"cmd": "diagnose", "approved": False})
        with self.assertRaisesRegex(ValueError, "language"):
            listener.diagnose("en;rm -rf")

        class ExitedWorker:
            def __init__(self, code=0, lines=None, err=None):
                self._code = code
                self.stdout = StringIO("".join(lines or []))
                self.stderr = StringIO("".join(err or []))

            def poll(self):
                return self._code

            def kill(self):
                pass

            def wait(self, timeout=None):
                return self._code

        with patch("pavilion.listener.os.name", "nt"), patch("pavilion.listener.subprocess.Popen") as popen:
            popen.return_value = ExitedWorker(
                0, [json.dumps({"kind": "transcript", "text": "Open calculator"}) + "\n"]
            )
            owner = listener.action({"cmd": "start", "approved": True, "dictate": True})["owner"]
            events = listener.action({"cmd": "poll", "owner": owner})["events"]
            self.assertEqual(events, [{"kind": "transcript", "text": "Open calculator"}])
            listener.action({"cmd": "stop", "owner": owner})

        with patch("pavilion.listener.os.name", "nt"), patch("pavilion.listener.subprocess.Popen") as popen:
            popen.return_value = ExitedWorker(1, [], ["Access denied to audio device\n"])
            owner = listener.action({"cmd": "start", "approved": True})["owner"]
            with self.assertRaisesRegex(ValueError, "Access denied to audio device"):
                listener.action({"cmd": "poll", "owner": owner})
            listener.close()

        with patch("pavilion.listener.os.name", "nt"), patch("pavilion.listener.subprocess.run") as run_mock:
            run_mock.return_value = subprocess.CompletedProcess(
                ["powershell"], 0,
                stdout=json.dumps({"kind": "diagnostic", "ok": True, "code": "ok", "text": "Ready"}) + "\n",
                stderr="",
            )
            diag = listener.action({"cmd": "diagnose", "approved": True, "language": "en-US"})
            self.assertTrue(diag["ok"])
            self.assertIn("-Language", run_mock.call_args.args[0])

    def test_tamil_and_auto_voices_and_local_whisper_worker(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            en_dir = root / "en"
            ta_dir = root / "ta"
            w_dir = root / "whisper"
            (en_dir / "onnx").mkdir(parents=True)
            (en_dir / "onnx" / "paradee_int8.onnx").touch()
            (en_dir / "config.json").touch()
            ta_dir.mkdir()
            (ta_dir / "paradee_tamil_mv_int8.onnx").touch()
            (ta_dir / "vocab.json").touch()
            w_dir.mkdir()
            (w_dir / "config.json").touch()
            (w_dir / "model.safetensors").touch()
            with patch.dict(os.environ, {
                "PAVILION_PARADEE": str(en_dir),
                "PAVILION_PARADEE_TAMIL": str(ta_dir),
                "PAVILION_WHISPER": str(w_dir),
            }):
                out = ParadeeOutput.configured()
                self.assertIsNotNone(out)
                voices = out.available_voices()
                self.assertIn("auto_ta_en", voices)
                self.assertIn("ta_female", voices)
                self.assertIn("af_heart", voices)
                stt = LocalWhisperTranscriber.configured()
                self.assertIsNotNone(stt)

                wav = silent_wav()
                def fake_tts(command, **options):
                    self.assertEqual(options["env"]["PAVILION_PARADEE_TAMIL"], str(ta_dir))
                    Path(command[-1]).write_bytes(wav)
                with patch("pavilion.voice.subprocess.run", side_effect=fake_tts):
                    self.assertEqual(out.synthesize("வணக்கம் hello", "auto_ta_en"), wav)

                with patch("pavilion.voice.subprocess.run") as run_stt:
                    run_stt.return_value = subprocess.CompletedProcess(
                        ["python"], 0, stdout=json.dumps({"transcript": "வணக்கம்"}) + "\n", stderr=""
                    )
                    info = stt.transcribe_info(wav, "auto")
                    self.assertEqual(info, {"transcript": "வணக்கம்", "language": "ta"})
                    self.assertEqual(run_stt.call_args.kwargs["env"]["TRANSFORMERS_OFFLINE"], "1")
