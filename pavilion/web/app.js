const byId = id => document.getElementById(id);
const token = document.querySelector('meta[name="pavilion-token"]').content;
const active = new Set(["queued", "running"]);
const notice = byId("notice");
let selected = null;
let currentStatus = null;
let refreshInProgress = false;
let voiceInfo = null;
let resultCanSpeak = false;
let chosenParent = null;
let renderedRun = null;
let historySignature = "";
let evidenceUrl = null;
let modelRenderUrl = null;
let scultaWorkbenchUrl = null;
let screenFrame = "";
let attachedPreview = null;
let hasCheck = false;
let project = null;
let sending = false;
let previousTurns = [];
let modelDefaults = "";
let sessionConnections = [];
const mode = byId("mode");
const provider = byId("provider");
const promptField = byId("prompt");
const settings = byId("preferences");
const folder = byId("folder-dialog");
const hasProject = () => Boolean(project && project.projectKind !== "home");

function syncComposer() {
  const chat = mode.value === "chat";
  const isAuto = mode.value === "auto";
  const selectedProvider = provider.value;
  const entry = sessionConnections.find(item => item.id === byId("active-connection").value);
  const model = byId("model").value.trim();
  const auto = byId("auto-model");
  auto.parentElement.hidden = !(selectedProvider === "connected" && entry?.origin === "integrate.api.nvidia.com");
  if (auto.parentElement.hidden) auto.checked = false;
  byId("economy-model").disabled = auto.checked;
  byId("auto-trial").hidden = !auto.checked;
  const demo = selectedProvider === "demo";
  const configured = selectedProvider && (selectedProvider !== "connected" || entry);
  byId("model-title").textContent = !configured ? "Connect model" :
    demo ? "Offline demo" : auto.checked ? "NVIDIA Auto · failover" : model || "Set model ID";
  byId("select-model").title = configured ? (entry?.title || provider.selectedOptions[0].text) + " · " + model : "Connect model";
  byId("active-connection-field").hidden = selectedProvider !== "connected";
  byId("model").disabled = demo;
  byId("consent").hidden = !["nvidia", "connected"].includes(selectedProvider) ||
    (selectedProvider === "connected" && entry?.local === true);
  byId("consent-label").textContent = "Allow " + (entry && selectedProvider === "connected" ? entry.origin : "NVIDIA") +
    " to receive this message" + (chat ? " and recent conversation." : ", recent conversation and project context.");
  byId("skill-field").hidden = chat;
  for (const id of ["retrieve","advisers","verify","allow-mcp-tools"]) byId(id).closest("label").hidden = chat;
  byId("mode-help").textContent = isAuto ? "Auto lets DEMON choose Chat, read-only Plan, or isolated Code mode from your request." :
    chat ? "Chat uses your conversation without reading project files." :
    mode.value === "plan" ? "Plan inspects project files read-only without making edits." :
    "Code works in an isolated worktree. Review or apply the patch when done.";
  byId("run-policy").hidden = demo;
  byId("model-start").hidden = Boolean(configured && (demo || model));
  byId("pick-start").hidden = hasProject();
  byId("suggestions").hidden = !hasProject() || chat;
  byId("intro").textContent = !hasProject() ? "Ask DEMON anything or open a local folder to work with your files." :
    demo ? "Sample project · Offline demo only lists example files." :
    project.projectKind === "snapshot" ? "Local snapshot · DEMON updates isolated copies and lets you apply reviewed patches." : "Git project · Edits stay in a separate worktree until you apply them.";
  promptField.placeholder = active.has(currentStatus) && !byId("steer").hidden ? "Guide the next step…" :
    isAuto ? "Ask DEMON anything, or describe a code change… (/ for commands)" :
    chat ? "Ask DEMON anything (/ for commands)" : mode.value === "code" ? "Describe a change to make… (/ for commands)" : "Ask about your project… (/ for commands)";
  updateVerify();
}


function updateVerify() {
  const available = hasCheck && (byId("mode").value === "code" || byId("mode").value === "auto");
  byId("verify").disabled = !available;
  if (!available) byId("verify").checked = false;
  byId("verify-help").hidden = available || mode.value === "chat";
}
mode.addEventListener("change", () => {
  if (!hasProject() && !["chat", "auto"].includes(mode.value)) {
    mode.value = "chat";
    openFolder();
  }
  byId("cloud-allowed").checked = false;
  syncComposer();
});

function showMarkers(run) {
  const canvas = byId("guide-frame");
  const preview = attachedPreview;
  byId("guide").hidden = true;
  canvas.width = 0;
  if (!preview || preview.id !== run?.id) return;
  const marks = run.events.filter(e => e.kind === "marker").slice(-6).map(e => JSON.parse(e.message));
  const image = new Image();
  image.onload = () => {
    if (preview !== attachedPreview || run !== renderedRun) return;
    canvas.width = image.width;
    canvas.height = image.height;
    const ctx = canvas.getContext("2d");
    ctx.drawImage(image, 0, 0);
    ctx.textAlign = "center";
    ctx.font = "bold 16px sans-serif";
    marks.forEach((mark, index) => {
      const x = image.width * mark.x / 1000, y = image.height * mark.y / 1000;
      ctx.beginPath();
      ctx.arc(x, y, 15, 0, 2 * Math.PI);
      ctx.strokeStyle = "#311f76";
      ctx.lineWidth = 6;
      ctx.stroke();
      ctx.strokeStyle = "#ffe77a";
      ctx.lineWidth = 3;
      ctx.stroke();
      ctx.fillStyle = "#ffe77a";
      const left = Math.min(image.width - 24, Math.max(0, x - 12));
      const top = y < 42 ? y + 17 : y - 40;
      ctx.fillRect(left, top, 24, 22);
      ctx.fillStyle = "#151522";
      ctx.fillText(String(index + 1), left + 12, top + 17);
    });
    byId("guide-label").textContent = marks.map((m,i) => (i+1) + ". " + m.label).join("\n") || "Attached frame · preview in this tab";
    byId("guide").hidden = false;
  };
  image.src = preview.url;
}
byId("forget-frame").onclick = () => {
  attachedPreview = null;
  showMarkers(null);
};

async function api(path, data) {
  const options = { headers: { "X-Pavilion-Token": token } };
  if (data !== undefined) {
    options.method = "POST";
    options.headers["Content-Type"] = "application/json";
    options.body = JSON.stringify(data);
  }
  const response = await fetch(path, options);
  const payload = await response.json();
  if (!response.ok) throw new Error(payload.error || "Request failed.");
  return payload;
}

function renderHistory(runs) {
  const signature = JSON.stringify([runs, selected]);
  if (signature === historySignature) return;
  historySignature = signature;
  const parents = new Set(runs.map(r => r.parent_id));
  const pins = pinned();
  runs = runs.filter(r => !parents.has(r.id) || pins.has(r.id) || selected === r.id);
  byId("recents").hidden = !runs.length && !byId("history-search").value;
  const items = runs.map(run => {
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = run.prompt.replace(/\s+/g, " ");
    button.title = `${run.status} · ${run.prompt}`;
    button.setAttribute("aria-current", String(run.id === selected));
    button.addEventListener("click", () => {
      clearFollowUp();
      selected = run.id;
      byId("cloud-allowed").checked = false;
      if (matchMedia("(max-width: 760px)").matches) document.body.classList.remove("toggled");
      notice.textContent = "";
      void refresh();
    });
    return button;
  });
  const favorites = items.filter((b,i) => pins.has(runs[i].id));
  byId("pins").replaceChildren(...(favorites.length ? ["Pinned", ...favorites] : []));
  byId("history").replaceChildren(...items.filter((b,i) => !pins.has(runs[i].id)));
}

function renderLiveSteps(run) {
  const box = byId("live-steps");
  if (!run || run.provider === "builtin") {
    box.hidden = true;
    box.replaceChildren();
    return;
  }
  const events = run.events || [];
  const badges = [];
  const autoRoute = events.find(e => e.kind === "route" && e.message.startsWith("Auto mode -> "));
  const routeBadge = document.createElement("span");
  routeBadge.className = "step-pill route";
  routeBadge.textContent = autoRoute ? autoRoute.message.split(" · ")[0] : `Mode: ${run.mode}`;
  badges.push(routeBadge);
  for (const e of events) {
    if (e.kind === "language") {
      const b = document.createElement("span");
      b.className = "step-pill";
      b.textContent = e.message.replace("Detected input language: ", "Lang: ");
      badges.push(b);
    } else if (e.kind === "status" && e.message.startsWith("Loaded skill ")) {
      const b = document.createElement("span");
      b.className = "step-pill skill";
      b.textContent = e.message.replace("Loaded skill ", "Skill: ").replace(/\.$/, "");
      badges.push(b);
    }
  }
  const row = document.createElement("div");
  row.className = "step-badges";
  row.append(...badges);
  const items = events.filter(e => ["plan", "change", "verification", "repair"].includes(e.kind) || (active.has(run.status) && e.kind === "tool")).slice(-5);
  const children = [row];
  if (items.length) {
    const list = document.createElement("ul");
    for (const item of items) {
      const li = document.createElement("li");
      li.textContent = item.message;
      list.append(li);
    }
    children.push(list);
  }
  box.replaceChildren(...children);
  box.hidden = badges.length <= 1 && !items.length;
}

async function downloadModelFile(bucket, filename) {
  try {
    const response = await fetch(`/api/models/${bucket}/${encodeURIComponent(filename)}`, { headers: { "X-Pavilion-Token": token } });
    if (!response.ok) throw new Error((await response.json()).error || "Download unavailable.");
    downloadFile(await response.blob(), filename);
  } catch (error) {
    notice.textContent = error.message;
  }
}

function showModelRender(run) {
  const figure = byId("model-render");
  const downloads = byId("model-downloads");
  const events = (run?.events || []).filter(e => e.kind === "model3d");
  if (!run || !events.length) {
    figure.hidden = true;
    downloads.replaceChildren();
    byId("model-caption").textContent = "";
    return;
  }
  let last = null;
  try { last = JSON.parse(events.at(-1).message); } catch { last = null; }
  if (!last) { figure.hidden = true; return; }
  byId("model-caption").textContent = last.summary || "Sculta 3D geometry render";
  const allExports = [];
  for (const e of events) {
    try {
      const data = JSON.parse(e.message);
      for (const f of (data.exported || [])) if (!allExports.includes(f)) allExports.push(f);
    } catch {}
  }
  downloads.replaceChildren(...allExports.map(name => {
    const b = document.createElement("button");
    b.type = "button";
    b.className = "quiet";
    b.textContent = `Download ${name}`;
    b.onclick = () => void downloadModelFile(run.id, name);
    return b;
  }));
  if (last.screenshot) {
    void fetch(`/api/screenshots/${last.screenshot}`, { headers: { "X-Pavilion-Token": token } })
      .then(r => r.ok ? r.blob() : null)
      .then(blob => {
        if (!blob || renderedRun?.id !== run.id) return;
        if (modelRenderUrl) URL.revokeObjectURL(modelRenderUrl);
        modelRenderUrl = URL.createObjectURL(blob);
        byId("model-preview").src = modelRenderUrl;
        byId("model-preview").hidden = false;
        figure.hidden = false;
      }).catch(() => {});
  } else {
    byId("model-preview").hidden = true;
    figure.hidden = !allExports.length;
  }
}

function renderRun(run) {
  const metrics = run?.metrics;
  const counts = metrics?.reported ? metrics.input + " in / " + metrics.output + " out" +
    (metrics.reported < metrics.calls ? " (partial)" : "") : "";
  byId("usage").textContent = run?.provider === "builtin" ? "Local greeting · No model calls" :
    metrics ? [run.model, metrics.calls + " calls", counts, metrics.seconds + " s"].filter(Boolean).join(" · ") : "";
  if (run && run.id === renderedRun?.id && run.status === currentStatus &&
      run.events.at(-1)?.id === renderedRun.events.at(-1)?.id) return;
  const switched = renderedRun?.id !== run?.id;
  const isChat = run?.mode === "chat";
  const running = active.has(run?.status);
  const finished = run?.status === "completed";
  const changes = Boolean(run?.diff || (run?.patch_hash && run.status === "interrupted"));
  if (switched) {
    byId("stop-voice").click();
    byId("previous").replaceChildren();
    previousTurns = run?.previous || [];
    for (const turn of previousTurns) {
      const question = document.createElement("div");
      question.className = "question";
      question.textContent = turn.prompt;
      const answer = document.createElement("div");
      answer.className = "answer";
      renderMessage(answer, turn.answer);
      byId("previous").append(question, answer);
    }
    if (run && run.provider !== "builtin" && (hasProject() || isChat) && mode.value !== "auto") mode.value = run.mode;
    byId("details").open = false;
    byId("activity").open = false;
    byId("copied").textContent = "";
    byId("apply-status").textContent = "";
  }
  renderedRun = run;
  currentStatus = run?.status ?? null;
  document.querySelector(".result").hidden = !run;
  byId("welcome").hidden = Boolean(run);
  byId("question").textContent = run?.prompt || "";
  byId("steer").hidden = !running || isChat || run.provider === "demo";
  byId("run-actions").hidden = !run || running;
  byId("follow-up").hidden = isChat || !run?.commit_hash || Boolean(run.worktree && !run.patch_hash);
  byId("follow-up").textContent = currentStatus === "interrupted" ? "Resume from checkpoint" : "Follow up";
  byId("details").hidden = !changes;
  byId("apply-patch").hidden = !run?.patch_hash || !changes || running || !hasProject();
  byId("download-patch").hidden = !run?.patch_hash || !changes;
  byId("verification").hidden = !run?.verified;
  byId("verification").textContent = run?.verified ? "Project check passed" : "";
  byId("run-status").hidden = !run || (finished && (isChat || project?.projectKind !== "demo"));
  byId("run-status").textContent = running ? "Working…" : currentStatus || "";
  renderLiveSteps(run);
  byId("stop").hidden = byId("stop").disabled = !running;
  byId("start").hidden = running;
  if (run?.answer) renderMessage(byId("answer"), run.answer);
  else byId("answer").textContent = currentStatus === "interrupted" ? "Interrupted. Review saved progress before resuming." : "";
  resultCanSpeak = Boolean(run?.answer && finished);
  byId("read-answer").disabled = !resultCanSpeak;
  byId("diff").textContent = run?.diff || "";
  byId("worktree").textContent = changes ? run?.worktree || "" : "";
  syncComposer();
  inspector(run);
  showModelRender(run);
  showMarkers(run);
  window.assistantSession?.render(run);
  if (switched || finished) requestAnimationFrame(() => {
    const area = byId("conversation");
    if (run) area.scrollTop = Math.max(0, byId("question").getBoundingClientRect().top - area.getBoundingClientRect().top + area.scrollTop - 18);
    else area.scrollTop = 0;
  });
  const events = (run?.events || []).map(event => {
    const li = document.createElement("li");
    const label = document.createElement("span");
    label.textContent = event.kind;
    li.append(label, document.createTextNode(event.message));
    const screenshot = event.kind === "browser" && event.message.match(/Screenshot ([a-f0-9]{32})$/);
    if (screenshot) {
      const view = document.createElement("button");
      view.type = "button";
      view.className = "quiet";
      view.textContent = "View screenshot";
      view.addEventListener("click", () => void showScreenshot(screenshot[1]).catch(error => {
        notice.textContent = error.message;
      }));
      li.append(view);
    }
    return li;
  });
  const activity = byId("events");
  if (activity.dataset.lastEvent !== String(run?.events.at(-1)?.id ?? "")) {
    activity.replaceChildren(...events);
    activity.dataset.lastEvent = String(run?.events.at(-1)?.id ?? "");
  }
}

let poll, pending = false;
async function refresh(loadedHistory) {
  clearTimeout(poll);
  if (refreshInProgress) { pending = true; return; }
  refreshInProgress = true;
  const previousSelection = selected;
  try {
    const [history, result] = await Promise.all([
      loadedHistory || api(`/api/runs?query=${encodeURIComponent(byId("history-search").value)}`),
      previousSelection === renderedRun?.id && !active.has(currentStatus) ? renderedRun : previousSelection ? api(`/api/runs/${previousSelection}${previousSelection !== renderedRun?.id ? "?history=1" : ""}`) : Promise.resolve(null),
    ]);
    renderHistory(history.runs);
    byId("start").disabled = sending || history.active;
    if (selected === previousSelection) renderRun(result);
    byId("connection").textContent = "";
    byId("connection").classList.remove("offline");
  } catch {
    byId("connection").textContent = "Connection interrupted";
    byId("connection").classList.add("offline");
  } finally {
    refreshInProgress = false;
    const delay = byId("start").disabled || active.has(currentStatus) ? 1100 : 30000;
    if (!document.hidden) poll = setTimeout(() => refresh(), pending ? 0 : delay);
    pending = false;
  }
}

provider.addEventListener("change", () => {
  byId("economy-model").value = "";
  byId("advisers").checked = byId("verify").checked = byId("cloud-allowed").checked = false;
  if (provider.value === "nvidia" && !byId("model").value) byId("model").value = modelDefaults;
  syncComposer();
});
byId("auto-model").onchange = syncComposer;
byId("auto-trial").onclick = async () => {
  const button = byId("auto-trial"), output = byId("auto-score");
  button.disabled = true;
  output.textContent = "Running SQL and CSV tasks…";
  try {
    const result = await api("/api/mini", {id: byId("active-connection").value,
      model: byId("model").value.trim(), approved: true, autoModel: true});
    output.textContent = result.scores.map(s =>
      s.task + " · " + (s.accepted ? "passed" : "missed") + " · run " + s.status +
      " · " + s.seconds.toFixed(1) + "s · " + s.metrics.calls + " calls").join(" / ");
  } catch (error) { output.textContent = error.message; }
  finally { button.disabled = false; }
};
byId("model").oninput = () => {
  byId("cloud-allowed").checked = false;
  syncComposer();
};
byId("composer").addEventListener("submit", async event => {
  event.preventDefault();
  if (byId("start").disabled) return;
  let draft = byId("prompt").value;
  const frame = screenFrame;
  if (!draft.trim()) return;
  const slashResult = handleSlashSubmit(draft);
  if (slashResult.handled) return;
  draft = slashResult.prompt;
  const chat = mode.value === "chat";
  const waiting = !provider.value || (provider.value !== "demo" && !byId("model").value.trim());
  const parent = chosenParent || (renderedRun?.status === "completed" && renderedRun.mode === "chat" ? renderedRun.id : null);
  if (frame && !byId("cloud-allowed").checked && !byId("consent").hidden) {
    notice.textContent = "Confirm sharing the attached frame with your provider.";
    return;
  }
  if (byId("options-dialog").querySelector("input:invalid")) {
    byId("options-dialog").showModal();
    byId("options-dialog").querySelector("input:invalid").reportValidity();
    return;
  }
  if (screenFrame && byId("profile").value === "compact" && screenFrame.length + new TextEncoder().encode(draft).length > 55000) {
    notice.textContent = "Choose Balanced context for this frame or remove it in Settings.";
    return;
  }
  sending = byId("start").disabled = true;
  notice.textContent = "";
  try {
    const result = await api("/api/runs", {
      prompt: draft,
      mode: mode.value,
      provider: waiting ? "" : provider.value,
      skill: byId("skill").value,
      model: byId("model").value.trim() || modelDefaults,
      cloudAllowed: byId("cloud-allowed").checked,
      parent,
      profile: byId("profile").value,
      connection: byId("active-connection").value,
      image: frame,
      options: byId("provider").value === "demo" ? {} : {
        ...(byId("persona").value !== "default" ? {persona: byId("persona").value} : {}),
        retrieve: !chat && byId("retrieve").checked, advisers: !chat && byId("advisers").checked,
        verify: byId("verify").checked && !byId("verify").disabled,
        allowMcpTools: !chat && byId("allow-mcp-tools").checked,
        calls: byId("max-calls").valueAsNumber, output: byId("output-limit").valueAsNumber,
        seconds: byId("time-limit").valueAsNumber, tokens: byId("token-stop").valueAsNumber,
        ...(byId("auto-model").checked ? {autoModel: true} : {}),
        economyModel: byId("auto-model").checked ? "" : byId("economy-model").value.trim(),
      },
      useMemory: byId("use-memory").checked,
    });
    if (parent && pinned().has(parent)) {
      const ids = pinned();
      ids.delete(parent);
      ids.add(result.id);
      localStorage.setItem(pinKey(), JSON.stringify([...ids]));
    }
    selected = result.id;
    window.assistantSession?.sent(selected, draft);
    attachedPreview = frame ? {id: selected, url: frame} : null;
    byId("advisers").checked = false;
    byId("verify").checked = false;
    byId("use-memory").checked = false;
    if (byId("prompt").value === draft) byId("prompt").value = "";
    clearFollowUp();
    byId("screen-clear").click();
    byId("cloud-allowed").checked = false;
  } catch (error) {
    notice.textContent = error.message;
    if (waiting) notice.textContent = "Choose Connect model below to continue. Your message is still here.";
  } finally {
    sending = false;
  }
  await refresh();
});
byId("stop").addEventListener("click", async () => {
  if (!selected) return;
  try {
    await api(`/api/runs/${selected}/stop`, {});
    notice.textContent = "Stopping…";
  } catch (error) {
    notice.textContent = error.message;
  }
  await refresh();
});
byId("new-run").addEventListener("click", () => {
  attachedPreview = null;
  byId("use-memory").checked = false;
  byId("cloud-allowed").checked = false;
  byId("screen-clear").click();
  selected = null;
  mode.value = hasProject() ? "auto" : "chat";
  document.body.classList.remove("toggled");
  clearFollowUp();
  byId("skill").value = "auto";
  byId("prompt").value = "";
  notice.textContent = "";
  renderRun(null);
  byId("prompt").focus();
  void refresh();
});

async function start() {
  try {
    const info = project = await api("/api/info");
    modelDefaults = info.model;
    mode.value = hasProject() ? "auto" : "chat";
    if (info.projectKind === "demo") {
      provider.add(new Option("Offline demo", "demo"));
      provider.value = "demo";
    }
    byId("model").value = "";
    if (info.local) provider.add(new Option("Local model server", "local"));
    loadProject(info);
    await window.connectionsReady;
    try {
      const saved = JSON.parse(sessionStorage.getItem("provider-choice") || "null");
      if (saved?.provider && saved.provider !== "demo" &&
          [...provider.options].some(o => o.value === saved.provider) &&
          (saved.provider !== "connected" || sessionConnections.some(c => c.id === saved.id))) {
        provider.value = saved.provider;
        byId("active-connection").value = saved.id;
        byId("model").value = saved.model;
      }
    } catch { /* Use defaults without session storage. */ }
    if (provider.value === "nvidia" && !byId("model").value) byId("model").value = info.model;
    hasCheck = info.checks;
    byId("check-command").value = info.check_command || "";
    updateVerify();
    byId("check-status").textContent = info.checks ? "Check: " + (info.check_command || "configured") : "No project check configured";
    const pluginCount = Array.isArray(info.plugins) ? info.plugins.length : 0;
    byId("plugin-status").textContent = `${pluginCount} plugin${pluginCount === 1 ? "" : "s"} discovered · ${info.skills.length} skills available` +
      (info.browser ? (info.chrome_takeover ? " · Chrome tab takeover enabled" : " · persistent browser enabled") : "") +
      (info.full_computer ? " · full desktop control enabled" : info.desktop ? " · Windows control enabled" : "");
    for (const skill of info.skills) {
      byId("skill").add(new Option(skill.replaceAll("-", " "), skill));
    }
    byId("browser-qa").hidden = !info.qa;
    if (info.browser_target) byId("browser-target").textContent = typeof info.browser_target === "number"
      ? `http://127.0.0.1:${info.browser_target}` : info.browser_target;
    byId("sculta-panel").hidden = !info.sculta;
    byId("sculta-version").textContent = info.sculta ? `${info.sculta} · Pure-Rust headless 3D engine` : "";
    byId("desktop-form").hidden = !info.desktop;
    voiceInfo = { whisper: info.microphone, windowsVoice: Boolean(info.windows_voice), paradee: info.paradee || {}, limit: info.speech_limit };
    document.dispatchEvent(new Event("pavilion-voice-ready"));
    const history = await api("/api/runs");
    selected = history.runs[0]?.id ?? null;
    await refresh(history);
    if (!settings.open) promptField.focus();

  } catch (error) {
    notice.textContent = error.message;
  }
}
document.addEventListener("DOMContentLoaded", start);

function clearFollowUp() {
  chosenParent = null;
  byId("follow-up-status").hidden = true;
}

let searchDelay;
byId("history-search").addEventListener("input", () => {
  clearTimeout(searchDelay);
  searchDelay = setTimeout(refresh, 200);
});
byId("follow-up").addEventListener("click", () => {
  if (!renderedRun) return;
  chosenParent = renderedRun.id;
  byId("follow-up-status").textContent = `Following run ${chosenParent.slice(0, 8)} from its saved snapshot.`;
  byId("follow-up-status").hidden = false;
  if (mode.value !== "auto") byId("mode").value = renderedRun.mode;
  syncComposer();
  byId("prompt").value = "";
  byId("prompt").focus();
});

function downloadFile(blob, name) {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
}

byId("export-run").addEventListener("click", () => {
  if (renderedRun) {
    downloadFile(new Blob([JSON.stringify(renderedRun, null, 2)], { type: "application/json" }), `pavilion-${renderedRun.id}.json`);
  }
});

byId("apply-patch").addEventListener("click", async () => {
  if (!renderedRun) return;
  const button = byId("apply-patch");
  const status = byId("apply-status");
  button.disabled = true;
  status.textContent = "Applying patch…";
  try {
    const result = await api(`/api/runs/${renderedRun.id}/apply`, { approved: true });
    status.textContent = `Applied patch (${result.files.length} file(s)).`;
    await refresh();
  } catch (error) {
    status.textContent = error.message;
  } finally {
    button.disabled = false;
  }
});

byId("save-check").addEventListener("click", async () => {
  const button = byId("save-check");
  button.disabled = true;
  try {
    const result = await api("/api/check-command", { command: byId("check-command").value, approved: true });
    hasCheck = result.checks;
    byId("check-command").value = result.check_command || "";
    updateVerify();
    byId("check-status").textContent = hasCheck ? "Check: " + result.check_command : "No project check configured";
    notice.textContent = hasCheck ? `Saved workspace check: ${result.check_command}` : "Cleared workspace check.";
  } catch (error) {
    notice.textContent = error.message;
  } finally {
    button.disabled = false;
  }
});

byId("download-patch").addEventListener("click", async () => {
  if (!renderedRun) return;
  const id = renderedRun.id;
  try {
    const response = await fetch(`/api/runs/${id}/patch`, { headers: { "X-Pavilion-Token": token } });
    if (!response.ok) throw new Error((await response.json()).error);
    downloadFile(await response.blob(), `pavilion-${id}.patch`);
  } catch (error) {
    notice.textContent = error.message;
  }
});

async function showScreenshot(identifier) {
  const response = await fetch(`/api/screenshots/${identifier}`, { headers: { "X-Pavilion-Token": token } });
  if (!response.ok) throw new Error("Screenshot unavailable.");
  if (evidenceUrl) URL.revokeObjectURL(evidenceUrl);
  evidenceUrl = URL.createObjectURL(await response.blob());
  byId("qa-image").src = evidenceUrl;
  byId("qa-image").hidden = false;
  byId("browser-qa").open = true;
}

byId("qa-form").addEventListener("submit", async event => {
  event.preventDefault();
  const [width, height] = byId("qa-viewport").value.split("x").map(Number);
  byId("qa-start").disabled = true;
  byId("qa-status").textContent = "Checking…";
  byId("qa-image").hidden = true;
  try {
    const code = byId("qa-steps").value.trim();
    const steps = code ? JSON.parse(code) : [];
    const result = await api("/api/browser", { path: byId("qa-path").value, width, height, steps });
    const issues = [
      result.horizontal_overflow ? "horizontal overflow" : "",
      ...result.page_errors,
      ...result.steps,
      ...result.failed_responses.map(item => `HTTP ${item.status} ${item.path}`),
    ].filter(Boolean);
    byId("qa-status").textContent = `HTTP ${result.status} · ${result.title}${issues.length ? " · " + issues.join(" · ") : ""}`;
    await showScreenshot(result.screenshot);
  } catch (error) {
    byId("qa-status").textContent = error.message;
  } finally {
    byId("qa-start").disabled = false;
  }
});

byId("sculta-form").addEventListener("submit", async event => {
  event.preventDefault();
  const code = byId("sculta-code").value;
  if (!code.trim()) return;
  const outName = byId("sculta-export").value.trim();
  const button = byId("sculta-run");
  button.disabled = true;
  byId("sculta-status").textContent = "Evaluating 3D geometry…";
  byId("sculta-image").hidden = true;
  byId("sculta-links").replaceChildren();
  try {
    const result = await api("/api/sculta", {
      code,
      view: byId("sculta-view").value,
      unit: byId("sculta-unit").value,
      outputs: outName ? [outName] : [],
      scene: true,
    });
    byId("sculta-status").textContent = (result.summary || "").split("\n")[0] || `Rendered in ${result.elapsed_ms ?? "?"}ms`;
    if (result.screenshot) {
      const response = await fetch(`/api/screenshots/${result.screenshot}`, { headers: { "X-Pavilion-Token": token } });
      if (response.ok) {
        if (scultaWorkbenchUrl) URL.revokeObjectURL(scultaWorkbenchUrl);
        scultaWorkbenchUrl = URL.createObjectURL(await response.blob());
        byId("sculta-image").src = scultaWorkbenchUrl;
        byId("sculta-image").hidden = false;
      }
    }
    byId("sculta-links").replaceChildren(...(result.exported || []).map(name => {
      const b = document.createElement("button");
      b.type = "button";
      b.className = "quiet";
      b.textContent = `Download ${name}`;
      b.onclick = () => void downloadModelFile("workbench", name);
      return b;
    }));
  } catch (error) {
    byId("sculta-status").textContent = error.message;
  } finally {
    button.disabled = false;
  }
});

const jobsPanel = byId("jobs-panel");
let previousJobs = "";

async function refreshJobs() {
  if (!jobsPanel.open) return;
  try {
    const { jobs } = await api("/api/jobs");
    const signature = JSON.stringify(jobs);
    if (previousJobs === signature) return;
    previousJobs = signature;
    const items = jobs.map(job => {
      const item = document.createElement("li");
      const summary = `${job.status} · ${new Date(job.due * 1000).toLocaleString()} · ${job.prompt.slice(0, 110)}`;
      item.textContent = job.error ? `${summary} · ${job.error}` : summary;
      if (job.status === "waiting" || job.run_id) {
        const action = document.createElement("button");
        action.type = "button";
        action.className = "quiet";
        action.textContent = job.run_id ? "Open run" : "Cancel";
        action.addEventListener("click", async () => {
          try {
            if (job.run_id) {
              selected = job.run_id;
              await refresh();
            } else {
              await api(`/api/jobs/${job.id}/cancel`, {});
              await refreshJobs();
            }
          } catch (error) {
            byId("jobs-status").textContent = error.message;
          }
        });
        item.append(document.createElement("br"), action);
      }
      return item;
    });
    byId("jobs-list").replaceChildren(...items);
  } catch (error) {
    byId("jobs-status").textContent = error.message;
  }
}

jobsPanel.addEventListener("toggle", () => void refreshJobs());
setInterval(() => { if (!document.hidden && jobsPanel.open) void refreshJobs(); }, 10000);
byId("schedule-job").addEventListener("click", async () => {
  const button = byId("schedule-job");
  button.disabled = true;
  try {
    if (chosenParent) throw new Error("Use a fresh request to schedule a plan.");
    await api("/api/jobs", {
      prompt: byId("prompt").value, provider: byId("provider").value,
      model: byId("model").value, skill: byId("skill").value, minutes: Number(byId("job-delay").value),
    });
    byId("jobs-status").textContent = "Read-only plan scheduled. Keep the workspace running.";
    await refreshJobs();
  } catch (error) {
    byId("jobs-status").textContent = error.message;
  } finally {
    button.disabled = false;
  }
});

byId("memory-form").addEventListener("submit", async event => {
  event.preventDefault();
  try {
    await api("/api/memory", { note: byId("memory-note").value });
    byId("memory-status").textContent = "Workspace notes saved.";
  } catch (error) {
    byId("memory-status").textContent = error.message;
  }
});
void api("/api/memory").then(data => { byId("memory-note").value = data.note; }).catch(error => {
  byId("memory-status").textContent = error.message;
});
document.addEventListener("visibilitychange", () => {
  if (document.hidden) clearTimeout(poll);
  else void refresh();
});
byId("configure").onclick = () => openSettings();
byId("remember").onclick = () => {
  const field = byId("memory-note");
  const selection = window.getSelection();
  const excerpt = byId("answer").contains(selection.anchorNode) ? selection.toString().trim() : "";
  const value = [field.value, excerpt].filter(Boolean).join("\n");
  if (value.length > field.maxLength) {
    notice.textContent = "Select a shorter excerpt or shorten workspace notes.";
    return;
  }
  field.value = value;
  field.closest("details").open = true;
  byId("preferences").showModal();
  byId("memory-status").textContent = "Review or type a project decision, then save. Include saved notes only when needed.";
  field.focus();
  field.setSelectionRange(value.length, value.length);
  field.scrollIntoView({block:"center"});
};
byId("steer").onclick = async () => {
  const text = byId("prompt").value.trim();
  const id = renderedRun?.id;
  if (!text || !id || selected !== id) {
    notice.textContent = "Type a correction for this run first.";
    return;
  }
  byId("steer").disabled = true;
  try {
    await api("/api/steer", {run:id, text});
    if (byId("prompt").value.trim() === text) byId("prompt").value = "";
    notice.textContent = "Correction queued for the next step. An action already started can finish.";
    await refresh();
  } catch (error) { notice.textContent = error.message; }
  finally { byId("steer").disabled = false; }
};
byId("close-settings").onclick = () => settings.close();
byId("toggle").onclick = () => document.body.classList.toggle("toggled");
const SLASH_COMMANDS = [
  { cmd: "/auto", hint: "Auto mode (choose chat, plan, or code)" },
  { cmd: "/code", hint: "Isolated code edits" },
  { cmd: "/plan", hint: "Read-only inspection" },
  { cmd: "/chat", hint: "Conversation only" },
  { cmd: "/3d", hint: "Sculta 3D modeling" },
  { cmd: "/review", hint: "Review codebase" },
  { cmd: "/test", hint: "Fix & verify tests" },
  { cmd: "/compact", hint: "Compact 64 KB context" },
  { cmd: "/notes", hint: "Project notes" },
  { cmd: "/voice", hint: "DEMON voice & screen" },
  { cmd: "/clear", hint: "New chat" },
  { cmd: "/help", hint: "List commands" },
];
let slashMatches = [];
let slashIndex = 0;

function hideSlashMenu() {
  byId("slash-menu").hidden = true;
  byId("slash-menu").replaceChildren();
  slashMatches = [];
  slashIndex = 0;
}

function renderSlashMenu() {
  const value = promptField.value;
  if (!value.startsWith("/") || value.includes("\n") || value.includes(" ")) {
    hideSlashMenu();
    return;
  }
  const needle = value.toLowerCase();
  slashMatches = SLASH_COMMANDS.filter(item => item.cmd.startsWith(needle));
  if (!slashMatches.length) {
    hideSlashMenu();
    return;
  }
  if (slashIndex >= slashMatches.length) slashIndex = 0;
  const menu = byId("slash-menu");
  menu.replaceChildren(...slashMatches.map((item, idx) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "slash-item";
    button.setAttribute("role", "option");
    button.setAttribute("aria-selected", String(idx === slashIndex));
    const tag = document.createElement("span");
    tag.textContent = item.cmd;
    button.append(tag, document.createTextNode(item.hint));
    button.onclick = () => pickSlashCommand(item.cmd);
    return button;
  }));
  menu.hidden = false;
}

function pickSlashCommand(cmd) {
  hideSlashMenu();
  if (["/auto", "/code", "/plan", "/chat"].includes(cmd)) {
    const target = cmd.slice(1);
    if (!hasProject() && ["plan", "code"].includes(target)) {
      promptField.value = "";
      openFolder();
      return;
    }
    mode.value = target;
    syncComposer();
    promptField.value = "";
    notice.textContent = `Switched mode to ${target}.`;
    promptField.focus();
    return;
  }
  if (cmd === "/review") {
    byId("review").click();
    return;
  }
  if (cmd === "/3d") {
    if (!byId("sculta-panel").hidden) byId("sculta-panel").open = true;
    mode.value = "auto";
    syncComposer();
    byId("skill").value = "sculta-3d";
    promptField.value = "Create a 3D model with Sculta and export model.glb: ";
    promptField.focus();
    return;
  }
  if (cmd === "/test") {
    if (!hasProject()) { openFolder(); return; }
    mode.value = "code";
    syncComposer();
    if (!byId("verify").disabled) byId("verify").checked = true;
    promptField.value = "Run the checks, fix any failures, and verify.";
    promptField.focus();
    return;
  }
  if (cmd === "/compact") {
    byId("profile").value = "compact";
    promptField.value = "";
    notice.textContent = "Context profile set to Compact (64 KB).";
    return;
  }
  if (cmd === "/notes") { promptField.value = ""; byId("notes").click(); return; }
  if (cmd === "/voice") { promptField.value = ""; byId("assistant-toggle").click(); return; }
  if (cmd === "/clear") { byId("new-run").click(); return; }
  if (cmd === "/help") {
    promptField.value = "";
    notice.textContent = "Commands: " + SLASH_COMMANDS.map(c => c.cmd).join(" · ");
  }
}

function handleSlashSubmit(draft) {
  hideSlashMenu();
  const trimmed = draft.trim();
  if (!trimmed.startsWith("/")) return { handled: false, prompt: draft };
  const [cmdRaw, ...restParts] = trimmed.split(/\s+/);
  const cmd = cmdRaw.toLowerCase();
  const rest = restParts.join(" ").trim();
  if (["/auto", "/code", "/plan", "/chat"].includes(cmd)) {
    const target = cmd.slice(1);
    if (!rest) { pickSlashCommand(cmd); return { handled: true, prompt: "" }; }
    if (!hasProject() && ["plan", "code"].includes(target)) { openFolder(); return { handled: true, prompt: "" }; }
    mode.value = target;
    syncComposer();
    return { handled: false, prompt: rest };
  }
  if (SLASH_COMMANDS.some(c => c.cmd === cmd) && !rest) {
    pickSlashCommand(cmd);
    return { handled: true, prompt: "" };
  }
  if (cmd === "/test" && rest) {
    if (!hasProject()) { openFolder(); return { handled: true, prompt: "" }; }
    mode.value = "code";
    syncComposer();
    if (!byId("verify").disabled) byId("verify").checked = true;
    return { handled: false, prompt: rest };
  }
  return { handled: false, prompt: draft };
}

promptField.addEventListener("input", renderSlashMenu);
byId("prompt").onkeydown = event => {
  if (!byId("slash-menu").hidden && slashMatches.length) {
    if (event.key === "ArrowRight" || event.key === "ArrowDown") {
      event.preventDefault();
      slashIndex = (slashIndex + 1) % slashMatches.length;
      renderSlashMenu();
      return;
    }
    if (event.key === "ArrowLeft" || event.key === "ArrowUp") {
      event.preventDefault();
      slashIndex = (slashIndex - 1 + slashMatches.length) % slashMatches.length;
      renderSlashMenu();
      return;
    }
    if (event.key === "Tab") {
      event.preventDefault();
      pickSlashCommand(slashMatches[slashIndex].cmd);
      return;
    }
    if (event.key === "Escape") {
      event.preventDefault();
      hideSlashMenu();
      return;
    }
  }
  if (event.key === "Enter" && (event.ctrlKey || event.metaKey) && !event.isComposing && !byId("start").disabled) {
    event.preventDefault();
    byId("composer").requestSubmit();
  }
};
const ideas = [
  "Explain the project structure, entry points and how to run the tests.",
  "Review the main code paths for bugs. Cite files and suggest targeted tests.",
  "Plan the smallest safe change for "
];
document.querySelectorAll("#suggestions button").forEach((button, i) => {
  button.onclick = () => {
    if (byId("prompt").value.trim() && !confirm("Replace your draft with this starter?")) return;
    byId("mode").value = "plan";
    syncComposer();
    byId("skill").value = "auto";
    byId("prompt").value = ideas[i];
    byId("prompt").focus();
  };
});
const pinKey = () => "pins:" + (project?.projectPath || "home");
function pinned() {
  try { return new Set(JSON.parse(localStorage.getItem(pinKey()) || "[]")); }
  catch { return new Set(); }
}
function action(title, fn) {
  const b = document.createElement("button");
  b.type = "button";
  b.className = "nav";
  b.textContent = title;
  b.onclick = fn;
  return b;
}
byId("pin").onclick = () => {
  const ids = pinned();
  if (ids.has(selected)) ids.delete(selected); else ids.add(selected);
  localStorage.setItem(pinKey(), JSON.stringify([...ids]));
  historySignature = "";
  byId("pin").textContent = ids.has(selected) ? "Unpin" : "Pin chat";
  void refresh();
};
byId("panel").onclick = () => {
  byId("inspector").hidden = !byId("inspector").hidden;
};
byId("plugins").onclick = () => openSettings("setup-connection");
byId("notes").onclick = () => {
  byId("configure").click();
  byId("memory-note").closest("details").open = true;
  byId("memory-note").focus();
};
byId("review").onclick = () => {
  if (!hasProject()) return openFolder();
  if (byId("prompt").value.trim() && !confirm("Start a new review and replace your draft?")) return;
  byId("new-run").click();
  byId("mode").value = "plan";
  syncComposer();
  byId("skill").value = "auto";
  byId("prompt").value = "Review this project for correctness and missing tests. Cite files and lines.";
  document.body.classList.remove("toggled");
};
function inspector(run) {
  const events = run?.events || [];
  byId("thread-name").hidden = !run || run.mode === "chat";
  byId("thread-name").textContent = run?.prompt || "New chat";
  byId("pin").hidden = !run;
  setPin(run?.id);
  const messages = kind => events.filter(e => e.kind === kind).map(e => e.message);
  byId("agents").textContent = messages("adviser").join("\n\n") || "No adviser results";
  byId("routes").textContent = [...messages("status").filter(m => m.startsWith("Loaded skill")), ...messages("route"), ...messages("tool")].join("\n") || "No activity yet";
  byId("sources").textContent = [...new Set(messages("tool").filter(m => m.startsWith("Read ")))].join("\n") || "No source reads recorded";
  for (const id of ["agents","routes","sources"]) byId(id).parentElement.hidden = byId(id).textContent.startsWith("No ");
  byId("activity").hidden = !events.length;
  const files = (run?.diff || "").split(/^diff --git /m).slice(1);
  byId("files").replaceChildren(...files.map(block => {
    const rows = block.split("\n");
    const name = rows[0].split(" b/").pop();
    const plus = rows.filter(l => l.startsWith("+") && !l.startsWith("+++")).length;
    const minus = rows.filter(l => l.startsWith("-") && !l.startsWith("---")).length;
    return action(name + "   +" + plus + "  −" + minus, () => {
      byId("diff").textContent = "diff --git " + block;
    });
  }));
  byId("details").querySelector("summary").textContent = files.length ? "Edited " + files.length + (files.length === 1 ? " file" : " files") : "Saved patch";
  const outputs = byId("outputs");
  outputs.replaceChildren();
  if (files.length) outputs.append(action("Edited files · " + files.length + "   View changes", () => {
    byId("inspector").hidden = true;
    byId("details").open = true;
    byId("diff").textContent = run.diff;
    byId("details").scrollIntoView();
  }));
  for (const m of messages("browser")) {
    const shot = m.match(/Screenshot ([a-f0-9]{32})$/);
    if (shot) outputs.append(action("View screenshot", () => showScreenshot(shot[1])));
  }
  for (const m of messages("model3d")) {
    try {
      const data = JSON.parse(m);
      for (const f of (data.exported || [])) outputs.append(action(`3D export · ${f}`, () => downloadModelFile(run.id, f)));
    } catch {}
  }
  const drafted = messages("workflow_draft").at(-1);
  if (drafted && !byId("desktop-form").hidden) {
    try {
      const draft = JSON.parse(drafted);
      if (draft?.script) {
        outputs.append(action("Review drafted workflow", () => {
          byId("workflow-script").value = draft.script;
          byId("workflow-script").dispatchEvent(new Event("input"));
          byId("workflow").open = true;
          openSettings("desktop-bind");
          byId("desktop-status").textContent = (draft.warnings || []).join(" ") || "Review every drafted step and bind the window before approving.";
        }));
      }
    } catch {}
  }
  if (run && !active.has(run.status)) outputs.append(action("Export chat", () => byId("export-run").click()));
  if (!outputs.childNodes.length) outputs.textContent = "No outputs yet";
}
byId("prompt").addEventListener("keydown", event => {
  if (event.key !== "Enter" || event.shiftKey || event.ctrlKey || event.metaKey || event.isComposing) return;
  event.preventDefault();
  if (!byId("steer").hidden) byId("steer").click();
  else if (!byId("start").disabled) byId("composer").requestSubmit();
});

function setPin(id) {
  const on = pinned().has(id);
  byId("pin").setAttribute("aria-pressed", String(on));
  byId("pin").title = on ? "Unpin chat" : "Pin chat";
}
function openSettings(section) {
  byId("options-dialog").close();
  settings.showModal();
  if (section) {
    const group = byId(section).closest("details");
    group.open = true;
    if (group.id !== "setup-connection") group.scrollIntoView({block:"start"});
    else settings.scrollTop = 0;
  } else settings.scrollTop = 0;
}
function openFolder(path = "") {
  if (sending || active.has(currentStatus)) {
    notice.textContent = "Stop the current request or wait for it to finish before switching folders.";
    return;
  }
  byId("folder-path").value = path;
  byId("folder-error").textContent = "";
  folder.showModal();
  byId("folder-path").focus();
}
function loadProject(info) {
  byId("repository").textContent = hasProject() ? info.repository : "Open folder";
  byId("project-trigger").title = info.projectPath || "Open folder";
  byId("browse").hidden = !info.picker;
  byId("jobs-panel").hidden = !hasProject();
  byId("notes").hidden = !hasProject();
  byId("review").hidden = !hasProject();
  let paths = [];
  try {
    paths = JSON.parse(sessionStorage.getItem("recent-projects") || "[]");
    if (info.projectPath && info.projectKind !== "demo") {
      paths = [info.projectPath, ...paths.filter(path => path !== info.projectPath)].slice(0,6);
      sessionStorage.setItem("recent-projects", JSON.stringify(paths));
    }
  } catch { paths = []; }
  byId("projects").hidden = !paths.length;
  byId("recent-projects").replaceChildren(...paths.map(path => {
    const item = action(path.split(/[\\/]/).pop(), () => openFolder(path));
    item.title = path;
    item.setAttribute("aria-current", String(path === info.projectPath));
    return item;
  }));
  if (!info.projectKind) {
    byId("folder-error").textContent = "Restart PavilionAgent with the new launcher to open folders.";
    notice.textContent = "This server is running the previous version. Reopen PavilionAgent with the new launcher.";
  }
}
for (const name of ["open-folder","project-trigger","pick-start"]) byId(name).onclick = () => openFolder();
byId("cancel-folder").onclick = () => folder.close();
byId("browse").onclick = async () => {
  byId("browse").disabled = byId("open-project").disabled = true;
  byId("folder-error").textContent = "";
  try {
    const result = await api("/api/projects/pick", {});
    if (result.path) byId("folder-path").value = result.path;
  } catch (error) { byId("folder-error").textContent = error.message; }
  finally { byId("browse").disabled = byId("open-project").disabled = false; }
};
byId("folder-form").onsubmit = async event => {
  event.preventDefault();
  if (promptField.value.trim() && !confirm("Switch projects and discard this unsent draft?")) return;
  const button = byId("open-project");
  button.disabled = byId("browse").disabled = true;
  button.textContent = "Opening…";
  byId("folder-error").textContent = "";
  try {
    await api("/api/projects/open", {path: byId("folder-path").value.trim()});
    location.reload();
  } catch (error) {
    byId("folder-error").textContent = error.message;
    button.textContent = "Open project";
    button.disabled = byId("browse").disabled = false;
  }
};
byId("search-chats").onclick = () => {
  const field = byId("history-search");
  field.hidden = !field.hidden;
  if (field.hidden) {
    field.value = "";
    void refresh();
  } else field.focus();
};
byId("customize").onclick = () => byId("options-dialog").showModal();
byId("options-done").onclick = () => byId("options-dialog").close();
byId("go-screen").onclick = () => openSettings("screen-share");
byId("go-mcp").onclick = () => openSettings("mcp-form");
byId("go-audio").onclick = () => openSettings("audio-settings");
byId("model-start").onclick = byId("select-model").onclick = () => openSettings("setup-connection");
byId("close-panel").onclick = () => { byId("inspector").hidden = true; };
byId("more-activity").onclick = () => { byId("inspector").hidden = false; };
byId("more-actions").onclick = () => byId("more-actions").hidePopover();
byId("copy").onclick = async () => {
  try {
    await navigator.clipboard.writeText(renderedRun.answer);
    byId("copied").textContent = "Copied";
  } catch { byId("copied").textContent = "Select the reply to copy."; }
  setTimeout(() => { byId("copied").textContent = ""; }, 1800);
};
settings.onclose = () => {
  byId("api-key").value = "";
  byId("mcp-token").value = "";
  if (!byId("keep-screen").checked || byId("assistant-dock").hidden) byId("screen-stop").click();
  syncComposer();
  rememberProvider();
  promptField.focus();
};
document.addEventListener("keydown", event => {
  if (event.key === "Escape" && !document.querySelector("dialog[open]")) {
    byId("inspector").hidden = true;
    if (matchMedia("(max-width: 760px)").matches) document.body.classList.remove("toggled");
  }
});
function rememberProvider() {
  // Only identifiers, never credentials or consent. Kept for this tab on folder switches.
  try {
    sessionStorage.setItem("provider-choice", JSON.stringify({
      provider: provider.value, model: byId("model").value.trim(), id: byId("active-connection").value,
    }));
  } catch { /* Browser storage may be unavailable. */ }
}
