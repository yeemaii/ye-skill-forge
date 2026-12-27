"""Render and safely persist Agent Skills-compatible packages."""

import json
import re
import shutil
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import yaml

from core.intent import build_intent_model, unique_lines
from core.skill_utils import DRAFT_FIELDS, NAME_PATTERN, TARGET_ALIASES, TARGETS


def load_template(template_name):
    if template_name not in {"minimal", "standard", "advanced"}:
        raise ValueError(f"Unknown template: {template_name}")
    template_path = Path(__file__).parent.parent / "templates" / f"{template_name}.md"
    return template_path.read_text(encoding="utf-8")


def _example_block(data):
    """Choose a fence outside the literal example, preserving its whitespace."""
    example = data.get("output_example")
    if example is None or example == "":
        return ""
    text = str(example)
    width = max((len(run) for run in re.findall(r"`+", text)), default=0)
    fence = "`" * max(3, width + 1)
    language = data.get("output_format_example") or "text"
    newline = "" if text.endswith("\n") else "\n"
    return f"{fence}{language}\n{text}{newline}{fence}"


def generate_skill(skill_data, template_type="standard", *, intent=None):
    intent = intent or build_intent_model(skill_data)
    template = load_template(template_type)
    workflow_steps = skill_data.get("workflow_steps", [])
    if isinstance(workflow_steps, list):
        workflow_text = "\n".join(f"{i + 1}. {step}" for i, step in enumerate(workflow_steps))
    else:
        workflow_text = str(workflow_steps)

    def as_lines(value, fallback=""):
        return "\n".join(f"- {item}" for item in unique_lines(value)) or fallback

    def as_inline(value, fallback=""):
        return "；".join(" ".join(item.split()) for item in unique_lines(value)) or fallback

    combined_signals = unique_lines(intent["success_signals"], skill_data.get("quality_standards"))
    limits = unique_lines(intent["boundaries"], intent["constraints"])
    permissions = intent["permissions"]
    references = unique_lines(skill_data.get("references")) if "{references}" in template else []

    values = {
        "{skill_name}": skill_data.get("display_name") or skill_data.get("name", "New Skill"),
        "{job_description}": intent["recurring_job"] or DRAFT_FIELDS["job"],
        "{workflow_steps}": workflow_text or DRAFT_FIELDS["workflow_steps"],
        "{input_description}": as_inline(intent["inputs"], DRAFT_FIELDS["input_description"]),
        "{output_format}": as_inline(intent["outputs"], DRAFT_FIELDS["output_format"]),
        "{output_example}": _example_block(skill_data),
        "{exclusions}": as_lines([item for item in limits if item not in permissions]),
        "{references}": as_lines(references),
        "{architecture_description}": skill_data.get("architecture"),
        "{agent_definitions}": skill_data.get("agents"),
        "{configuration_options}": skill_data.get("configuration"),
        "{root_problem}": skill_data.get("root_problem"),
        "{target_user}": intent["target_user"],
        "{user_result}": skill_data.get("user_result"),
        "{reusable_method}": skill_data.get("reusable_method") or intent["reusable_method"],
        "{materials}": as_inline([item for item in intent["materials"] if item not in references]),
        "{tools}": as_inline(intent["tools"]),
        "{permissions}": as_inline(permissions),
        "{trigger_examples}": as_lines(intent["triggers"]),
        "{near_neighbors}": as_lines(intent["near_neighbors"]),
        "{success_signals}": as_lines(combined_signals, DRAFT_FIELDS["success_signals"]),
        "{composition_contract}": skill_data.get("composition_contract"),
    }

    if values["{user_result}"] == values["{output_format}"]:
        values["{user_result}"] = None
    if values["{root_problem}"] == values["{job_description}"]:
        values["{root_problem}"] = None

    # A list item or standalone template paragraph owns its labels and code fences.
    # Omit it when its field is absent, before interpolating any user content.
    empty = {key for key, value in values.items() if value is None or not str(value).strip()}

    def has_content(unit):
        return not any(key in unit for key in empty)

    blocks = []
    for block in template.split("\n\n"):
        if block.startswith("- "):
            block = "\n".join(line for line in block.splitlines() if has_content(line))
        if block.strip() and has_content(block):
            blocks.append(block)
    template = "\n\n".join(blocks)

    def replace_placeholder(match):
        placeholder = match.group(0)
        if placeholder not in values:
            raise ValueError(f"Unknown template placeholder: {placeholder}")
        return str(values[placeholder]).strip()

    # Substitute once in the template so inserted user content stays literal.
    template = re.sub(r"\{[a-z_]+\}", replace_placeholder, template)
    return template.strip() + "\n"


def generate_frontmatter(skill_data, *, version="1.0.0"):
    name = skill_data.get("name", "")
    if len(name) > 64 or not NAME_PATTERN.fullmatch(name):
        raise ValueError("Skill name must be 1-64 lowercase letters or digits separated by single hyphens")
    description = " ".join(str(skill_data.get("description", "")).split())
    if not description:
        raise ValueError("A non-empty skill description is required")
    author = str(skill_data.get("author") or "").strip() or str(skill_data.get("owner") or "").strip() or "Unspecified"
    return (
        "---\n"
        f"name: {name}\n"
        f"description: {json.dumps(description, ensure_ascii=False)}\n"
        "metadata:\n"
        f"  author: {json.dumps(author, ensure_ascii=False)}\n"
        f"  version: {json.dumps(version)}\n"
        "---\n\n"
    )


def generate_manifest(skill_data, *, intent=None):
    now = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    intent = intent or build_intent_model(skill_data)
    targets = skill_data.get("target_platforms")
    if targets is None:
        targets = ["generic"]
    if not isinstance(targets, list) or not targets or any(
        not isinstance(target, str) or target not in TARGETS for target in targets
    ):
        raise ValueError("target_platforms 必须是非空的已支持目标列表")
    targets = list(dict.fromkeys(TARGET_ALIASES.get(target, target) for target in targets))

    design = {key: intent[key] for key in (
        "root_problem", "root_confirmed", "user_result", "target_user", "recurring_job",
        "inputs", "outputs", "boundaries", "reusable_method", "materials", "tools", "permissions",
        "evidence", "triggers", "near_neighbors", "success_signals", "constraints", "composition",
        "assumptions", "missing", "readiness", "next_action",
    )}
    design["pattern"] = skill_data.get("design_pattern") or intent["design_pattern"]
    design["tension"] = skill_data.get("tension", "")
    return {
        "schema_version": "2.0",
        "name": skill_data.get("name", ""),
        "version": "1.0.0",
        "description": " ".join(str(skill_data.get("description", "")).split()),
        "owner": str(skill_data.get("owner") or "").strip() or str(skill_data.get("author") or "").strip() or "Unspecified",
        "updated_at": now,
        "status": "draft",
        "maturity_tier": skill_data.get("maturity_tier", "scaffold"),
        "review_cadence": "as-needed",
        "license": skill_data.get("license", ""),
        "created_by": "ye-skill-forge",
        "template": skill_data.get("template", "standard"),
        "target_format": "agent-skills-compatible",
        "target_platforms": targets,
        "capabilities": skill_data.get("capabilities", []),
        "design": design,
    }


def generate_interface(skill_data):
    display_name = str(skill_data.get("display_name") or skill_data.get("name", "New Skill"))
    job = " ".join(str(skill_data.get("job", "完成所述任务")).split())
    return {
        "compatibility": {
            "canonical_format": "agent-skills",
            "adapter_targets": ["codex", "claude-code", "generic"],
            "delivery": {"default_artifact": "portable-source", "target_adaptation": "on-request"},
            "activation": {"mode": "manual", "paths": []},
            "execution": {"context": "inline", "shell": skill_data.get("shell", "environment")},
            "trust": {
                "source_tier": "local",
                "remote_inline_execution": "forbid",
                "remote_metadata_policy": "allow-metadata-only",
            },
            "degradation": {
                "codex": "完整 Skill 目录和可选 openai.yaml；安装与行为需客户端复测",
                "claude-code": "完整 Skill 目录；由宿主 Agent 顺序读取资源，原生调用需复测",
                "generic": "完整通用目录，可含平台增强文件；原生策略按宿主验证，不依赖子 Agent",
            },
        },
        "interface": {
            "display_name": display_name,
            "short_description": job[:80] or "完成所述任务",
            "default_prompt": f"使用 ${skill_data.get('name', 'skill')} {job.rstrip('。.')}。",
        }
    }


def save_skill(skill_content, manifest, output_dir, interface=None, trigger_cases=None, validator=None):
    """Create a new package atomically; never overwrite an existing target."""
    output_path = Path(output_dir).expanduser()
    if not output_path.is_absolute():
        output_path = Path.cwd() / output_path
    output_path = output_path.resolve()
    if output_path.exists():
        raise FileExistsError(f"Refusing to overwrite existing target: {output_path}")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=f".{output_path.name}-", dir=output_path.parent))
    written = ["SKILL.md", "manifest.json"]
    try:
        with (staging / "SKILL.md").open("w", encoding="utf-8", newline="\n") as stream:
            stream.write(skill_content)
        manifest = dict(manifest)
        manifest.setdefault("created_at", datetime.now(timezone.utc).replace(microsecond=0).isoformat())
        with (staging / "manifest.json").open("w", encoding="utf-8", newline="\n") as stream:
            json.dump(manifest, stream, indent=2, ensure_ascii=False)
            stream.write("\n")
        if interface is not None:
            agents_dir = staging / "agents"
            agents_dir.mkdir()
            with (agents_dir / "interface.yaml").open("w", encoding="utf-8", newline="\n") as stream:
                yaml.safe_dump(interface, stream, allow_unicode=True, sort_keys=False)
            written.append("agents/interface.yaml")
        if trigger_cases:
            (staging / "evals").mkdir()
            with (staging / "evals" / "trigger_cases.json").open("w", encoding="utf-8", newline="\n") as stream:
                json.dump(trigger_cases, stream, indent=2, ensure_ascii=False)
                stream.write("\n")
            written.append("evals/trigger_cases.json")
        if validator is not None:
            validator(staging)
        staging.rename(output_path)
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise

    return tuple(str(output_path / rel) for rel in written)
