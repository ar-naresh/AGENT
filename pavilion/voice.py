"""Optional local Whisper input and Paradee ONNX output (English, Tamil, and mixed)."""
from __future__ import annotations

from dataclasses import dataclass
from io import BytesIO
import json
import os
from pathlib import Path
import re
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
TAMIL_VOICES = {
    "ta_female": "Tamil · Female (Paradee 9MB)",
    "ta_male": "Tamil · Male (Paradee 9MB)",
}
AUTO_TA_EN_VOICE = {"auto_ta_en": "Auto · Tamil & English (Paradee 9MB)"}
ALL_PARADEE_VOICES = {**AUTO_TA_EN_VOICE, **TAMIL_VOICES, **PARADEE_VOICES}
TAMIL_RE = re.compile(r"[\u0b80-\u0bff]")
TAMIL_SEGMENT_RE = re.compile(r"([\u0b80-\u0bff]+(?:[\s\d,.!?—…:;'\")(/-]+[\u0b80-\u0bff]+)*)")
PUNCT_SPLIT_RE = re.compile(r"([,.!?—…:;]+)")
MAX_SPEECH_TEXT = 400
MAX_PLAYBACK = 60 * 24000 * 2


def _worker_environment() -> dict[str, str]:
    """Keep inherited provider credentials out of speech subprocesses."""
    allowed = {"SYSTEMROOT", "WINDIR", "PATH", "TEMP", "TMP", "TMPDIR", "USERPROFILE",
               "HOME", "LANG", "APPDATA", "LOCALAPPDATA", "PROGRAMFILES", "PROGRAMDATA"}
    return {key: value for key, value in os.environ.items() if key.upper() in allowed}


def _validate_wav(audio: bytes) -> None:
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


def _script_language(text: str, requested: str) -> str:
    if requested in ("en", "ta"):
        return requested
    return "ta" if TAMIL_RE.search(text or "") else "en"


@dataclass(frozen=True)
class Transcriber:
    executable: Path
    model: Path

    def transcribe(self, audio: bytes, language: str) -> str:
        if language not in LANGUAGES:
            raise ValueError("Choose Auto, English or Tamil.")
        _validate_wav(audio)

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

    def transcribe_info(self, audio: bytes, language: str) -> dict[str, str]:
        text = self.transcribe(audio, language)
        return {"transcript": text, "language": _script_language(text, language)}


@dataclass(frozen=True)
class LocalWhisperTranscriber:
    """Offline multilingual Whisper STT via ONNX Runtime or local transformers directory."""

    directory: Path

    @classmethod
    def _is_valid_dir(cls, candidate: Path) -> bool:
        if (candidate / "onnx" / "encoder_model_int8.onnx").is_file() and (
            candidate / "onnx" / "decoder_model_merged_int8.onnx"
        ).is_file() and (candidate / "tokenizer.json").is_file():
            return True
        return (candidate / "config.json").is_file() and (
            (candidate / "model.safetensors").is_file() or (candidate / "pytorch_model.bin").is_file()
        )

    @classmethod
    def configured(cls) -> LocalWhisperTranscriber | None:
        raw = os.environ.get("PAVILION_WHISPER")
        if raw is not None:
            if not raw:
                return None
            candidate = Path(raw)
            return cls(candidate) if candidate.is_absolute() and cls._is_valid_dir(candidate) else None
        for name in ("whisper-tiny-onnx", "whisper-tiny"):
            candidate = Path.home() / ".pavilion" / "voices" / name
            if cls._is_valid_dir(candidate):
                return cls(candidate)
        return None

    def transcribe(self, audio: bytes, language: str) -> str:
        return self.transcribe_info(audio, language)["transcript"]

    def transcribe_info(self, audio: bytes, language: str) -> dict[str, str]:
        if language not in LANGUAGES:
            raise ValueError("Choose Auto, English or Tamil.")
        _validate_wav(audio)
        env = _worker_environment()
        env.update(
            HF_HUB_OFFLINE="1",
            TRANSFORMERS_OFFLINE="1",
            HF_HUB_DISABLE_TELEMETRY="1",
            PIP_NO_INDEX="1",
            PYTHONUTF8="1",
            OMP_NUM_THREADS="2",
        )
        with tempfile.TemporaryDirectory(prefix="pavilion-whisper-", ignore_cleanup_errors=True) as temporary:
            source = Path(temporary) / "speech.wav"
            source.write_bytes(audio)
            try:
                proc = subprocess.run(
                    [sys.executable, "-I", str(Path(__file__).resolve()), "--transcribe", str(self.directory), str(source), language],
                    capture_output=True, text=True, encoding="utf-8", errors="replace",
                    env=env, cwd=temporary, timeout=70,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
            except subprocess.TimeoutExpired:
                raise ValueError("Local transcription timed out after 70 seconds. Try a shorter recording.") from None
            except OSError:
                raise ValueError("Local Whisper runtime unavailable.") from None
            if proc.returncode != 0:
                raise ValueError("Local Whisper transcription failed. Check local transformers and model files.")
            for line in reversed(proc.stdout.splitlines()):
                try:
                    data = json.loads(line)
                except ValueError:
                    continue
                if isinstance(data, dict) and "transcript" in data:
                    text = str(data["transcript"]).strip()
                    detected = data.get("language") or _script_language(text, language)
                    if language in ("en", "ta"):
                        detected = language
                    return {"transcript": text, "language": detected}
            raise ValueError("Local Whisper returned no transcript.")


def _has_paradee_en(location: Path) -> bool:
    return (
        location.is_absolute()
        and (location / "onnx" / "paradee_int8.onnx").is_file()
        and (location / "config.json").is_file()
    )


def _has_paradee_ta(location: Path) -> bool:
    return (
        location.is_absolute()
        and (location / "vocab.json").is_file()
        and (
            (location / "paradee_tamil_mv_int8.onnx").is_file()
            or (location / "paradee_int8.onnx").is_file()
        )
    )


@dataclass(frozen=True)
class ParadeeOutput:
    directory: Path | None = None
    tamil_directory: Path | None = None

    @classmethod
    def configured(cls) -> ParadeeOutput | None:
        env_en = os.environ.get("PAVILION_PARADEE")
        env_ta = os.environ.get("PAVILION_PARADEE_TAMIL")
        if env_en is not None or env_ta is not None:
            en_dir = Path(env_en) if env_en and _has_paradee_en(Path(env_en)) else None
            ta_dir = Path(env_ta) if env_ta and _has_paradee_ta(Path(env_ta)) else None
        else:
            default_en = Path.home() / ".pavilion" / "voices" / "paradee-1.3"
            default_ta = Path.home() / ".pavilion" / "voices" / "paradee-tamil"
            en_dir = default_en if _has_paradee_en(default_en) else None
            ta_dir = default_ta if _has_paradee_ta(default_ta) else None
        if en_dir or ta_dir:
            return cls(en_dir, ta_dir)
        return None

    def available_voices(self) -> dict[str, str]:
        voices: dict[str, str] = {}
        if self.directory and self.tamil_directory:
            voices.update(AUTO_TA_EN_VOICE)
        if self.tamil_directory:
            voices.update(TAMIL_VOICES)
        if self.directory:
            voices.update(PARADEE_VOICES)
        return voices

    def synthesize(self, text: str, voice: str) -> bytes:
        if not isinstance(voice, str):
            raise ValueError("Choose an available Paradee voice.")
        valid = self.available_voices() or PARADEE_VOICES
        if voice not in ALL_PARADEE_VOICES or (
            (self.directory or self.tamil_directory) and voice not in valid and self.directory != Path.cwd()
        ):
            if voice not in PARADEE_VOICES and voice not in valid:
                raise ValueError("Choose an available Paradee voice.")
        if not isinstance(text, str) or not text.strip() or len(text) > MAX_SPEECH_TEXT:
            raise ValueError(f"Choose 1 to {MAX_SPEECH_TEXT} characters to read.")
        if voice in TAMIL_VOICES and not self.tamil_directory:
            raise ValueError("Tamil Paradee model is not configured.")
        if voice == "auto_ta_en" and not (self.directory or self.tamil_directory):
            raise ValueError("No Paradee model is configured.")
        # Audio and input text stay out of process listings. Discard the worker
        # after the short preview so the NLP runtime holds no RAM while idle.
        env = _worker_environment()
        env.update(
            HF_HUB_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1", PIP_NO_INDEX="1",
            OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1",
        )
        if self.tamil_directory:
            env["PAVILION_PARADEE_TAMIL"] = str(self.tamil_directory)
        anchor = str(self.directory or self.tamil_directory)
        with tempfile.TemporaryDirectory(prefix="pavilion-playback-") as temporary:
            target = Path(temporary) / "preview.wav"
            try:
                subprocess.run(
                    [sys.executable, "-I", str(Path(__file__).resolve()), anchor, str(target)],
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


def _espeak_phonemizer():
    """Load bundled espeak-ng shared library via ctypes without GPL Python imports."""
    import ctypes
    import espeakng_loader

    lib = ctypes.CDLL(espeakng_loader.get_library_path())
    lib.espeak_Initialize.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_char_p, ctypes.c_int]
    lib.espeak_Initialize.restype = ctypes.c_int
    lib.espeak_SetVoiceByName.argtypes = [ctypes.c_char_p]
    lib.espeak_SetVoiceByName.restype = ctypes.c_int
    lib.espeak_TextToPhonemes.argtypes = [ctypes.POINTER(ctypes.c_void_p), ctypes.c_int, ctypes.c_int]
    lib.espeak_TextToPhonemes.restype = ctypes.c_char_p
    rc = lib.espeak_Initialize(2, 0, espeakng_loader.get_data_path().encode("utf-8"), 0)
    if rc <= 0:
        raise RuntimeError("espeak-ng initialization failed")

    def to_ipa(text: str, lang: str) -> str:
        lib.espeak_SetVoiceByName(lang.encode("utf-8"))
        parts = []
        for piece in PUNCT_SPLIT_RE.split(text):
            if not piece:
                continue
            if PUNCT_SPLIT_RE.fullmatch(piece):
                parts.append(piece + " ")
                continue
            clean = piece.strip()
            if not clean:
                continue
            buf = ctypes.create_string_buffer(clean.encode("utf-8"))
            ptr = ctypes.c_void_p(ctypes.addressof(buf))
            chunks = []
            while ptr.value:
                ph = lib.espeak_TextToPhonemes(ctypes.byref(ptr), 1, 2)
                if ph:
                    chunks.append(ph.decode("utf-8", "replace"))
            parts.append(" ".join(chunks))
        joined = re.sub(r"\s+", " ", "".join(parts)).strip()
        if lang == "ta":
            joined = joined.replace("\u026d", "l").replace("\u0289", "u")
        return joined

    return to_ipa


def _onnx_synth_segment(session, vocab: dict[str, int], ipa: str, voice_idx: int):
    import numpy as np

    tokens = [vocab[c] for c in ipa if c in vocab]
    if not tokens:
        return np.zeros(0, dtype=np.float32)
    chunks = []
    for offset in range(0, len(tokens), 380):
        piece = tokens[offset:offset + 380]
        ids = np.array([[0, *piece, 0]], dtype=np.int64)
        inputs = {"input_ids": ids, "speed": np.array([1.0], np.float32)}
        if any(inp.name == "voice" for inp in session.get_inputs()):
            inputs["voice"] = np.array([voice_idx], np.int64)
        wav = session.run(None, inputs)[0].reshape(-1).astype(np.float32)
        chunks.append(wav)
    return np.concatenate(chunks) if len(chunks) > 1 else chunks[0]


def _write_preview_onnx(en_dir: Path, ta_dir: Path | None, target: Path, voice: str, text: str) -> None:
    import numpy as np
    import onnxruntime as ort

    to_ipa = _espeak_phonemizer()
    en_model = en_dir / "onnx" / "paradee_int8.onnx"
    en_cfg = en_dir / "config.json"
    en_session = None
    en_vocab = None
    en_voices = []
    if en_model.is_file() and en_cfg.is_file():
        cfg = json.loads(en_cfg.read_text(encoding="utf-8"))
        en_vocab = cfg["vocab"]
        en_voices = cfg.get("voices", list(PARADEE_VOICES))
        en_session = ort.InferenceSession(str(en_model), providers=["CPUExecutionProvider"])

    ta_session = None
    ta_vocab = None
    if ta_dir is not None:
        ta_model = ta_dir / "paradee_tamil_mv_int8.onnx"
        if not ta_model.is_file():
            ta_model = ta_dir / "paradee_int8.onnx"
        ta_vocab_file = ta_dir / "vocab.json"
        if ta_model.is_file() and ta_vocab_file.is_file():
            ta_vocab = json.loads(ta_vocab_file.read_text(encoding="utf-8"))
            ta_session = ort.InferenceSession(str(ta_model), providers=["CPUExecutionProvider"])

    lang_for_voice = {
        "af_heart": "en-us", "am_puck": "en-us", "bf_isabella": "en-gb", "bm_fable": "en-gb",
        "hf_alpha": "hi", "hm_omega": "hi", "ff_siwis": "fr-fr", "em_alex": "es",
    }

    pieces = []
    if voice == "auto_ta_en":
        gap = np.zeros(1800, dtype=np.float32)  # 75ms pause @ 24kHz
        for seg in TAMIL_SEGMENT_RE.split(text):
            if not seg or not seg.strip():
                continue
            if TAMIL_RE.search(seg) and ta_session is not None:
                clean = seg.replace("%", " சதவீதம் ")
                ipa = to_ipa(clean, "ta")
                wav = _onnx_synth_segment(ta_session, ta_vocab, ipa, 0)
            elif en_session is not None:
                ipa = to_ipa(seg, "en-us")
                wav = _onnx_synth_segment(en_session, en_vocab, ipa, 0)
            elif ta_session is not None:
                ipa = to_ipa(seg, "en-us")
                wav = _onnx_synth_segment(ta_session, ta_vocab, ipa, 0)
            else:
                raise RuntimeError("No ONNX Paradee session available")
            if wav.size:
                if pieces:
                    pieces.append(gap)
                pieces.append(wav)
    elif voice in TAMIL_VOICES:
        if ta_session is None:
            raise RuntimeError("Tamil Paradee ONNX model unavailable")
        idx = 1 if voice == "ta_male" else 0
        ipa = to_ipa(text.replace("%", " சதவீதம் "), "ta")
        pieces.append(_onnx_synth_segment(ta_session, ta_vocab, ipa, idx))
    else:
        if en_session is None:
            raise RuntimeError("English Paradee ONNX model unavailable")
        idx = en_voices.index(voice) if voice in en_voices else 0
        ipa = to_ipa(text, lang_for_voice.get(voice, "en-us"))
        pieces.append(_onnx_synth_segment(en_session, en_vocab, ipa, idx))

    if not pieces:
        raise ValueError("No speakable audio produced.")
    audio = np.concatenate(pieces) if len(pieces) > 1 else pieces[0]
    if audio.ndim != 1 or not 0 < len(audio) <= MAX_PLAYBACK // 2:
        raise ValueError("Audio is outside the playback limits.")
    with wave.open(str(target), "wb") as stream:
        stream.setparams((1, 2, 24000, 0, "NONE", "not compressed"))
        stream.writeframes((audio.clip(-1, 1) * 32767).astype("<i2").tobytes())


def _write_preview(directory: Path, target: Path, voice: str, text: str) -> None:
    raw_ta = os.environ.get("PAVILION_PARADEE_TAMIL")
    ta_dir = Path(raw_ta) if raw_ta else (directory if _has_paradee_ta(directory) else None)
    try:
        import onnxruntime  # noqa: F401
        import espeakng_loader  # noqa: F401
        _write_preview_onnx(directory, ta_dir, target, voice, text)
        return
    except ImportError:
        pass
    # Legacy fallback for standalone paradee package installations.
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


def _slaney_mel_filterbank(sr: int = 16000, n_fft: int = 400, n_mels: int = 80, fmin: float = 0.0, fmax: float = 8000.0):
    import numpy as np

    def hz_to_mel(f):
        f = np.asarray(f, dtype=np.float64)
        logstep = np.log(6.4) / 27.0
        return np.where(f >= 1000.0, 15.0 + np.log(np.maximum(f, 1e-12) / 1000.0) / logstep, 3.0 * f / 200.0)

    def mel_to_hz(m):
        m = np.asarray(m, dtype=np.float64)
        logstep = np.log(6.4) / 27.0
        return np.where(m >= 15.0, 1000.0 * np.exp(logstep * (m - 15.0)), 200.0 * m / 3.0)

    fftfreqs = np.linspace(0, sr / 2.0, n_fft // 2 + 1)
    fpts = mel_to_hz(np.linspace(hz_to_mel(fmin), hz_to_mel(fmax), n_mels + 2))
    fdiff = np.diff(fpts)
    ramps = fpts[:, None] - fftfreqs[None, :]
    weights = np.zeros((n_mels, n_fft // 2 + 1), dtype=np.float32)
    for i in range(n_mels):
        weights[i] = np.maximum(0.0, np.minimum(-ramps[i] / fdiff[i], ramps[i + 2] / fdiff[i + 1])) * (2.0 / (fpts[i + 2] - fpts[i]))
    return weights


def _transcribe_onnx(model_dir: Path, pcm, language: str) -> tuple[str, str]:
    import numpy as np
    import onnxruntime as ort
    from tokenizers import Tokenizer

    gen = json.loads((model_dir / "generation_config.json").read_text(encoding="utf-8"))
    tok = Tokenizer.from_file(str(model_dir / "tokenizer.json"))
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = 2
    enc = ort.InferenceSession(str(model_dir / "onnx" / "encoder_model_int8.onnx"), sess_options=opts, providers=["CPUExecutionProvider"])
    dec = ort.InferenceSession(str(model_dir / "onnx" / "decoder_model_merged_int8.onnx"), sess_options=opts, providers=["CPUExecutionProvider"])

    n = 480000
    audio = pcm[:n] if len(pcm) >= n else np.pad(pcm, (0, n - len(pcm)))
    win = np.hanning(401)[:-1].astype(np.float32)
    padded = np.pad(audio, 200, mode="reflect")
    frames = np.lib.stride_tricks.sliding_window_view(padded, 400)[::160][:3000]
    mag = (np.abs(np.fft.rfft(frames * win, axis=1)) ** 2).T
    log_spec = np.log10(np.maximum(_slaney_mel_filterbank() @ mag, 1e-10))
    log_spec = np.maximum(log_spec, log_spec.max() - 8.0)
    feats = ((log_spec + 4.0) / 4.0).astype(np.float32)[None, :, :]

    enc_out = enc.run(None, {"input_features": feats})[0]
    sot, eos = gen["decoder_start_token_id"], gen["eos_token_id"]
    task_id, no_ts = gen["task_to_id"]["transcribe"], gen["no_timestamps_token_id"]
    suppress = np.array(gen.get("suppress_tokens", []), dtype=np.int64)
    lang_map = gen["lang_to_id"]
    past = {}
    for layer in range(4):
        for kind in ("decoder", "encoder"):
            seq = 0 if kind == "decoder" else 1500
            past[f"past_key_values.{layer}.{kind}.key"] = np.zeros((1, 6, seq, 64), dtype=np.float32)
            past[f"past_key_values.{layer}.{kind}.value"] = np.zeros((1, 6, seq, 64), dtype=np.float32)

    if language in ("en", "ta"):
        lang_tok = lang_map[f"<|{language}|>"]
        detected = language
    else:
        out = dec.run(None, {
            "input_ids": np.array([[sot]], dtype=np.int64),
            "encoder_hidden_states": enc_out,
            **past,
            "use_cache_branch": np.array([False], dtype=bool),
        })
        logits = out[0][0, -1]
        allowed = [lang_map["<|en|>"], lang_map["<|ta|>"]]
        lang_tok = allowed[int(np.argmax(logits[allowed]))]
        detected = "ta" if lang_tok == lang_map["<|ta|>"] else "en"

    out = dec.run(None, {
        "input_ids": np.array([[sot, lang_tok, task_id, no_ts]], dtype=np.int64),
        "encoder_hidden_states": enc_out,
        **past,
        "use_cache_branch": np.array([False], dtype=bool),
    })
    logits = out[0][0, -1]
    present = out[1:]
    tokens = []
    for step in range(96):
        logits[suppress] = -np.inf
        if step == 0:
            for bt in gen.get("begin_suppress_tokens", []):
                logits[bt] = -np.inf
        nxt = int(np.argmax(logits))
        if nxt == eos:
            break
        tokens.append(nxt)
        if len(tokens) >= 6 and tokens[-3:] == tokens[-6:-3]:
            tokens = tokens[:-3]
            break
        feed = {
            "input_ids": np.array([[nxt]], dtype=np.int64),
            "encoder_hidden_states": enc_out,
            "use_cache_branch": np.array([True], dtype=bool),
        }
        idx = 0
        for layer in range(4):
            for kind in ("decoder", "encoder"):
                feed[f"past_key_values.{layer}.{kind}.key"] = present[idx]
                feed[f"past_key_values.{layer}.{kind}.value"] = present[idx + 1]
                idx += 2
        out = dec.run(None, feed)
        logits = out[0][0, -1]
        updated = []
        idx = 0
        for layer in range(4):
            updated.extend([out[1 + idx], out[1 + idx + 1], present[idx + 2], present[idx + 3]])
            idx += 4
        present = updated
    return tok.decode(tokens, skip_special_tokens=True).strip(), detected


def _transcribe_local(model_dir: Path, wav_path: Path, language: str) -> None:
    import numpy as np

    with wave.open(str(wav_path), "rb") as stream:
        frames = stream.getnframes()
        pcm = np.frombuffer(stream.readframes(frames), dtype="<i2").astype(np.float32) / 32768.0
    if (model_dir / "onnx" / "encoder_model_int8.onnx").is_file():
        text, detected = _transcribe_onnx(model_dir, pcm, language)
        print(json.dumps({"transcript": text, "language": detected}, ensure_ascii=True), flush=True)
        return
    import torch
    from transformers import WhisperForConditionalGeneration, WhisperProcessor

    processor = WhisperProcessor.from_pretrained(str(model_dir), local_files_only=True)
    model = WhisperForConditionalGeneration.from_pretrained(str(model_dir), local_files_only=True)
    with torch.inference_mode():
        feats = processor(pcm, sampling_rate=16000, return_tensors="pt").input_features
        kwargs = {"task": "transcribe", "max_new_tokens": 96, "num_beams": 1}
        if language == "en":
            kwargs["language"] = "english"
        elif language == "ta":
            kwargs["language"] = "tamil"
        generated = model.generate(feats, **kwargs)
    text = processor.batch_decode(generated, skip_special_tokens=True, clean_up_tokenization_spaces=False)[0].strip()
    print(json.dumps({"transcript": text}, ensure_ascii=True), flush=True)


if __name__ == "__main__":
    if len(sys.argv) == 5 and sys.argv[1] == "--transcribe":
        _transcribe_local(Path(sys.argv[2]), Path(sys.argv[3]), sys.argv[4])
    else:
        _write_preview(Path(sys.argv[1]), Path(sys.argv[2]), *json.load(sys.stdin.buffer))
