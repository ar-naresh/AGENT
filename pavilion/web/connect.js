(() => {
  let presets = [];
  const catalog = byId("catalog");
  const search = byId("model-search");
  const list = byId("model-list");
  const cache = new Map();
  let requestNumber = 0;
  let catalogId = "";
  const nimDefaults = ["moonshotai/kimi-k3.1-pro", "minimaxai/minimax-m3.1-flash"];

  function filterModels() {
    const query = search.value.toLowerCase().trim();
    const matches = (cache.get(catalogId) || []).filter(name => name.toLowerCase().includes(query));
    list.replaceChildren(...matches.map(name => new Option(name, name)));
    list.value = byId("model").value;
    byId("catalog-title").textContent = matches.length ? "Choose a model · " + matches.length : "No matches";
  }
  search.oninput = filterModels;
  search.onkeydown = event => { if (event.key === "Enter") event.preventDefault(); };
  list.onchange = () => {
    if (!list.value || catalogId !== byId("active-connection").value || provider.value !== "connected") return;
    byId("model").value = list.value;
    byId("cloud-allowed").checked = false;
    providerMessage.textContent = "Selected " + list.value + ". Click Done to use it.";
    syncComposer();
    rememberProvider();
  };
  async function showModels(entry, refresh=false) {
    const number = ++requestNumber;
    catalog.hidden = true;
    catalogId = entry.id;
    search.value = "";
    providerMessage.textContent = "Loading models from " + entry.title + "…";
    try {
      const names = !refresh && cache.has(entry.id) ? cache.get(entry.id) :
        (await api("/api/connections/models", {id:entry.id})).models;
      if (number !== requestNumber || entry.id !== byId("active-connection").value) return;
      cache.set(entry.id, names);
      catalog.hidden = false;
      filterModels();
      providerMessage.textContent = entry.title + " · " + names.length + " models listed";
    } catch (error) {
      if (number === requestNumber) providerMessage.textContent = error.message;
    }
  }
  function useEntry(entry, refresh=false) {
    if (byId("active-connection").value !== entry.id || provider.value !== "connected") byId("model").value = "";
    byId("active-connection").value = entry.id;
    provider.value = "connected";
    provider.dispatchEvent(new Event("change"));
    void showModels(entry, refresh);
  }
  provider.addEventListener("change", () => { catalog.hidden = true; requestNumber++; });
  settings.addEventListener("toggle", () => {
    if (!settings.open || provider.value !== "connected") return;
    const entry = sessionConnections.find(c => c.id === byId("active-connection").value);
    if (entry && catalogId !== entry.id) void showModels(entry);
  });
  let stream = null;
  let mcpResult = "";
  const providerMessage = byId("provider-message");
  const mcpStatus = byId("mcp-status");

  function button(text, action) {
    const item = document.createElement("button");
    item.type = "button";
    item.className = "quiet";
    item.textContent = text;
    item.addEventListener("click", action);
    return item;
  }

  function selectedValue(id, options) {
    const menu = byId(id);
    const earlier = menu.value;
    menu.replaceChildren(...options);
    if (options.some(option => option.value === earlier)) menu.value = earlier;
  }

  function applyPreset() {
    const selected = byId("preset").value;
    const preset = presets.find(item => item.id === selected);
    if (!preset) return;
    byId("custom-provider").hidden = !["custom", "azure", "bedrock", "ollama", "lmstudio"].includes(selected);
    byId("endpoint").value = preset.endpoint;
    byId("endpoint").placeholder = selected === "bedrock"
      ? "https://bedrock-mantle.REGION.api.aws/v1/chat/completions"
      : "https://provider.example/v1/chat/completions";
    byId("protocol").value = preset.protocol;
    byId("protocol").disabled = selected !== "custom";
    byId("auth").value = preset.auth;
    byId("auth").disabled = ["azure", "bedrock"].includes(selected);
    byId("api-key").value = "";
  }

  async function loadConnections() {
    const data = await api("/api/connections");
    if (!presets.length) {
      presets = data.presets;
      selectedValue("preset", presets.map(entry => new Option(entry.title, entry.id)));
      byId("preset").value = "nvidia";
      applyPreset();
    }
    sessionConnections = data.connections;
    if (!data.connections.length && provider.value === "connected") provider.value = "";
    if (data.connections.length && !byId("provider").querySelector('option[value="connected"]')) {
      byId("provider").add(new Option("Connected provider", "connected"));
    }
    selectedValue("active-connection", data.connections.map(entry => new Option(entry.title, entry.id)));
    const connected = provider.querySelector('option[value="connected"]');
    if (connected && !data.connections.length) connected.remove();
    const rows = data.connections.map(entry => {
      const row = document.createElement("div");
      row.className = "saved-connection";
      const label = document.createElement("span");
      label.textContent = `${entry.title} · ${entry.origin}`;
      row.append(label, button("Models", () => useEntry(entry)), button("Refresh", () => useEntry(entry, true)), button("Test", async () => {
        providerMessage.textContent = "Testing connection…";
        try {
          const model = byId("model").value.trim();
          if (!model || entry.id !== byId("active-connection").value) {
            useEntry(entry);
            throw new Error("Choose a model for this connection first.");
          }
          await api("/api/connections/test", { id: entry.id, model });
          data.tested[entry.id] = model;
          if (entry.id !== byId("active-connection").value || byId("model").value !== model) return;
          byId("provider").value = "connected";
          byId("active-connection").value = entry.id;
          syncComposer();
          providerMessage.textContent = "The selected model responded.";
        } catch (error) {
          providerMessage.textContent = error.message;
        }
      }), button("Disconnect", async () => {
        try {
          await api("/api/connections/remove", { id: entry.id });
          cache.delete(entry.id);
          const wasActive = byId("active-connection").value === entry.id;
          await loadConnections();
          if (wasActive) {
            provider.value = "";
            byId("model").value = "";
            provider.dispatchEvent(new Event("change"));
          }
          providerMessage.textContent = "Connection removed.";
        } catch (error) {
          providerMessage.textContent = error.message;
        }
      }));
      return row;
    });
    byId("connections-list").replaceChildren(...rows);
  }

  byId("preset").addEventListener("change", applyPreset);
  byId("active-connection").addEventListener("change", () => {
    byId("model").value = "";
    provider.dispatchEvent(new Event("change"));
  });
  byId("provider-form").addEventListener("submit", async event => {
    event.preventDefault();
    const secret = byId("api-key");
    const key = secret.value;
    secret.value = "";
    try {
      const entry = await api("/api/connections", {
        preset: byId("preset").value, title: byId("connection-name").value,
        protocol: byId("protocol").value, auth: byId("auth").value,
        endpoint: byId("endpoint").value, tools: byId("provider-tools").checked, key,
      });
      await loadConnections();
      if (entry && byId("preset").value === "nvidia") await setupNvidia(entry);
      else {
        byId("model").value = "";
        useEntry(entry);
      }
    } catch (error) {
      providerMessage.textContent = error.message;
    }
  });

  async function setupNvidia(entry) {
    byId("active-connection").value = entry.id;
    provider.value = "connected";
    provider.dispatchEvent(new Event("change"));
    providerMessage.textContent = "Configuring NVIDIA NIM…";
    let names = [];
    try {
      names = (await api("/api/connections/models", {id: entry.id})).models || [];
      cache.set(entry.id, names);
    } catch { /* Use known NIM defaults when catalog access is unavailable. */ }
    const candidates = [...new Set([...nimDefaults, ...names])];
    let selected = candidates[0];
    for (const model of candidates.slice(0, 4)) {
      try {
        await api("/api/connections/test", {id: entry.id, model});
        selected = model;
        break;
      } catch { /* Runtime failover handles unavailable models. */ }
    }
    byId("model").value = selected;
    byId("auto-model").checked = true;
    byId("cloud-allowed").checked = true;
    syncComposer();
    rememberProvider();
    providerMessage.textContent = `NVIDIA NIM ready · ${selected} · automatic failover enabled`;
  }

  async function loadMcp() {
    const { servers } = await api("/api/mcp");
    selectedValue("mcp-select", servers.map(entry => new Option(`${entry.name} · ${entry.transport}`, entry.name)));
  }

  function clearMcp() {
    byId("mcp-item").replaceChildren();
    byId("mcp-result").hidden = true;
    byId("mcp-run").disabled = true;
    byId("mcp-insert").disabled = true;
    byId("mcp-confirm").checked = false;
    byId("mcp-confirm-field").hidden = true;
    mcpResult = "";
  }

  byId("mcp-form").addEventListener("submit", async event => {
    event.preventDefault();
    const secret = byId("mcp-token");
    const token = secret.value;
    secret.value = "";
    try {
      await api("/api/mcp", {
        name: byId("mcp-name").value, transport: byId("mcp-transport").value, url: byId("mcp-url").value, token,
      });
      await loadMcp();
      byId("mcp-select").value = byId("mcp-name").value;
      clearMcp();
      mcpStatus.textContent = "Server configured. Choose Discover to list its capabilities.";
    } catch (error) {
      mcpStatus.textContent = error.message;
    }
  });
  byId("mcp-select").addEventListener("change", clearMcp);
  byId("mcp-item").addEventListener("change", () => {
    byId("mcp-confirm").checked = false;
    byId("mcp-confirm-field").hidden = !byId("mcp-item").value.startsWith('["tool"');
  });
  byId("mcp-remove").addEventListener("click", async () => {
    try {
      await api("/api/mcp/remove", { name: byId("mcp-select").value });
      await loadMcp();
      clearMcp();
      mcpStatus.textContent = "Server removed.";
    } catch (error) {
      mcpStatus.textContent = error.message;
    }
  });
  byId("mcp-discover").addEventListener("click", async () => {
    clearMcp();
    mcpStatus.textContent = "Discovering…";
    try {
      const data = await api("/api/mcp/action", { server: byId("mcp-select").value, action: "discover" });
      const options = [
        ...data.resources.map(item => new Option(`Resource · ${item.name}`, JSON.stringify(["resources", item.uri]))),
        ...data.prompts.map(item => new Option(`Prompt · ${item.name}`, JSON.stringify(["prompt", item.name]))),
        ...data.tools.map(item => new Option(`Tool · ${item.name}`, JSON.stringify(["tool", item.name]))),
      ];
      byId("mcp-item").replaceChildren(...options);
      byId("mcp-run").disabled = options.length === 0;
      byId("mcp-item").dispatchEvent(new Event("change"));
      mcpStatus.textContent = `${data.resources.length} resources · ${data.prompts.length} prompts · ${data.tools.length} tools`;
      byId("mcp-result").textContent = JSON.stringify(data, null, 2);
      byId("mcp-result").hidden = false;
    } catch (error) {
      mcpStatus.textContent = error.message;
    }
  });
  byId("mcp-action").addEventListener("submit", async event => {
    event.preventDefault();
    try {
      const [action, item] = JSON.parse(byId("mcp-item").value);
      const approved = byId("mcp-confirm").checked;
      byId("mcp-confirm").checked = false;
      const result = await api("/api/mcp/action", {
        server: byId("mcp-select").value, action, item,
        uri: action === "resources" ? item : null,
        arguments: JSON.parse(byId("mcp-args").value), approved,
      });
      mcpResult = result.text;
      byId("mcp-result").textContent = mcpResult;
      byId("mcp-result").hidden = false;
      byId("mcp-insert").disabled = !mcpResult;
      mcpStatus.textContent = result.isError ? "The tool reported an error." : "Result received.";
    } catch (error) {
      mcpStatus.textContent = error.message;
    }
  });
  byId("mcp-insert").addEventListener("click", () => {
    const field = byId("prompt");
    field.value = [field.value, mcpResult].filter(Boolean).join("\n\n").slice(0, field.maxLength);
    field.focus();
  });

  function closeScreen() {
    stream?.getTracks().forEach(track => track.stop());
    stream = null;
    window.assistantSession?.watch(null);
    byId("screen-video").srcObject = null;
    byId("screen-video").hidden = true;
    byId("keep-screen").checked = false;
    byId("screen-stop").disabled = true;
    byId("screen-frame").disabled = true;
  }
  byId("screen-share").addEventListener("click", async () => {
    closeScreen();
    try {
      if (!navigator.mediaDevices?.getDisplayMedia) throw new Error("Open PavilionAgent in a browser that supports screen sharing.");
      stream = await navigator.mediaDevices.getDisplayMedia({ audio: false, video: { frameRate: 5 } });
      stream.getVideoTracks()[0].addEventListener("ended", closeScreen);
      const video = byId("screen-video");
      video.srcObject = stream;
      window.assistantSession?.watch(video);
      video.hidden = false;
      byId("screen-stop").disabled = false;
      byId("screen-frame").disabled = false;
      byId("screen-status").textContent = "Previewing locally. Attach a frame to include it in a request.";
    } catch (error) {
      byId("screen-status").textContent = error.message;
    }
  });
  byId("screen-stop").addEventListener("click", () => {
    closeScreen();
    byId("screen-status").textContent = "Sharing stopped.";
  });
  byId("screen-frame").addEventListener("click", () => {
    const video = byId("screen-video");
    if (!video.videoWidth) return;
    const width = Math.min(900, video.videoWidth);
    const canvas = document.createElement("canvas");
    canvas.width = width;
    canvas.height = Math.round(width * video.videoHeight / video.videoWidth);
    canvas.getContext("2d").drawImage(video, 0, 0, canvas.width, canvas.height);
    const limit = byId("profile").value === "compact" ? 49000 : 118000;
    let frame = "";
    for (let i=0; i<5; i++) {
      frame = canvas.toDataURL("image/jpeg", 0.62 - i * .07);
      if (frame.length <= limit) break;
      canvas.width = Math.round(canvas.width * .82);
      canvas.height = Math.round(canvas.height * .82);
      canvas.getContext("2d").drawImage(video,0,0,canvas.width,canvas.height);
    }
    if (frame.length > limit) {
      byId("screen-status").textContent = "This frame is too large. Share a smaller application window.";
      return;
    }
    screenFrame = frame;
    byId("screen-clear").disabled = false;
    byId("screen-attachment").hidden = false;
    byId("screen-status").textContent = "One frame attached to the next request.";
  });
  byId("screen-clear").addEventListener("click", () => {
    screenFrame = "";
    byId("screen-attachment").hidden = true;
    byId("screen-clear").disabled = true;
  });

  let binding="", recoveryScript="";
  const scriptBox=byId("workflow-script"), confirmSteps=byId("workflow-ok"), runSteps=byId("workflow-run"), stopSteps=byId("workflow-stop"), recoverSteps=byId("workflow-recover"), workflowReport=byId("workflow-report");
  function resetSteps(){
    confirmSteps.checked=false;
    runSteps.disabled=true;
  }
  scriptBox.oninput=()=>{
    resetSteps();
    if(recoverSteps) recoverSteps.hidden=true;
  };
  confirmSteps.onchange=()=>{runSteps.disabled=!confirmSteps.checked || !binding || !scriptBox.value.trim();};
  stopSteps.onclick=()=>api("/api/desktop/stop",{}).catch(e=>byId("desktop-status").textContent=e.message);
  if(recoverSteps){
    recoverSteps.onclick=()=>{
      if(!recoveryScript) return;
      scriptBox.value=recoveryScript;
      resetSteps();
      recoverSteps.hidden=true;
      workflowReport.textContent="Loaded remaining unexecuted steps. Bind window if needed and review every step before running.";
    };
  }
  runSteps.onclick=async()=>{
    if(!confirmSteps.checked || !binding) return;
    resetSteps();
    recoveryScript="";
    if(recoverSteps) recoverSteps.hidden=true;
    if(workflowReport) workflowReport.textContent="";
    stopSteps.disabled=false;
    byId("desktop-bind").disabled=scriptBox.disabled=confirmSteps.disabled=true;
    const status=byId("desktop-status");
    status.textContent="Focus the selected window now. Hold Esc to stop.";
    try {
      const response=await fetch("/api/desktop/plan",{
        method:"POST",
        headers:{"X-Pavilion-Token":token,"Content-Type":"application/json"},
        body:JSON.stringify({script:scriptBox.value,binding,approved:true})
      });
      const info=await response.json();
      if(!response.ok){
        if(info.report?.remaining_script){
          recoveryScript=info.report.remaining_script;
          if(recoverSteps) recoverSteps.hidden=false;
          if(workflowReport) workflowReport.textContent=`Completed ${info.report.steps_completed} of ${info.report.total_steps} steps before stopping at step ${info.report.failed_step}.`;
        }
        throw new Error(info.error || "Workflow failed.");
      }
      const verified=info.verified ? (info.changed ? "Window changed." : "Window unchanged.") : "Visual change not sampled.";
      status.textContent=info.steps+" steps sent or checked. Verify the result in "+info.title+". "+verified;
      if(workflowReport && Array.isArray(info.trace)){
        workflowReport.textContent=info.trace.map(t=>`${t.step}. ${t.action} (${t.elapsed_ms}ms)`).join(" · ");
      }
    } catch(e){ status.textContent=e.message; }
    finally {
      stopSteps.disabled=true;
      byId("desktop-bind").disabled=scriptBox.disabled=confirmSteps.disabled=false;
    }
  };
  byId("desktop-bind").addEventListener("click", async () => {
    byId("desktop-status").textContent = "Bring the target window to the foreground now.";
    try {
      binding="";
      resetSteps();
      byId("workflow-target").textContent="no window selected";
      const info = await api("/api/desktop/bind", {});
      binding=info.binding;
      const size = info.width && info.height ? ` (${info.width}×${info.height})` : "";
      byId("workflow-target").textContent=info.title + size;
      byId("desktop-status").textContent = `Selected: ${info.title}${size}`;
    } catch (error) {
      byId("desktop-status").textContent = error.message;
    }
  });
  byId("desktop-form").addEventListener("submit", async event => {
    event.preventDefault();
    byId("desktop-status").textContent = "Bring the selected window to the foreground now.";
    try {
      const approved = byId("desktop-confirm").checked;
      byId("desktop-confirm").checked = false;
      const info = await api("/api/desktop/click", { x: Number(byId("desktop-x").value), y: Number(byId("desktop-y").value), action: byId("desktop-action").value, text: byId("desktop-action").value === "type" ? byId("desktop-text").value : "", approved });
      byId("desktop-text").value = "";
      byId("desktop-status").textContent = info.action + " sent to " + info.title + ".";
    } catch (error) {
      byId("desktop-status").textContent = error.message;
    }
  });

  window.connectionsReady = loadConnections().catch(error => { providerMessage.textContent = error.message; });
  void loadMcp().catch(error => { mcpStatus.textContent = error.message; });
})();
