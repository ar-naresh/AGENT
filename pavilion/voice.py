"""Optional local Whisper input and Paradee output. Neither is downloaded here."""
from __future__ import annotations

from dataclasses import dataclass
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import wave


MAX_WAV = 1_450_000
LANGUAGES = {"auto", "en", "ta"}
PARADEE_VOICES = {
    "af_heart": "Heart · US English", "am_puck": "Puck · US English",
    "bf_isabella": "Isabella · UK English", "bm_fable": "Fable · UK English",
    "hf_alpha": "Alpha · Hindi", "hm_omega": "Omega · Hindi",
    "ff_siwis": "Siwis · French", "em_alex": "Alex · Spanish",
}
MAX_SPEECH_TEXT = 400
MAX_PLAYBACK = 60 * 24000 * 2


def _worker_environment() -> dict[str, str]:
    """Keep inherited provider credentials out of speech subprocesses."""
    allowed = {"SYSTEMROOT", "WINDIR", "PATH", "TEMP", "TMP", "TMPDIR", "USERPROFILE",
               "HOME", "LANG", "APPDATA", "LOCALAPPDATA", "PROGRAMFILES", "PROGRAMDATA"}
    return {key: value for key, value in os.environ.items() if key.upper() in allowed}


@dataclass(frozen=True)
class Transcriber:
    executable: Path
    model: Path

    def transcribe(self, audio: bytes, language: str) -> str:
        if language not in LANGUAGES:
            raise ValueError("Choose Auto, English or Tamil.")
        if not 44 <= len(audio) <= MAX_WAV:
            raise ValueError("Record up to 45 seconds of audio.")
        try:
            with wave.open(BytesIO(audio)) as sample:
                frames = sample.getnframes()
                if (
                    sample.getnchannels() != 1 or sample.getsampwidth() != 2 or sample.getframerate() != 16000
                    or not 1 <= frames <= 720000 or len(sample.readframes(frames)) != frames * 2
                ):
                    raise ValueError("Provide a mono, 16 kHz, 16-bit PCM WAV of up to 45 seconds.")
        except (wave.Error, EOFError, OSError):
            raise ValueError("The audio was not a readable WAV.") from None

        with tempfile.TemporaryDirectory(prefix="pavilion-voice-") as temporary:
            location = Path(temporary)
            source = location / "speech.wav"
            source.write_bytes(audio)
            result_path = location / "transcript"
            command = [
                str(self.executable), "-m", str(self.model), "-f", str(source),
                "-l", language, "-t", "2", "-otxt", "-of", str(result_path),
            ]
            try:
                subprocess.run(command, check=True, timeout=70, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                               env=_worker_environment(), creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                with result_path.with_suffix(".txt").open("r", encoding="utf-8") as transcript:
                    return transcript.read(12_000).strip()
            except subprocess.TimeoutExpired:
                raise ValueError("Local transcription timed out after 70 seconds. Try a shorter recording.") from None
            except (OSError, subprocess.SubprocessError, UnicodeError):
                raise ValueError("Transcription failed. Check your local whisper.cpp binary and model.") from None


@dataclass(frozen=True)
class ParadeeOutput:
    directory: Path

    @classmethod
    def configured(cls) -> ParadeeOutput | None:
        directory = os.environ.get("PAVILION_PARADEE")
        if not directory:
            return None
        location = Path(directory)
        if (location.is_absolute() and (location / "onnx" / "paradee_int8.onnx").is_file()
                and (location / "config.json").is_file()):
            return cls(location)
        return None

    def synthesize(self, text: str, voice: str) -> bytes:
        if not isinstance(voice, str) or voice not in PARADEE_VOICES:
            raise ValueError("Choose an available Paradee voice.")
        if not isinstance(text, str) or not text.strip() or len(text) > MAX_SPEECH_TEXT:
            raise ValueError(f"Choose 1 to {MAX_SPEECH_TEXT} characters to read.")
        # Audio and input text stay out of process listings. Discard the worker
        # after the short preview so the NLP runtime holds no RAM while idle.
        env = _worker_environment()
        env.update(HF_HUB_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1", PIP_NO_INDEX="1",
                   OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1")
        with tempfile.TemporaryDirectory(prefix="pavilion-playback-") as temporary:
            target = Path(temporary) / "preview.wav"
            try:
                subprocess.run(
                    [sys.executable, "-I", str(Path(__file__).resolve()), str(self.directory), str(target)],
                    input=json.dumps([voice, text]).encode(), env=env, cwd=temporary,
                    timeout=25, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                with target.open("rb") as stream:
                    data = stream.read(MAX_PLAYBACK + 45)
                if not 44 < len(data) <= MAX_PLAYBACK + 44 or data[:4] != b"RIFF":
                    raise ValueError("Playback exceeded the audio limit.")
                return data
            except subprocess.TimeoutExpired:
                raise ValueError("Local synthesis timed out. Choose a system voice.") from None
            except (OSError, subprocess.SubprocessError):
                raise ValueError("Check the local Paradee model and Python dependencies in VOICE.md.") from None


def _write_preview(directory: Path, target: Path, voice: str, text: str) -> None:
    # Avoid misaki's automatic dictionary download on first English use.
    if voice[0] in "ab":
        import spacy
        if not spacy.util.is_package("en_core_web_sm"):
            raise RuntimeError("English dictionary unavailable")
    from paradee import Paradee, SAMPLE_RATE
    model = Paradee(version="1.3", threads=1, model_path=str(directory / "onnx" / "paradee_int8.onnx"),
                    config_path=str(directory / "config.json"))
    audio = model(text, voice=voice)
    if SAMPLE_RATE != 24000 or audio.ndim != 1 or not 0 < len(audio) <= MAX_PLAYBACK // 2:
        raise ValueError("Audio is outside the playback limits.")
    with wave.open(str(target), "wb") as stream:
        stream.setparams((1, 2, SAMPLE_RATE, 0, "NONE", "not compressed"))
        stream.writeframes((audio.clip(-1, 1) * 32767).astype("<i2").tobytes())


if __name__ == "__main__":
    _write_preview(Path(sys.argv[1]), Path(sys.argv[2]), *json.load(sys.stdin.buffer))
