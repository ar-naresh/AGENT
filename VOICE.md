# Voice on Windows

The lowest-overhead setup uses an installed system voice for playback. Pavilion only lists voices the browser identifies as [local to the device](https://developer.mozilla.org/en-US/docs/Web/API/SpeechSynthesisVoice/localService). Use **Read result** on a completed run. Choose a Tamil system voice for Tamil output if the browser lists one.

**Stop voice**, **Esc**, starting a new recording, changing runs and leaving the tab interrupt playback. **Use mic to interrupt playback** is off by default. When selected, the next playback asks for mic permission. A local browser worklet detects sustained sound above a fixed threshold for about 160 ms and stops playback. Background noise and speaker echo can trigger this detector. Headphones help. This mode never stores or transcribes the microphone samples. There is no always-listening wake word.

## Dictation

- If Whisper is configured, select **Auto detect**, **English** or **Tamil**. Select **Record**, speak, then **Transcribe**. Each capture is limited to 45 seconds and converted to a mono 16 kHz WAV in the browser. The local server runs Whisper with two threads, writes temporary files, then removes them. The time limit for transcription is 70 seconds.
- Without Whisper, compatible browsers can use already installed on-device English or Tamil packs. The app requires [local availability](https://developer.mozilla.org/en-US/docs/Web/API/SpeechRecognition/available_static) and [local processing](https://developer.mozilla.org/en-US/docs/Web/API/SpeechRecognition/processLocally). It never requests a pack download or falls back to a cloud recognizer. In this mode, speech recognition may finish automatically after a pause. The controls stay hidden on unsupported devices.
- Use **Discard** or **Esc** to abandon dictation. Accepted transcripts are added to the draft. Review project names, numbers and mixed-language wording before starting a run. Pavilion never automatically submits the transcript. The resulting draft can be sent to a remote provider when you authorize and start the run.
- Cancelling a browser request does not kill a local process already running. Any late response is discarded. One local voice worker can run at a time.

For a first test use a trusted Windows build of [whisper.cpp](https://github.com/ggml-org/whisper.cpp) and the multilingual [ggml-tiny-q5_1.bin](https://huggingface.co/ggerganov/whisper.cpp/blob/main/ggml-tiny-q5_1.bin) file. The [model inventory](https://huggingface.co/ggerganov/whisper.cpp) lists this quantized model at 31 MiB. Avoid English-only files with `.en` for [Tamil](https://github.com/openai/whisper/blob/main/whisper/tokenizer.py). A small model can make mistakes on multilingual speech.

Example from the extracted app directory, with an existing Git project and previously installed binary and weights.

```powershell
python -m pavilion serve --repo "C:\Projects\Example" --voice-cli "C:\Speech\whisper-cli.exe" --voice-model "C:\Speech\ggml-tiny-q5_1.bin" --open
```

## Optional compact playback model

[Paradee 1.3](https://huggingface.co/sahilmahendrakar/Paradee-8M-v1.3) has an 8.5 MB quantized model for English, Hindi, French and Spanish speech output. This is a possible match for the advertised 9 MB model. It cannot transcribe speech or read Tamil. [Python runtime dependencies](https://github.com/sahilmahendrakar/paradee/blob/main/pyproject.toml) and the English dictionary add to the download and memory requirements. For the smallest installation, use the system voice.

To enable optional Paradee, use an isolated virtual environment and a local model directory. The following setup commands require internet access and install third-party software. Review [the upstream project](https://github.com/sahilmahendrakar/paradee) and use a trusted revision for reproducible installs.

```powershell
python -m venv .voice-env
$python = ".\.voice-env\Scripts\python.exe"
& $python -m pip install "git+https://github.com/sahilmahendrakar/paradee"
& $python -m spacy download en_core_web_sm
$env:PAVILION_PARADEE = Join-Path $HOME ".pavilion\voices\paradee-1.3"
& $python -c "import os; from huggingface_hub import snapshot_download; snapshot_download('sahilmahendrakar/Paradee-8M-v1.3', allow_patterns=['config.json','onnx/paradee_int8.onnx'], local_dir=os.environ['PAVILION_PARADEE'])"
& $python -m pavilion serve --repo "C:\Projects\Example" --open
```

Keep the same PowerShell session for launch or set the variable again. The server checks for the two files at startup. If both exist, choose a **Paradee** voice under a completed result. The Python package must be available in the same environment as the app. The isolated worker uses local paths, disables Hugging Face Hub network access and checks for the English dictionary before use. It reads up to the first 400 characters, limits output to 60 seconds and exits after each preview. Worker startup adds latency. The preview timeout is 25 seconds. System voices can read up to 4,000 characters. Playback stops after four minutes.

## Diagnostics and Windows speech setup

- In **Settings → Voice**, use **Test microphone & speech** to run an explicit, one-shot local diagnostic (no audio is recorded, saved, or transmitted). On Windows, it lists capture devices (`waveIn`), installed `System.Speech` recognizers and cultures, checks that the default microphone can be opened, and measures a brief 2.5-second live peak input level (`0–100`).
- If Windows has no matching recognizer for the requested language (for example, Tamil `ta` when only `en-US` is installed), PavilionAgent reports the exact installed recognizers instead of failing silently.
- If **Start listening** or **Dictate once** misses speech, the UI reports whether the microphone received no signal (`peak 0`), very low signal (`peak < 6`, e.g., muted mic or distant speaker loopback), or unclear speech.

## Verification

```powershell
python -m unittest discover -s tests -p test_voice.py -v
python -m unittest discover -s tests -p voice_smoke.py -v
```

The second command needs Playwright and Chromium. It drives the browser audio pipeline with a generated tone, simulated transcription and a silent WAV. It checks draft insertion, interruption and mic release. Neither suite loads trained weights, measures hardware audio nor establishes transcription quality.

For an additional hardware check, record a short English instruction, a Tamil instruction and a mixed-language instruction containing an exact filename and timestamp. Verify each draft before sending. Then play a completed result with headphones, enable microphone interruption and speak. Check that playback stops, the microphone indicator turns off, and no new draft or run appears.
