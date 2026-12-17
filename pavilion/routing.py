"""Local task matching. Only prioritize capabilities already granted by the launcher."""
import re

RULES = {
    "gta-workbook": r"\b(excel|xlsx|workbook|spreadsheet|incident rows?)\b",
    "visual-qa": r"\b(browser|playwright|chromium|viewport|screenshot|dashboard|responsive|layout|visual qa|mobile ui)\b",
    "debug": r"\b(bug|fix|debug|regression|crash\w*|error\w*|failing|broken|traceback)\b|பிழை",
    "performance": r"\b(optimi[sz]\w*|performance|slow|latency|memory leak|cpu|bottleneck|faster)\b",
    "refactor": r"\b(refactor\w*|restructure|simplify|clean up|deduplicate)\b",
    "code-review": r"\b(review|audit|pull request|inspect changes)\b",
    "screen-guide": r"\b(my screen|where (?:to|do i) click|screen guide|attached frame)\b",
    "mixed-language": r"[\u0b80-\u0bff]|\b(tamil|tanglish|pannu\w*|venum|sollu\w*)\b",
}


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
    if re.search(r"\bmcp\b", prompt, re.I):
        preferred.extend(["list_resources", "read_resource"])
    preferred.extend(["find_context", "read_file"])
    if "debug" in skills or "performance" in skills:
        preferred.append("run_checks")
    order = {name: i for i, name in enumerate(preferred)}
    tools.sort(key=lambda t: order.get(t["function"]["name"], len(order)))
    return [t["function"]["name"] for t in tools if t["function"]["name"] in order]
