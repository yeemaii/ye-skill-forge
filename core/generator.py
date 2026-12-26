"""Render and safely persist Agent Skills-compatible packages."""

import json
import re
import shutil
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import yaml

from core.skill_utils import DRAFT_FIELDS, NAME_PATTERN, TARGET_ALIASES, TARGETS


def load_template(template_name):
    if template_name not in {"minimal", "standard", "advanced"}:
        raise ValueError(f"Unknown template: {template_name}")
    template_path = Path(__file__).parent.parent / "templates" / f"{template_name}.md"
    return template_path.read_text(encoding="utf-8")


def generate_skill(skill_data, template_type="standard"):
    template = load_template(template_type)
    workflow_steps = skill_data.get("workflow_steps", [])
    if isinstance(workflow_steps, list):
        workflow_text = "\n".join(f"{i + 1}. {step}" for i, step in enumerate(workflow_steps))
    else:
        workflow_text = str(workflow_steps)

    def as_lines(value, fallback=""):
        if isinstance(value, list):
            cleaned = [re.sub(r"^\s*[-*]\s+", "", str(item).strip()) for item in value if str(item).strip()]
            text = "\n".join(f"- {item}" for item in cleaned if item)
        else:
            raw = str(value or "").strip()
            if raw:
                items = [re.sub(r"^\s*[-*]\s+", "", line.strip()) for line in raw.splitlines() if line.strip()]
                text = "\n".join(f"- {item}" for item in items if item)
            else:
                text = ""
        return text.strip() or fallback

    def as_inline(value, fallback=""):
        if isinstance(value, list):
            cleaned = [re.sub(r"^\s*[-*]\s+", "", " ".join(str(item).split())).strip() for item in value if str(item).strip()]
            text = "；".join(item for item in cleaned if item)
        else:
            lines = [re.sub(r"^\s*[-*]\s+", "", " ".join(line.split())).strip() for line in str(value or "").splitlines() if line.strip()]
            text = "；".join(line for line in lines if line)
        return text.strip() or fallback

    def merged_signals(signals, quality):
        items = []
        for source in (signals, quality):
            if isinstance(source, list):
                raw_items = source
            elif isinstance(source, str) and source.strip():
                raw_items = source.splitlines()
            else:
                raw_items = []
            for entry in raw_items:
                cleaned = re.sub(r"^\s*[-*]\s+", "", str(entry).strip()).strip()
                if cleaned and cleaned not in items:
                    items.append(cleaned)
        return items

    combined_signals = merged_signals(skill_data.get("success_signals"), skill_data.get("quality_standards"))

    values = {
        "{skill_name}": skill_data.get("display_name") or skill_data.get("name", "New Skill"),
        "{job_description}": skill_data.get("job") or DRAFT_FIELDS["job"],
        "{workflow_steps}": workflow_text or DRAFT_FIELDS["workflow_steps"],
        "{input_description}": as_inline(skill_data.get("input_description"), DRAFT_FIELDS["input_description"]),
        "{output_format}": as_inline(skill_data.get("output_format"), DRAFT_FIELDS["output_format"]),
        "{output_format_example}": skill_data.get("output_format_example") or "text",
        "{output_example}": skill_data.get("output_example"),
        "{exclusions}": as_lines(skill_data.get("exclusions") or skill_data.get("boundaries")),
        "{references}": as_lines(skill_data.get("references")),
        "{architecture_description}": skill_data.get("architecture"),
        "{agent_definitions}": skill_data.get("agents"),
        "{configuration_options}": skill_data.get("configuration"),
        "{root_problem}": skill_data.get("root_problem"),
        "{target_user}": skill_data.get("target_user"),
        "{user_result}": skill_data.get("user_result"),
        "{reusable_method}": skill_data.get("reusable_method"),
        "{materials}": as_inline(skill_data.get("materials")),
        "{tools}": as_inline(skill_data.get("tools")),
        "{permissions}": as_inline(skill_data.get("permissions")),
        "{trigger_examples}": as_lines(skill_data.get("trigger_examples")),
        "{near_neighbors}": as_lines(skill_data.get("near_neighbors")),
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


def generate_manifest(skill_data):
    now = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    intent_model = skill_data.get("_intent_model") if isinstance(skill_data.get("_intent_model"), dict) else {}
    targets = skill_data.get("target_platforms")
    if targets is None:
        targets = ["generic"]
    if not isinstance(targets, list) or not targets or any(
        not isinstance(target, str) or target not in TARGETS for target in targets
    ):
        raise ValueError("target_platforms 必须是非空的已支持目标列表")
    targets = list(dict.fromkeys(TARGET_ALIASES.get(target, target) for target in targets))

    def design_list(value):
        if isinstance(value, (list, tuple)):
            return list(value)
        if value is None or not str(value).strip():
            return []
        return [str(value).strip()]

    inputs = design_list(skill_data.get("inputs") or intent_model.get("inputs") or skill_data.get("input_description"))
    outputs = design_list(skill_data.get("outputs") or intent_model.get("outputs") or skill_data.get("output_format"))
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
        "design": {
            "root_problem": skill_data.get("root_problem") or skill_data.get("job", ""),
            "user_result": skill_data.get("user_result") or skill_data.get("desired_result") or skill_data.get("output_format", ""),
            "target_user": skill_data.get("target_user", ""),
            "recurring_job": skill_data.get("recurring_job") or skill_data.get("job", ""),
            "inputs": inputs,
            "outputs": outputs,
            "boundaries": skill_data.get("boundaries") or skill_data.get("exclusions", []),
            "reusable_method": skill_data.get("reusable_method") or skill_data.get("known_good_method", ""),
            "materials": skill_data.get("materials", []),
            "tools": skill_data.get("tools", []),
            "permissions": skill_data.get("permissions", []),
            "evidence": skill_data.get("evidence", []),
            "triggers": skill_data.get("trigger_examples", []),
            "near_neighbors": skill_data.get("near_neighbors", []),
            "success_signals": skill_data.get("success_signals", []),
            "constraints": skill_data.get("constraints", []),
            "tension": skill_data.get("tension", ""),
            "pattern": skill_data.get("design_pattern", "single-procedural-skill"),
            "composition": skill_data.get("composition", {}),
            "root_confirmed": bool(intent_model.get("root_confirmed", skill_data.get("root_confirmed", False))),
            "assumptions": intent_model.get("assumptions", []),
            "missing": intent_model.get("missing", []),
            "readiness": intent_model.get("readiness"),
            "next_action": intent_model.get("next_action", "clarify"),
        },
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
