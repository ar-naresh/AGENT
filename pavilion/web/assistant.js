(() => {
  const el=byId, dock=el("assistant-dock"), hands=el("handsfree"), listen=el("listen-toggle");
  let owner="", generation=0, timer, watchTimer, lastFrame="", spoken="", pending="", approved="";
  // OpenDex voice-timing.ts adapted to measure transitions without logging transcripts.
  let lastTs=null;
  function state(label, hint) {
    const now=performance.now();
    dock.dataset.elapsed=lastTs===null ? "" : String(Math.round(now-lastTs));
    lastTs=now;
    el("assistant-state").textContent=label;
    el("assistant-hint").textContent=hint;
  }
  const identity=()=>JSON.stringify([provider.value,el("active-connection").value,el("model").value,project?.path]);
  function reset() { hands.checked=false; approved=""; pending=spoken=""; }
  hands.onchange=()=>{ approved=hands.checked ? identity() : ""; };
  for (const id of ["mode","provider","model","active-connection","model-list","new-run","history","project-trigger"]) {
    el(id).addEventListener(["history","new-run","project-trigger"].includes(id)?"click":"change",reset);
  }
  const persona=el("persona");
  try { persona.value=localStorage.getItem("pavilion.style") || "demon"; } catch {}
  persona.onchange=()=>{try{localStorage.setItem("pavilion.style",persona.value);}catch{}};
  async function stop(message="Microphone off.") {
    generation++;
    clearTimeout(timer);
    const previous=owner;
    owner="";
    reset();
    dock.classList.remove("listening");
    el("dictate-now").disabled=false;
    listen.textContent="Start listening";
    listen.disabled=false;
    el("stop-voice").click();
    state("Ready",message);
    if (previous) {
      try {await api("/api/listen",{cmd:"stop",owner:previous});} catch {}
    }
  }
  function show(on) {
    dock.hidden=!on;
    el("assistant-toggle").setAttribute("aria-expanded",String(on));
    if (!on) {
      void stop();
      if (!el("screen-stop").disabled) el("screen-stop").click();
    }
  }
  el("assistant-toggle").onclick=()=>show(dock.hidden);
  el("assistant-close").onclick=()=>show(false);
  el("see-toggle").onclick=()=>openSettings("screen-share");
  el("guide-now").onclick=()=>{
    el("screen-clear").click();
    el("screen-frame").click();
    el("cloud-allowed").checked=false;
    if(!screenFrame){state("No frame","Wait for the shared window to load.");return;}
    if(!promptField.value.trim()) promptField.value="Guide me through the next step on this screen.";
    promptField.focus();
    state("Frame ready","Review the image source and your prompt before sending.");
  };
  document.addEventListener("keydown", e=>{ if(e.key==="Escape" && owner) void stop(); });
  window.addEventListener("pagehide",()=>{void stop();});
  function handle(event) {
    if (event.kind==="ready") state("Listening","Say “Hey Demon” or “Hey Jarvis”, pause, then speak. “Demon stop” interrupts.");
    if (event.kind==="miss") state("Listening",event.text || "No clear words heard. Say “Hey Demon” or “Hey Jarvis”, pause, then speak.");
    if (event.kind==="error") { void stop(event.text || "Windows voice unavailable."); return; }
    if (event.kind==="wake" || event.kind==="interrupt") {
      el("stop-voice").click();
      if(event.kind==="interrupt") {
        pending="";
        if(!el("workflow-stop").disabled) el("workflow-stop").click();
      }
      state(event.kind==="wake"?"Listening now":"Paused",event.kind==="wake"?"Speak your request.":"Playback interrupted. Say “Hey Demon” or “Hey Jarvis” to continue.");
    }
    if(event.kind!=="transcript" || !event.text?.trim()) return;
    if (promptField.value.trim() || sending || active.has(currentStatus)) {
      state("Busy","Your draft was kept. Repeat when ready."); return;
    }
    const text=event.text.trim();
    if (/^(stop listening|go to sleep)[.!]?$/i.test(text)) { void stop(); return; }
    if(/^desktop workflow /i.test(text) && !el("desktop-form").hidden){
      const steps=text.slice(17).replace(/[.]$/,"").split(/\s+then\s+/i);
      const script=el("workflow-script");
      if(!script.disabled && !script.value.trim()){
        script.value=steps.map(line=>line.replace(/^[A-Za-z-]+/,word=>word.toLowerCase())).join("\n");
        script.dispatchEvent(new Event("input"));
        el("workflow").open=true;
        openSettings("desktop-bind");
        state("Review workflow","Bind your window and check every step.");
      }else state("Existing workflow","Review or clear it first.");
      return;
    }
    promptField.value=text;
    promptField.dispatchEvent(new Event("input",{bubbles:true}));
    const launch=/^open (notepad|calculator|paint)[.!]?$/i.exec(text);
    if (launch && !el("desktop-form").hidden) {
      el("desktop-app").value=launch[1][0].toUpperCase()+launch[1].slice(1).toLowerCase();
      openSettings("desktop-bind");
      state("Review app","Choose Open selected app to launch.");
      return;
    }
    if (!hands.checked || approved!==identity() || !["chat","auto"].includes(mode.value) || !provider.value ||
        provider.value==="demo" || screenFrame || el("use-memory").checked || chosenParent ||
        el("start").disabled || document.hidden || document.querySelector("dialog[open]")) {
      state("Draft ready","Review your words before sending."); return;
    }
    spoken=text;
    state("Thinking","Waiting for your selected model.");
    el("cloud-allowed").checked=true;
    el("composer").requestSubmit();
    el("cloud-allowed").checked=false;
  }
  async function poll(epoch,once) {
    if(epoch!==generation || !owner) return;
    try {
      const reply=await api("/api/listen",{cmd:"poll",owner});
      if(epoch!==generation) return;
      for(const event of reply.events) {
        if(epoch!==generation) return;
        if(once && event.kind==="dictating") state("Speak now","Dictating locally for one turn.");
        if(once && ["miss","transcript","error"].includes(event.kind)){
          hands.checked=false;
          if(event.kind==="error") { await stop(event.text || "Windows voice unavailable."); return; }
          handle(event);
          await stop(event.kind==="miss"?(event.text || "No clear words. Check the default microphone."):"Check your draft. Microphone off.");
          return;
        }
        if(!once) handle(event);
      }
      if(epoch===generation) timer=setTimeout(()=>poll(epoch,once),document.hidden?4000:650);
    } catch(e) { if(epoch===generation) await stop(e.message); }
  }
  el("dictate-now").onclick=()=>startListening(true);
  listen.onclick=()=>startListening(false);
  async function startListening(once){
    if(owner) return stop();
    el('dictate-now').disabled=true;
    const epoch=++generation;
    listen.disabled=true;
    state("Starting","Opening the Windows microphone locally…");
    try {
      const reply=await api("/api/listen",{cmd:"start",approved:true,dictate:once});
      if (epoch!==generation) { await api("/api/listen",{cmd:"stop",owner:reply.owner});return; }
      owner=reply.owner;
      dock.classList.add("listening");
      listen.textContent="Stop listening";
      listen.disabled=false;
      void poll(epoch,once);
    } catch(e) { if(epoch===generation) await stop(e.message); }
  };
  // Opensky app/codex.js frameHash adapted to a small browser-local preview.
  async function frameHash(url) {
    if (!/^data:image\/(jpeg|png|webp);base64,[A-Za-z0-9+/]+={0,2}$/.test(url)) return "";
    const bytes=await crypto.subtle.digest("SHA-256",new TextEncoder().encode(url));
    return Array.from(new Uint8Array(bytes)).join(".");
  }
  let watchId=0;
  window.assistantSession={
    sent(id,draft){ if(draft===spoken && owner) pending=id; spoken=""; },
    render(run){
      if(!pending || run?.id!==pending || active.has(run.status)) return;
      pending="";
      if(run.status==="completed" && hands.checked && approved===identity() && owner && !document.hidden) {
        if(el("voice").selectedOptions.length) el("read-answer").click();
        state("Listening","Say “Demon stop” or “Jarvis stop” to interrupt.");
      } else state("Review","Check the latest response.");
    },
    watch(video){
      const epoch=++watchId;
      clearInterval(watchTimer);
      lastFrame="";
      const label=el("live-changes");
      label.hidden=!video;
      el("guide-now").hidden=!video;
      if (!video) return;
      label.textContent="Sharing locally · No frames sent automatically";
      const canvas=document.createElement("canvas");
      canvas.width=64;canvas.height=36;
      const ctx=canvas.getContext("2d",{willReadFrequently:true});
      watchTimer=setInterval(async()=>{
        if (document.hidden || video.readyState<2 || !video.videoWidth) return;
        ctx.drawImage(video,0,0,64,36);
        const hash=await frameHash(canvas.toDataURL("image/jpeg",.4));
        if(epoch!==watchId || !hash || hash===lastFrame) return;
        lastFrame=hash;
        label.textContent="Local view changed · "+new Date().toLocaleTimeString()+" · Attach a frame to ask";
      },1200);
    }
  };
  const action=el("desktop-action");
  action.onchange=()=>{
    const point=["click","move","scroll-up","scroll-down"].includes(action.value);
    for(const id of ["desktop-x","desktop-y"]) {
      el(id).required=point;
      el(id).parentElement.hidden=!point;
    }
    el("desktop-text-field").hidden=action.value!=="type";
    el("desktop-text").required=action.value==="type";
    el("desktop-confirm").checked=false;
  };
  el("desktop-open").onclick=async()=>{
    try {
      const result=await api("/api/desktop/open",{app:el("desktop-app").value,approved:true});
      el("desktop-status").textContent="Requested "+result.app+". Bind its window before sending input.";
    }catch(e){el("desktop-status").textContent=e.message;}
  };
})();
