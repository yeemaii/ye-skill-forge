"""Shared parsing and validation helpers for skill packages."""

import json
import posixpath
import re
from pathlib import Path
from urllib.parse import unquote

import yaml


PACKAGE_TYPES = ("skill-package", "skill-family")
TARGET_ALIASES = {"openai": "codex", "claude": "claude-code", "agent-skills-compatible": "generic", "vscode": "generic"}
TARGETS = ("codex", "claude-code", "generic", *TARGET_ALIASES)
NAME_PATTERN = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
MATURITY_TIERS = {"scaffold", "production", "library", "governed"}
LARGE_ENTRYPOINT_TOKEN_LIMIT = 4000
GENERATED_DIRS = {"reports", "dist", ".git", "__pycache__", ".codex", ".ye", ".venv", "venv", "env", ".pytest_cache", ".mypy_cache", ".idea", ".vscode"}
LOCAL_FILES = {".DS_Store", "Thumbs.db", "desktop.ini", ".coverage"}
ENV_TEMPLATES = {".env.example", ".env.sample", ".env.template"}
CONTRACT_SECTION_TERMS = {
    "workflow": ("workflow", "工作流", "流程", "步骤", "生命周期", "做法", "执行", "方法", "处理", "工作模式", "工作方式", "创建"),
    "input-output": ("input", "output", "输入", "输出", "交付", "契约", "产物", "格式", "材料"),
    "boundaries": ("bound", "scope", "exclusion", "边界", "范围", "非目标", "门禁", "适用", "限制", "触发", "不适用"),
    "verification": ("quality", "verif", "validation", "check", "done", "success", "质量", "验证", "检查", "证据", "完成标准", "完成条件", "验收", "核对", "成功"),
}
FRONTMATTER_PATTERN = re.compile(
    r"\A---[ \t]*\r?\n(?P<yaml>.*?)\r?\n---[ \t]*(?:\r?\n|\Z)",
    re.DOTALL,
)
TEMPLATE_PLACEHOLDERS = (
    "skill_name",
    "job_description",
    "workflow_steps",
    "input_description",
    "output_format",
    "output_format_example",
    "output_example",
    "exclusions",
    "quality_standards",
    "references",
    "architecture_description",
    "agent_definitions",
    "configuration_options",
    "root_problem",
    "target_user",
    "user_result",
    "reusable_method",
    "materials",
    "tools",
    "permissions",
    "trigger_examples",
    "near_neighbors",
    "success_signals",
    "composition_contract",
)
PLACEHOLDER_PATTERN = re.compile(r"\{(?:" + "|".join(TEMPLATE_PLACEHOLDERS) + r")\}")
DRAFT_FIELDS = {
    "job": "待明确要完成的任务。",
    "workflow_steps": "待补充实际执行步骤。",
    "input_description": "待明确输入",
    "output_format": "待明确输出",
    "success_signals": "待补充可检查的验收标准。",
}
SCAFFOLD_MARKERS = (
    *DRAFT_FIELDS.values(),
    "待作者明确",
    "待从真实材料",
    "有代表性的输出示例。",
    "只在引用能解决真实歧义时加入。",
)


def estimate_tokens(text):
    """Estimate BPE token count for mixed CJK and ASCII/Latin text."""
    cjk = sum(
        1
        for ch in text
        if "\u4e00" <= ch <= "\u9fff"
        or "\u3000" <= ch <= "\u303f"
        or "\uff00" <= ch <= "\uffef"
    )
    other = len(text) - cjk
    return max(1, int(cjk * 1.2 + other / 4))


def resolve_skill_dir(skill_path):
    path = Path(skill_path).expanduser()
    if not path.is_absolute():
        path = Path.cwd() / path
    path = path.resolve()
    if not path.is_dir():
        raise FileNotFoundError(f"Skill directory not found: {path}")
    return path


def load_skill(skill_path):
    root = resolve_skill_dir(skill_path)
    skill_file = root / "SKILL.md"
    if not skill_file.is_file():
        raise FileNotFoundError(f"SKILL.md not found in {root}")

    text = skill_file.read_text(encoding="utf-8-sig")
    match = FRONTMATTER_PATTERN.match(text)
    if not match:
        raise ValueError("SKILL.md must start with a YAML frontmatter block")

    metadata = yaml.safe_load(match.group("yaml"))
    if not isinstance(metadata, dict):
        raise ValueError("SKILL.md frontmatter must be a YAML mapping")
    return root, skill_file, metadata, match.group("yaml"), text[match.end():]


def validate_skill(skill_path):
    findings = []

    def add(severity, code, message):
        findings.append({"severity": severity, "code": code, "message": message})

    try:
        root, skill_file, metadata, _frontmatter, body = load_skill(skill_path)
    except (FileNotFoundError, ValueError, yaml.YAMLError) as exc:
        add("error", "skill-file", str(exc))
        return findings

    name = metadata.get("name")
    if not isinstance(name, str) or len(name) > 64 or not NAME_PATTERN.fullmatch(name):
        add("error", "name", "Frontmatter name must be 1-64 lowercase letters or digits separated by single hyphens.")

    description = metadata.get("description")
    if not isinstance(description, str) or not description.strip():
        add("error", "description", "Frontmatter description must be a non-empty string.")
    elif len(description.strip()) < 20:
        add("warning", "description-short", "Description is very short; clarify the job and when to use this skill.")
    elif len(description) > 1024:
        add("warning", "description-long", "Description exceeds 1024 characters and may be difficult to route reliably.")

    if not body.strip():
        add("error", "empty-body", "SKILL.md has no instructions after frontmatter.")
    if PLACEHOLDER_PATTERN.search(body):
        add("info", "template-token-review", "Template-shaped tokens are present; review whether they are intended input placeholders or unfinished scaffold content.")
    scaffold_hits = [marker for marker in SCAFFOLD_MARKERS if marker in body]
    if scaffold_hits:
        add("warning", "scaffold-content", "Generated scaffold still contains generic guidance; replace it with the target domain method before calling the Skill complete.")

    estimated_tokens = estimate_tokens(skill_file.read_text(encoding="utf-8-sig"))
    if estimated_tokens > LARGE_ENTRYPOINT_TOKEN_LIMIT:
        add("warning", "large-entrypoint", f"SKILL.md is about {estimated_tokens} tokens; move deferred detail into references.")

    manifest_file = root / "manifest.json"
    if manifest_file.exists():
        try:
            manifest = json.loads(manifest_file.read_text(encoding="utf-8-sig"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            add("error", "manifest-json", f"manifest.json is not valid JSON: {exc}")
        else:
            if not isinstance(manifest, dict):
                add("error", "manifest-shape", "manifest.json must contain a JSON object.")
            else:
                if name and manifest.get("name") != name:
                    add("error", "manifest-name", "manifest.json name must match SKILL.md frontmatter.")
                if not manifest.get("version"):
                    add("warning", "manifest-version", "manifest.json has no version.")
                if "maturity_tier" in manifest and manifest.get("maturity_tier") not in MATURITY_TIERS:
                    add("error", "manifest-maturity-tier", f"manifest.json maturity_tier must be one of: {', '.join(sorted(MATURITY_TIERS))}.")
                if "design" in manifest:
                    design = manifest["design"]
                    if not isinstance(design, dict):
                        add("error", "design-shape", "manifest.design must be an object.")
                    else:
                        if (not scaffold_hits and manifest.get("created_by") == "ye-skill-forge"
                                and manifest.get("status") == "draft" and not design.get("reusable_method")):
                            add("warning", "scaffold-content", "Draft has no recorded domain method. Check the workflow and fill in the missing decisions.")
                        if design.get("root_confirmed") is not True:
                            add("warning", "intent-unconfirmed", "Root problem is provisional; this is an authoring scaffold, not a confirmed design.")
                        for field in ("root_problem", "user_result", "triggers", "near_neighbors", "success_signals"):
                            if not design.get(field):
                                add("warning", "design-missing", f"manifest.design.{field} lacks concrete design evidence.")
                if "package_type" in manifest and manifest.get("package_type") not in PACKAGE_TYPES:
                    add("error", "package-type", "manifest.json package_type must be skill-package or skill-family.")

    package_file = root / "package.json"
    if package_file.exists():
        try:
            package_data = json.loads(package_file.read_text(encoding="utf-8-sig"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            add("error", "package-json", f"package.json is not valid JSON: {exc}")
        else:
            if not isinstance(package_data, dict):
                add("error", "package-shape", "package.json must contain a JSON object.")
            elif "package_type" in package_data and package_data.get("package_type") not in PACKAGE_TYPES:
                add("error", "package-type", "package.json package_type must be skill-package or skill-family.")

    interface_file = root / "agents" / "interface.yaml"
    if interface_file.exists():
        try:
            interface = yaml.safe_load(interface_file.read_text(encoding="utf-8-sig"))
        except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
            add("error", "interface-yaml", f"agents/interface.yaml is not valid YAML: {exc}")
        else:
            if not isinstance(interface, dict) or not isinstance(interface.get("interface"), dict):
                add("error", "interface-shape", "agents/interface.yaml must contain an interface mapping.")
            else:
                interface_fields = interface["interface"]
                for field in ("display_name", "short_description", "default_prompt"):
                    if not interface_fields.get(field):
                        add("error", "interface-field", f"agents/interface.yaml is missing interface.{field}.")

                compatibility = interface.get("compatibility")
                if compatibility is not None:
                    if not isinstance(compatibility, dict):
                        add("error", "compatibility-shape", "compatibility must be a mapping.")
                        compatibility = {}
                    if not compatibility.get("canonical_format"):
                        add("error", "compatibility-format", "compatibility.canonical_format is required when compatibility metadata is present.")
                    targets = compatibility.get("adapter_targets")
                    if not isinstance(targets, list) or not targets or any(not isinstance(item, str) or not item.strip() for item in targets):
                        add("error", "compatibility-targets", "compatibility.adapter_targets must be a non-empty list.")
                        targets = []
                    activation = compatibility.get("activation")
                    if not isinstance(activation, dict) or not activation.get("mode"):
                        add("error", "compatibility-activation", "compatibility.activation.mode is required.")
                    execution = compatibility.get("execution", {})
                    if not isinstance(execution, dict):
                        execution = {}
                    if execution.get("context") not in {"inline", "fork"}:
                        add("error", "compatibility-context", "compatibility.execution.context must be inline or fork.")
                    if execution.get("shell") not in {"bash", "powershell", "environment"}:
                        add("error", "compatibility-shell", "compatibility.execution.shell must be environment, bash or powershell.")
                    trust = compatibility.get("trust", {})
                    if not isinstance(trust, dict):
                        trust = {}
                    if trust.get("source_tier") not in {"local", "managed", "plugin", "remote"}:
                        add("error", "compatibility-source", "compatibility.trust.source_tier is invalid or missing.")
                    if trust.get("remote_inline_execution") not in {"forbid", "allow"}:
                        add("error", "compatibility-inline-execution", "compatibility.trust.remote_inline_execution must be forbid or allow.")
                    if not trust.get("remote_metadata_policy"):
                        add("error", "compatibility-metadata-policy", "compatibility.trust.remote_metadata_policy is required.")
                    degradation = compatibility.get("degradation", {})
                    if not isinstance(degradation, dict):
                        degradation = {}
                    for target in targets:
                        if target not in degradation:
                            add("error", "compatibility-degradation", f"No degradation strategy is declared for {target}.")

    if not any(item["severity"] == "error" for item in findings):
        add("info", "valid", f"Skill structure is valid: {skill_file}")
    return findings


def _normalize_resolved_path(path):
    """Strip Windows extended-length prefix for consistent lexical subpath checks."""
    text = str(Path(path).resolve())
    if text.startswith("\\\\?\\UNC\\"):
        return Path("\\\\" + text[8:])
    if text.startswith("\\\\?\\"):
        return Path(text[4:])
    return Path(text)


def is_within(path, parent):
    """Return whether a resolved path is equal to or below another path."""
    try:
        _normalize_resolved_path(path).relative_to(_normalize_resolved_path(parent))
        return True
    except ValueError:
        return False


def iter_source_files(root):
    """Yield (absolute_path, relative_path) for package source files inside root."""
    root = Path(root).resolve()
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        rel = path.relative_to(root)
        if any(part in GENERATED_DIRS or part.endswith(".pyc") for part in rel.parts):
            continue
        if rel.name in LOCAL_FILES or ((rel.name == ".env" or rel.name.startswith(".env.")) and rel.name not in ENV_TEMPLATES):
            continue
        if path.is_symlink() or root not in path.resolve().parents:
            raise ValueError(f"源文件不能通过链接超出包边界: {rel}")
        yield path, rel


def _markdown_destinations(text):
    """Resolve inline and reference links in the document that defines them."""
    # Examples in fenced blocks or inline code are data, not dependencies.
    text = re.sub(r"(?ms)^ {0,3}(`{3,}|~{3,})[^\n]*\n.*?^ {0,3}\1[`~]*[ \t]*$", "", text)
    text = re.sub(r"(`+)[^`\n]*\1", "", text)
    definitions = {}

    def label(value):
        return " ".join(value.split()).casefold()

    def collect(match):
        definitions.setdefault(label(match[1]), match[2])
        return ""

    # Only references used in the prose make a definition a dependency.
    definition = r"(?m)^ {0,3}\[([^\[\]\n]+)\]:[ \t]*(?:\n[ \t]*)?(<[^>\n]*>|\S+)[^\n]*$"
    text = re.sub(definition, collect, text)
    link = (
        r"(?<!\\)\[([^\[\]\n]*)\]"            # [caption] alone is a shortcut reference
        r"(?:\(((?:[^()\n]|\([^()\n]*\))*)\)"  # (destination), including a pair of parentheses
        r"|\[([^\[\]\n]*)\])?"                # [label] or []
    )
    for match in re.finditer(link, text):
        caption, inline, reference = match.groups()
        if inline is not None:
            yield inline
        elif destination := definitions.get(label(reference or caption)):
            yield destination


def check_local_links(files, entrypoints):
    """Follow relative Markdown links from active entrypoints within the actual file set."""
    sources = {rel.as_posix(): path for path, rel in files}
    pending = [name for name in entrypoints if name in sources]
    visited = set()
    while pending:
        name = pending.pop()
        if name in visited:
            continue
        visited.add(name)
        text = sources[name].read_text(encoding="utf-8-sig", errors="replace")
        for link in _markdown_destinations(text):
            target = re.split(r"""[?#]|\s+["']""", link.strip(), maxsplit=1)[0].strip("<>")
            if not target or re.match(r"^(?:[a-zA-Z][\w+.-]*:|/)", target):
                continue
            rel = posixpath.normpath(posixpath.join(posixpath.dirname(name), unquote(target).replace("\\", "/")))
            if rel not in sources:
                if rel == "." or any(path.startswith(rel + "/") for path in sources):
                    continue
                raise ValueError(f"{name} 引用了交付包中缺失的文件 {rel}，请核对路径和 source_entries")
            if rel.lower().endswith((".md", ".markdown")):
                pending.append(rel)


def extract_markdown_headings(body):
    """Extract markdown heading texts from a SKILL.md body."""
    return [heading.strip() for heading in re.findall(r"(?m)^#{1,6}[ \t]+(.+)$", body)]


def match_contract_section(headings, area):
    """Return whether any extracted heading matches the canonical contract section area."""
    terms = CONTRACT_SECTION_TERMS[area]
    return any(term in heading.lower() for heading in headings for term in terms)
