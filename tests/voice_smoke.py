"""Run in Chromium separately. Uses synthetic microphone audio, no physical input."""
import io
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
import wave

from playwright.sync_api import expect, sync_playwright

from pavilion.agent import Agent
from pavilion.cli import demo_repository
from pavilion.server import serve
from test_voice import silent_wav


class VoiceBrowser(unittest.TestCase):
    def test_local_recording_and_barge_in(self):
        class FixtureInput:
            def __init__(self):
                self.calls = []

            def transcribe(self, audio, language):
                with wave.open(io.BytesIO(audio)) as sample:
                    self.calls.append((language, sample.getframerate(), sample.getnframes()))
                return "சோதனை test"

        voice = FixtureInput()
        with tempfile.TemporaryDirectory() as tmp, sync_playwright() as playwright:
            root = Path(tmp)
            agent = Agent(demo_repository(root / "demo"), root / "state", voice=voice)
            with patch("pavilion.server.ParadeeOutput.configured") as configured:
                configured.return_value.synthesize.return_value = silent_wav(4)
                server = serve(agent, 0)
            threading.Thread(target=server.serve_forever, daemon=True).start()
            browser = playwright.chromium.launch(executable_path=os.environ.get("PAVILION_CHROMIUM"))
            try:
                page = browser.new_page()
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.add_init_script("""
                  window.tracks = [];
                  navigator.mediaDevices.getUserMedia = async () => {
                    const audio = new AudioContext({sampleRate: 16000});
                    const oscillator = audio.createOscillator();
                    const dest = audio.createMediaStreamDestination();
                    oscillator.connect(dest);
                    oscillator.start();
                    await audio.resume();
                    tracks.push(...dest.stream.getTracks());
                    return dest.stream;
                  };
                  const RealAudio = window.Audio;
                  window.Audio = function(url) {
                    return window.played = new RealAudio(url);
                  };
                """)
                page.goto(f"http://127.0.0.1:{server.server_port}")
                page.locator("#customize").click()
                page.locator("#go-audio").click()
                page.locator("#speech-language").select_option("ta")
                page.locator("#voice").select_option("paradee:af_heart")
                page.locator("#close-settings").click()
                page.locator("#prompt").fill("Start")
                page.locator("#dictate").click()
                expect(page.locator("#dictate")).to_have_text("Transcribe")
                page.keyboard.press("Escape")
                self.assertFalse(voice.calls)
                self.assertTrue(page.evaluate("tracks.every(t => t.readyState === 'ended')"))
                page.locator("#dictate").click()
                expect(page.locator("#dictate")).to_have_text("Transcribe")
                page.wait_for_timeout(1500)
                page.locator("#dictate").click()
                expect(page.locator("#speech-status")).to_have_text("Transcript added. Review it before sending.")
                expect(page.locator("#prompt")).to_have_value("Start\nசோதனை test")
                self.assertEqual(voice.calls[0][:2], ("ta", 16000))
                self.assertGreater(voice.calls[0][2], 2000)
                self.assertFalse(agent.store.list())
                # Provide a completed result without starting a model.
                page.evaluate("""() => {
                    document.querySelector('.result').hidden = false;
                    document.getElementById('run-actions').hidden = false;
                    document.getElementById('read-answer').disabled = false;
                    document.getElementById('answer').textContent = 'Read the result';
                }""")
                page.locator("#read-answer").click()
                for _ in range(100):
                    if page.evaluate("Boolean(window.played && !window.played.paused)"):
                        break
                    page.wait_for_timeout(50)
                else:
                    self.fail("Playback did not start")
                self.assertEqual(page.evaluate("tracks.length"), 2)
                page.keyboard.press("Escape")
                self.assertTrue(page.evaluate("played.paused"))
                page.locator("#customize").click()
                page.locator("#go-audio").click()
                page.locator("#interrupt-voice").check()
                page.locator("#close-settings").click()
                page.locator("#read-answer").click()
                expect(page.locator("#playback-status")).to_have_text("Stopped by microphone.")
                self.assertTrue(page.evaluate("played.paused && tracks.every(t => t.readyState === 'ended')"))
                self.assertEqual(len(voice.calls), 1)
                self.assertEqual(errors, [])
            finally:
                browser.close()
                server.shutdown()
                agent.shutdown()
                server.server_close()


