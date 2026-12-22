"""Local task matching. Only prioritize capabilities already granted by the launcher."""
import re

RULES = {
    "sculta-3d": r"\b(sculta|3d\s*(?:model(?:ing)?|cad|mesh|print\w*|render\w*|object|scene|part)|cad model|mesh export|glb|stl|3mf|step file)\b",
    "gta-workbook": r"\b(excel|xlsx|workbook|spreadsheet|incident rows?)\b",
    "visual-qa": r"\b(browser|playwright|chromium|viewport|screenshot|dashboard|responsive|layout|visual qa|mobile ui)\b",
    "debug": r"\b(bug|fix|debug|regression|crash\w*|error\w*|failing|broken|traceback)\b|பிழை",
    "performance": r"\b(optimi[sz]\w*|performance|slow|latency|memory leak|cpu|bottleneck|faster)\b",
    "refactor": r"\b(refactor\w*|restructure|simplify|clean up|deduplicate)\b",
    "code-review": r"\b(review|audit|pull request|inspect changes)\b",
    "screen-guide": r"\b(my screen|where (?:to|do i) click|screen guide|attached frame)\b",
    "mixed-language": r"[\u0b80-\u0bff]|\b(tamil|tanglish|pannu\w*|venum|sollu\w*|maath\w*|seri)\b",
}

_READ_ONLY_VERBS = re.compile(
    r"^\s*(?:explain|describe|summari[sz]e|list|locate|find|search|inspect|review|audit|check|show|read|"
    r"what (?:is|are|does)|how (?:does|do|to)|why (?:is|does)|where (?:is|are)|which|tell me about|"
    r"plan\b(?!\s+(?:and|then)\s+(?:implement|build|fix|edit|write|create|apply))|"
    r"பட்டியலிடு|விளக்கு|சுருக்கமாக)\b",
    re.I,
)
_EDIT_INTENT = re.compile(
    r"\b(?:fix|edit|change|modify|update|patch|implement|create|add|write|rewrite|refactor|rename|delete|remove|"
    r"build|make|repair|solve|complete|upgrade|convert|replace|integrate|Wire|wire up|enable|disable|support|"
    r"pannu\w*|maath\w*|podu\w*|kodu\w*)\b|மாற்று|சரி\s*செய்|உருவாக்கு|சேர்|நீக்கு|எழுது|திருத்து",
    re.I,
)
_CHAT_ONLY = re.compile(
    r"^\s*(?:who are you|what is your name|what(?:'s| is) your name|what can you do|how are you|"
    r"thank you|thanks|ok|okay|cool|great|nice|bye|goodbye|good night|see you|"
    r"நீ யாரு|உன் பெயர் என்ன|என்ன செய்ய முடியும்)\b",
    re.I,
)
_FILE_OR_REPO = re.compile(
    r"(?:[\w/-]+\.(?:py|js|ts|tsx|jsx|html|css|json|md|yml|yaml|toml|sql|ps1|sh|txt)\b|"
    r"\b(?:repo\w*|project|codebase|file|files|function|class|module|test|tests|bug|error|patch|diff|git|worktree|branch)\b)",
    re.I,
)


def infer_mode(prompt: str, *, has_project: bool = False, image: bool = False, has_sculta: bool = False, has_browser: bool = False, has_desktop: bool = False) -> tuple[str, str]:
    """Automatically choose between chat, read-only plan, and isolated code modes."""
    text = (prompt or "").strip()
    is_3d = has_sculta and "sculta-3d" in choose(text, "auto", image)
    if (has_browser or has_desktop) and re.search(r"\b(?:browser|website|webpage|url|navigate|open (?:chrome|edge|firefox|notepad|calculator|paint)|click|type on screen|screen|computer)\b", text, re.I):
        return "plan", "Detected browser or computer request; using enabled interaction tools."
    if not has_project:
        if is_3d:
            return "plan", "Detected 3D modeling request with Sculta tools enabled."
        return "chat", "No project folder open; running in assistant chat."
    if not text:
        return "plan", "Empty prompt routed to read-only inspection."
    if _CHAT_ONLY.search(text) and not _FILE_OR_REPO.search(text) and not is_3d:
        return "chat", "Conversational assistant request."
    # Check read-only framing vs explicit mutation/implementation verbs.
    has_edit = bool(_EDIT_INTENT.search(text))
    read_only_lead = bool(_READ_ONLY_VERBS.search(text))
    # Explicit read-only request unless it also clearly asks to perform an edit/fix.
    if read_only_lead and not re.search(
        r"\b(?:fix|edit|patch|implement|refactor|create|write|modify|update|delete|rename|repair|solve)\b|"
        r"மாற்று|சரி\s*செய்|உருவாக்கு|எழுது",
        text,
        re.I,
    ):
        return "plan", "Read-only explanation, review, or analysis request."
    if is_3d and not _FILE_OR_REPO.search(text):
        return "plan", "Detected 3D geometry/CAD request; running Sculta tools without modifying repo files."
    if has_edit:
        return "code", "Detected implementation or edit task; using isolated worktree."
    if image:
        return "plan", "Attached screenshot with open project; analyzing in read-only mode."
    if _FILE_OR_REPO.search(text):
        return "plan", "Repository inquiry; inspecting workspace in read-only mode."
    return "chat", "General assistant inquiry."


def choose(prompt, skill="auto", image=False):
    if skill != "auto":
        return [skill] if skill else []
    matches = ["screen-guide"] if image else []
    matches.extend(name for name, pattern in RULES.items() if name not in matches and re.search(pattern, prompt, re.I))
    picked = matches[:2]
    if "mixed-language" in matches and "mixed-language" not in picked:
        picked.append("mixed-language")
    return picked


def prioritize(tools, prompt, skills):
    preferred = []
    if "screen-guide" in skills:
        preferred.extend(["mark_frame", "draft_desktop_workflow"])
    if "visual-qa" in skills:
        preferred.extend(["inspect_local_page", "test_local_browser"])
    if "sculta-3d" in skills:
        preferred.extend(["sculta_spec", "sculta_eval", "sculta_inspect", "discover_mcp", "call_mcp_tool"])
    if re.search(r"\bmcp\b", prompt, re.I):
        preferred.extend(["discover_mcp", "list_resources", "read_resource", "get_mcp_prompt", "call_mcp_tool"])
    preferred.extend(["find_context", "read_file", "worktree_diff"])
    if "debug" in skills or "performance" in skills:
        preferred.append("run_checks")
    order = {name: i for i, name in enumerate(preferred)}
    tools.sort(key=lambda t: order.get(t["function"]["name"], len(order)))
    return [t["function"]["name"] for t in tools if t["function"]["name"] in order]
