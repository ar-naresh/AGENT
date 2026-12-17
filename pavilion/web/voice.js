(() => {
  const button = byId("dictate");
  const micIcon = button.querySelector("svg");
  const discard = byId("cancel-recording");
  const status = byId("speech-status");
  const playback = byId("playback-status");
  const language = byId("speech-language");
  const prompt = byId("prompt");
  const voice = byId("voice");
  const monitor = byId("interrupt-voice");
  const synth = window.speechSynthesis;
  const hasCapture = Boolean(navigator.mediaDevices?.getUserMedia && window.AudioContext && window.AudioWorkletNode);
  const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
  let recording = null;
  let speaking = null;
  let whisper = false;

  function voices() {
    const selected = voice.value;
    // Keep real voice objects. A missing local voice must never select a remote default.
    const system = (synth?.getVoices() || []).filter(item => item.localService);
    voice.replaceChildren(...system.map(item => {
      const option = new Option(`${item.name} (${item.lang})`, item.voiceURI);
      option.localVoice = item;
      return option;
    }));
    for (const [name, label] of Object.entries(voiceInfo?.paradee || {})) {
      const option = new Option("Paradee · " + label, "paradee:" + name);
      option.paradee = name;
      voice.add(option);
    }
    if ([...voice.options].some(item => item.value === selected)) voice.value = selected;
    byId("voice-controls").hidden = !voice.options.length;
    byId("interrupt-label").hidden = !hasCapture;
  }

  async function diagnoseVoice() {
    const btn = byId("diagnose-voice");
    const out = byId("voice-diagnostic");
    if (!btn || !out) return;
    btn.disabled = true;
    out.textContent = "Checking local microphone and speech engines (no audio is saved or sent)…";
    const parts = [];
    try {
      if (navigator.mediaDevices?.enumerateDevices) {
        const devs = await navigator.mediaDevices.enumerateDevices();
        const inputs = devs.filter(d => d.kind === "audioinput");
        parts.push(`Browser audio inputs: ${inputs.length}`);
      }
      if (voiceInfo?.windowsVoice) {
        const lang = language?.value || "";
        const res = await api("/api/listen", { cmd: "diagnose", approved: true, language: lang });
        const langs = (res.recognizers || []).map(r => r.culture).join(", ");
        if (res.text) parts.push(res.text);
        if (langs) parts.push(`Windows recognizers: ${langs}`);
        if (res.devices?.length) parts.push(`Capture devices: ${res.devices.join(", ")}`);
      } else {
        parts.push(whisper ? "Local Whisper dictation configured." : "Check Windows or browser on-device speech settings.");
      }
      out.textContent = parts.join(" · ");
    } catch (error) {
      out.textContent = error.message;
    } finally {
      btn.disabled = false;
    }
  }

  async function configure(event) {
    voices();
    const diagBtn = byId("diagnose-voice");
    if (diagBtn) {
      diagBtn.hidden = !(voiceInfo?.windowsVoice || hasCapture);
      diagBtn.onclick = diagnoseVoice;
    }
    whisper = Boolean(voiceInfo.whisper && hasCapture);
    if (!whisper) {
      // Only offer language packs which are already installed. Never use a
      // recognizer unless the explicit local-only switch exists and works.
      if (!Recognition?.available || !("processLocally" in Recognition.prototype)) return;
      if (event?.type !== "click") {
        const discover = byId("discover-speech");
        discover.hidden = false;
        discover.onclick = configure;
        return;
      }
      byId("discover-speech").disabled = true;
      language.replaceChildren();
      for (const [lang, label] of [["en-IN", "English (India)"], ["en-US", "English (US)"], ["ta-IN", "Tamil"]]) {
        try {
          const available = await Recognition.available({ langs: [lang], processLocally: true });
          if (available === "available") language.add(new Option(label, lang));
        } catch { /* Unsupported pack or permissions policy. */ }
      }
      if (!language.options.length) {
        byId("discover-speech").textContent = "No installed speech packs found";
        return;
      }
      byId("discover-speech").hidden = true;
    }
    status.textContent = whisper ? "Local Whisper" : "On-device speech";
    byId("microphone").hidden = false;
  }

  function newSession() {
    return { controller: new AbortController() };
  }

  function releaseMic(session) {
    session.stream?.getTracks().forEach(track => track.stop());
    session.node?.disconnect();
    if (session.context?.state && session.context.state !== "closed") void session.context.close().catch(() => {});
    session.node = session.context = session.stream = null;
  }

  async function capture(session, interrupt) {
    const signal = session.controller.signal;
    const stream = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1, echoCancellation: true } });
    if (signal.aborted) {
      stream.getTracks().forEach(track => track.stop());
      signal.throwIfAborted();
    }
    session.stream = stream;
    const context = session.context = new AudioContext({ sampleRate: 16000 });
    if (context.sampleRate !== 16000) throw new Error("A 16 kHz microphone is required.");
    await context.audioWorklet.addModule("/audio-processor.js");
    signal.throwIfAborted();
    const node = session.node = new AudioWorkletNode(context, "pavilion-audio", { processorOptions: { interrupt } });
    const silence = context.createGain();
    silence.gain.value = 0;
    context.createMediaStreamSource(stream).connect(node).connect(silence).connect(context.destination);
    await context.resume();
    signal.throwIfAborted();
  }

  function stopSpeaking(message = "") {
    if (!speaking) return;
    const session = speaking;
    speaking = null;
    byId("stop-voice").hidden = true;
    byId("read-answer").hidden = false;
    clearTimeout(session.timer);
    session.controller.abort();
    releaseMic(session);
    if (session.utterance) synth.cancel();
    session.audio?.pause();
    if (session.url) URL.revokeObjectURL(session.url);
    playback.textContent = message;
    monitor.disabled = false;
  }

  async function read() {
    const selection = voice.selectedOptions[0];
    if (!selection || recording || byId("read-answer").disabled) return;
    stopSpeaking();
    const session = speaking = newSession();
    byId("stop-voice").hidden = false;
    byId("read-answer").hidden = true;
    const signal = session.controller.signal;
    monitor.disabled = true;
    const text = renderedRun?.answer || byId("answer").textContent;
    const hasTamil = /[\u0b80-\u0bff]/.test(text);
    const tamilSystemVoice = hasTamil ? [...voice.options].find(o => o.localVoice?.lang?.toLowerCase().startsWith("ta")) : null;
    const tamilParadee = (!selection.paradee && hasTamil && !tamilSystemVoice)
      ? ([...voice.options].find(o => o.paradee === "auto_ta_en") || [...voice.options].find(o => o.paradee === "ta_female"))
      : null;
    const activeSelection = tamilParadee || selection;
    const limit = activeSelection.paradee ? voiceInfo.limit : 4000;
    const excerpt = text.slice(0, limit);
    const end = () => {
      if (session === speaking) stopSpeaking(text.length > limit ? "Preview finished." : "");
    };
    const error = () => {
      if (session === speaking) stopSpeaking("Playback failed. Check the selected voice and microphone.");
    };
    try {
      if (activeSelection.paradee) {
        playback.textContent = "Preparing a local voice preview…";
        const response = await fetch("/api/speech", {
          method: "POST", signal,
          headers: { "X-Pavilion-Token": token, "Content-Type": "application/json" },
          body: JSON.stringify({ voice: activeSelection.paradee, text: excerpt }),
        });
        if (!response.ok) {
          const failure = await response.json();
          if (!signal.aborted) stopSpeaking(failure.error);
          return;
        }
        const sound = await response.blob();
        signal.throwIfAborted();
        session.url = URL.createObjectURL(sound);
        session.audio = new Audio(session.url);
        session.audio.onended = end;
        session.audio.onerror = error;
      }
      if (monitor.checked) {
        playback.textContent = "Opening the microphone for interruption…";
        await capture(session, true);
        session.node.port.onmessage = event => {
          if (event.data === "interrupt" && session === speaking) stopSpeaking("Stopped by microphone.");
        };
      }
      signal.throwIfAborted();
      session.timer = setTimeout(() => {
        if (session === speaking) stopSpeaking("Playback time limit reached.");
      }, 240000);
      playback.textContent = (text.length > limit ? `Reading first ${limit} characters.` : "Reading.") +
        (monitor.checked ? " Mic on." : "") + " Esc stops playback.";
      if (session.audio) await session.audio.play();
      else {
        const chosenVoice = tamilSystemVoice?.localVoice || activeSelection.localVoice;
        if (!chosenVoice?.localService) throw new Error();
        const speech = session.utterance = new SpeechSynthesisUtterance(excerpt);
        speech.voice = chosenVoice;
        speech.lang = chosenVoice.lang;
        speech.onend = end;
        speech.onerror = error;
        synth.speak(speech);
      }
    } catch { error(); }
  }

  function finish(session, message) {
    if (session !== recording) return;
    recording = null;
    session.controller.abort();
    clearTimeout(session.timer);
    releaseMic(session);
    session.recognition?.abort();
    button.disabled = language.disabled = false;
    discard.hidden = true;
    button.replaceChildren(micIcon.cloneNode(true));
    button.setAttribute("aria-label", "Dictate");
    status.textContent = message;
  }

  function addTranscript(session, transcript, detectedLang = "") {
    if (session !== recording) return;
    if (!transcript?.trim()) return finish(session, "No speech detected.");
    const value = [prompt.value.trimEnd(), transcript.trim()].filter(Boolean).join("\n");
    if (value.length > prompt.maxLength) return finish(session, "Transcript too long. Shorten the request first.");
    prompt.value = value;
    prompt.dispatchEvent(new Event("input", { bubbles: true }));
    prompt.focus();
    const langLabel = language.value === "auto" && detectedLang === "ta" ? " (Tamil)" :
      language.value === "auto" && detectedLang === "en" ? " (English)" : "";
    finish(session, `Transcript added${langLabel}. Review it before sending.`);
  }

  function wav({ buffer, frames }) {
    if (frames < 16000 / 6) throw new Error("Speak for a moment before stopping.");
    const view = new DataView(buffer);
    function tag(offset, value) {
      for (let i = 0; i < value.length; i++) view.setUint8(offset + i, value.charCodeAt(i));
    }
    tag(0, "RIFF"); tag(8, "WAVE"); tag(12, "fmt "); tag(36, "data");
    for (const [offset, value] of [[4, frames * 2 + 36], [16, 16], [24, 16000], [28, 32000], [40, frames * 2]]) {
      view.setUint32(offset, value, true);
    }
    for (const [offset, value] of [[20, 1], [22, 1], [32, 2], [34, 16]]) view.setUint16(offset, value, true);
    return new Uint8Array(buffer, 0, 44 + frames * 2);
  }

  async function transcribe(session) {
    if (session !== recording || session.ending) return;
    session.ending = true;
    clearTimeout(session.timer);
    button.disabled = true;
    status.textContent = "Transcribing on this computer…";
    if (session.recognition) {
      session.recognition.stop();
      session.timer = setTimeout(() => finish(session, "Speech recognition timed out."), 5000);
      return;
    }
    try {
      const audio = await new Promise((resolve, reject) => {
        session.timer = setTimeout(() => reject(new Error("Microphone did not respond.")), 2000);
        session.node.port.onmessage = event => resolve(event.data);
        session.node.port.postMessage("finish");
      });
      if (session !== recording) return;
      clearTimeout(session.timer);
      releaseMic(session);
      const response = await fetch("/api/voice?language=" + encodeURIComponent(language.value), {
        method: "POST", signal: session.controller.signal,
        headers: { "X-Pavilion-Token": token, "Content-Type": "audio/wav" },
        body: wav(audio),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.error);
      addTranscript(session, data.transcript, data.language || "");
    } catch (error) {
      finish(session, error.message);
    }
  }

  button.addEventListener("click", async () => {
    if (recording) return transcribe(recording);
    stopSpeaking();
    const session = recording = newSession();
    button.disabled = language.disabled = true;
    discard.hidden = false;
    status.textContent = "Opening the microphone…";
    try {
      if (whisper) await capture(session, false);
      else {
        const recognition = session.recognition = new Recognition();
        recognition.processLocally = true;
        if (recognition.processLocally !== true) throw new Error();
        recognition.lang = language.value;
        recognition.onresult = event => addTranscript(session, event.results[0][0].transcript);
        recognition.onerror = () => finish(session, "On-device speech unavailable. Check microphone permission and language pack.");
        recognition.onend = () => finish(session, "No speech detected.");
        recognition.start();
      }
      if (session !== recording) return;
      session.timer = setTimeout(() => void transcribe(session), 45000);
      button.disabled = false;
      button.textContent = "Transcribe";
      button.setAttribute("aria-label", "Transcribe");
      status.textContent = "Recording locally · Esc discards";
    } catch {
      finish(session, "Microphone unavailable. Check permission and audio support.");
    }
  });

  function cancel() {
    stopSpeaking();
    if (recording) finish(recording, "Recording discarded.");
  }
  byId("read-answer").addEventListener("click", read);
  byId("stop-voice").addEventListener("click", () => stopSpeaking());
  discard.addEventListener("click", cancel);
  byId("composer").addEventListener("submit", cancel);
  for (const id of ["new-run", "history", "follow-up", "jobs-list"]) byId(id).addEventListener("click", cancel);
  document.addEventListener("keydown", event => { if (event.key === "Escape") cancel(); });
  document.addEventListener("visibilitychange", () => { if (document.hidden) cancel(); });
  window.addEventListener("pagehide", cancel);
  synth?.addEventListener("voiceschanged", voices);
  document.addEventListener("pavilion-voice-ready", configure);
  if (voiceInfo) void configure();
})();
