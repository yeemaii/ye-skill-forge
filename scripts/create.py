#!/usr/bin/env python3
"""Create a new Agent Skills-compatible package from a small, explicit brief."""

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.generator import generate_frontmatter, generate_interface, generate_manifest, generate_skill, save_skill
from core.cli import configure_console
from core.skill_utils import is_within, validate_skill
from core.intent import build_intent_model, unique_lines


def default_skill_output(slug):
    """Resolve against the calling project, regardless of where Ye is installed."""
    base = Path.cwd().resolve()
    if is_within(base, Path(__file__).resolve().parent.parent):
        raise ValueError("当前位于 Ye 目录内。请在业务项目中运行，或显式指定 Ye 目录外的输出路径。")
    return base / ".ye" / "skills" / slug


def slug_for(name, requested_slug=None):
    slug = (requested_slug or "").strip().lower()
    if not slug:
        pieces = re.findall(r"[a-z0-9]+", name.lower())
        slug = "-".join(pieces)
    if not slug:
        raise ValueError("只含非拉丁字符的名称必须显式提供小写 slug，请使用 --slug。")
    if len(slug) > 64 or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", slug):
        raise ValueError("slug 必须是 1-64 个小写字母或数字，并用单个连字符分隔。")
    return slug


def read_lines(prompt, required=False):
    print(prompt)
    values = []
    while True:
        value = input("> ").strip()
        if not value:
            break
        values.append(value)
    if required and not values:
        raise ValueError("至少需要提供一项内容。")
    return values


def collect_interactive_brief(display_name, slug):
    print("请描述这个 skill 要负责的重复任务。")
    job = input("> ").strip()
    if not job:
        raise ValueError("skill 的重复任务不能为空。")

    audience = input("使用范围 [personal/team/complex]（默认 team）：").strip().lower() or "team"
    template = {"personal": "minimal", "team": "standard", "complex": "advanced"}.get(audience)
    if not template:
        raise ValueError("范围只能是 personal、team 或 complex。")

    input_description = input("接受哪些输入？").strip()
    output_format = input("所需输出（默认：简洁 Markdown）：").strip()
    workflow_steps = read_lines("工作流步骤，每行一个；空行结束：")
    exclusions = read_lines("应保持在范围外的近邻请求，每行一个：")
    quality_standards = unique_lines(read_lines("可观察的质量检查，每行一个："))
    data = {
        "name": slug,
        "display_name": display_name,
        "job": job,
        "template": template,
        "input_description": input_description,
        "output_format": output_format or "按契约返回简洁 Markdown。",
        "workflow_steps": workflow_steps,
        "exclusions": exclusions,
        "quality_standards": quality_standards,
        "author": "Unspecified",
    }
    print("可选澄清：请只回答会改变职责或边界的问题；直接回车表示暂用假设。")
    root_problem = input("真正要消除的重复失败（可留空）：").strip()
    user_result = input("用户最终要得到的结果（可留空）：").strip()
    reusable_method = input("已知有效做法或参考来源（可留空）：").strip()
    target_user = input("反复使用者（可留空）：").strip()
    triggers = read_lines("用户自然表达示例（每行一个；空行结束）：")
    near_neighbors = read_lines("最像但不应触发的请求（每行一个；空行结束）：")
    success_signals = read_lines("可观察成功信号（每行一个；空行结束）：")
    combined_signals = unique_lines(success_signals, quality_standards)
    data.update({"root_problem": root_problem, "root_confirmed": bool(root_problem), "user_result": user_result, "reusable_method": reusable_method, "target_user": target_user, "trigger_examples": triggers, "near_neighbors": near_neighbors, "success_signals": combined_signals})
    if template == "advanced":
        data["architecture"] = input("哪些独立组件足以说明需要 advanced 模板？").strip()
        data["agents"] = input("是否需要独立角色？如不需要，请说明原因。").strip()
        data["configuration"] = input("哪些用户选项会实质改变行为？").strip()
        if not data["architecture"] or not data["agents"]:
            raise ValueError("advanced 模板需要组件说明和明确的角色/委派决定。")
    return data


def collect_argument_brief(args, slug):
    cleaned_checks = unique_lines(args.quality_check)
    data = {
        "name": slug,
        "display_name": args.skill_name,
        "job": args.job.strip(),
        "template": args.template or "standard",
        "input_description": args.input_description or "",
        "output_format": args.output_format or "",
        "workflow_steps": args.workflow_step or [],
        "exclusions": args.exclude or [],
        "quality_standards": cleaned_checks,
        "root_problem": args.root_problem or "",
        "user_result": args.user_result or "",
        "reusable_method": args.reusable_method or "",
        "materials": args.material,
        "tools": args.tool,
        "permissions": args.permission,
        "root_confirmed": args.root_confirmed,
        "target_user": args.target_user or "",
        "trigger_examples": args.trigger,
        "near_neighbors": args.near_neighbor,
        "success_signals": unique_lines(args.success_signal, cleaned_checks),
        "author": args.author,
        "architecture": args.architecture or "",
        "agents": args.agents or "",
        "configuration": args.configuration,
    }
    return data


def build_description(data):
    parts = []
    for label, items in (("", [data["recurring_job"]]), ("边界：", data["boundaries"]),
                         ("不要用于：", data["near_neighbors"])):
        if not items:
            continue
        parts.append(label)
        for index, item in enumerate(items, 1):
            parts.append(item)
            if not item.endswith(("。", "？", "！", ".", "?", "!", "…")):
                parts.append("。" if index == len(items) else "；")
    return " ".join("".join(parts).split())[:1024]


def create_package(skill_data, output_dir):
    skill_data = dict(skill_data)
    intent = build_intent_model(skill_data)
    if not intent["recurring_job"]:
        raise ValueError("skill 的重复任务不能为空。")
    skill_data.setdefault("template", "standard")
    if skill_data.get("template") == "advanced" and not all(
        str(skill_data.get(key, "")).strip() for key in ("architecture", "agents")
    ):
        raise ValueError("advanced 模板需要组件说明和明确的角色/委派决定。")
    skill_data["job"] = intent["recurring_job"]
    if any(skill_data.get(key) for key in ("desired_result", "final_result", "outcome")):
        skill_data["user_result"] = intent["user_result"]
    description = skill_data.get("description")
    if description is not None and not isinstance(description, str):
        raise ValueError("description 必须是字符串")
    skill_data["description"] = " ".join(description.split()) if description and description.strip() else build_description(intent)
    body = generate_skill(skill_data, skill_data["template"], intent=intent)
    content = generate_frontmatter(skill_data) + body
    output_path = Path(output_dir).expanduser()
    if not output_path.is_absolute():
        output_path = Path.cwd() / output_path
    output_path = output_path.resolve()

    source_root = Path(__file__).resolve().parent.parent
    if is_within(output_path, source_root):
        raise ValueError("Refusing to create a skill inside the ye-skill-forge source directory.")
    if output_path.exists():
        raise FileExistsError(f"Refusing to overwrite existing target: {output_path}")

    negatives = skill_data.get("negative_triggers") or skill_data.get("negatives") or intent["near_neighbors"]
    if isinstance(negatives, str):
        negatives = [negatives]
    trigger_cases = (
        {"positive": intent["triggers"], "negative": list(negatives), "near_neighbor": intent["near_neighbors"]}
        if intent["triggers"] and negatives
        else None
    )

    def _validate_staging(staging_dir):
        staged_findings = validate_skill(staging_dir)
        staged_errors = [item for item in staged_findings if item["severity"] == "error"]
        if staged_errors:
            detail = "; ".join(item["message"] for item in staged_errors)
            raise ValueError(f"Generated package failed validation: {detail}")

    paths = save_skill(
        content,
        generate_manifest(skill_data, intent=intent),
        output_path,
        interface=generate_interface(skill_data),
        trigger_cases=trigger_cases,
        validator=_validate_staging,
    )
    findings = validate_skill(output_path)
    return paths, findings


def main():
    configure_console()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("skill_name", help="Human-readable skill name")
    parser.add_argument("--slug", help="Lowercase folder/frontmatter name; required for non-Latin-only names")
    parser.add_argument("--output", help="New output directory; defaults to ./.ye/skills/<slug>")
    parser.add_argument("--template", choices=("minimal", "standard", "advanced"))
    parser.add_argument("--job", help="Recurring job; when provided, use non-interactive mode")
    parser.add_argument("--input-description")
    parser.add_argument("--output-format")
    parser.add_argument("--workflow-step", action="append", default=[])
    parser.add_argument("--exclude", action="append", default=[])
    parser.add_argument("--quality-check", action="append", default=[])
    parser.add_argument("--root-problem")
    parser.add_argument("--root-confirmed", action="store_true", help="已有用户证据确认根问题")
    parser.add_argument("--user-result", help="用户最终要得到的结果")
    parser.add_argument("--reusable-method", help="已知有效做法、规范或参考来源")
    parser.add_argument("--material", action="append", default=[], help="正常工作所需材料；可重复")
    parser.add_argument("--tool", action="append", default=[], help="正常工作所需工具；可重复")
    parser.add_argument("--permission", action="append", default=[], help="必要授权或外部动作边界；可重复")
    parser.add_argument("--target-user")
    parser.add_argument("--trigger", action="append", default=[])
    parser.add_argument("--near-neighbor", action="append", default=[])
    parser.add_argument("--success-signal", action="append", default=[])
    parser.add_argument("--architecture", help="Required for the advanced template")
    parser.add_argument("--agents", help="Required for the advanced template; state roles or why delegation is not used")
    parser.add_argument("--configuration", help="User choices that materially change behavior")
    parser.add_argument("--author", default="Unspecified")
    args = parser.parse_args()

    try:
        slug = slug_for(args.skill_name, args.slug)
        if args.job:
            brief = collect_argument_brief(args, slug)
        else:
            brief = collect_interactive_brief(args.skill_name, slug)
            if args.template:
                brief["template"] = args.template
            brief["author"] = args.author
        output_dir = args.output or default_skill_output(slug)
        paths, findings = create_package(brief, output_dir)
    except (OSError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2

    print("Skill package created and structurally validated:")
    for path in paths:
        print(f"- {path}")
    for finding in findings:
        if finding["severity"] == "warning":
            print(f"[WARNING] {finding['message']}")
    print("Run scripts/evaluate.py for the static checklist; semantic behavior still needs sample runs.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
