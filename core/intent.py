"""将模糊想法压缩成可审查的 Skill 设计意图。

这个模块不替模型替用户做领域决定。它只把已知信息分层、标出假设，
并找出下一条最能改变设计的提问，避免一开始收集一长串低价值字段。
"""

from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List


INTENT_SCHEMA_VERSION = "2.1"


def _text(value: Any) -> str:
    if value is None:
        return ""
    return " ".join(str(value).split()).strip()


def unique_lines(*sources: Any) -> List[str]:
    """Keep each statement intact, including punctuation within an example or rule."""
    result = []
    for value in sources:
        if value is None:
            continue
        if isinstance(value, str):
            value = value.splitlines()
        elif not isinstance(value, Iterable):
            value = [value]
        for item in value:
            if item is None:
                continue
            text = re.sub(r"^\s*[-*]\s+", "", str(item).strip()).strip()
            if text and text not in result:
                result.append(text)
    return result


def _names(value: Any) -> List[str]:
    """Tool and component names may use a comma-separated shorthand."""
    return unique_lines(re.split(r"[\n,;；]+", value) if isinstance(value, str) else value)


def _brief_items(value: Any) -> List[str]:
    """Keep array items intact. Legacy briefs also use semicolons between words."""
    if isinstance(value, str):
        value = re.sub(r"(?<=\w)[ \t]*[;；][ \t]*(?=\w)", "\n", value)
    return unique_lines(value)


def success_criteria(brief: Dict[str, Any]) -> List[str]:
    return _brief_items(brief.get("success_signals")) or unique_lines(brief.get("quality_standards"))


def choose_design_pattern(data: Dict[str, Any]) -> str:
    """选择最小生产形态，而不是按功能数量盲目升级复杂度。"""
    composition = data.get("composition") or {}
    if isinstance(composition, str):
        composition = {"requested": composition}
    if not isinstance(composition, dict):
        composition = {}
    children = _names(composition.get("children"))
    components = _names(data.get("components"))
    if children or composition.get("router") or composition.get("independent_triggers"):
        return "skill-family"
    if len(components) > 1 or data.get("delegation") or composition.get("stages"):
        return "workflow-pack"
    return "single-procedural-skill"


def build_intent_model(brief: Dict[str, Any]) -> Dict[str, Any]:
    """返回稳定的意图模型；显式信息优先，推断内容始终标为假设。"""
    brief = dict(brief or {})
    surface = _text(brief.get("surface_request") or brief.get("idea") or brief.get("job"))
    root = _text(brief.get("root_problem"))
    assumptions: List[str] = []
    if not root and surface:
        root = f"让用户能够稳定完成：{surface}"
        assumptions.append("根问题由表层想法暂代，尚未由用户确认")
    target_user = _text(brief.get("target_user") or brief.get("audience"))
    user_result = _text(
        brief.get("user_result")
        or brief.get("desired_result")
        or brief.get("final_result")
        or brief.get("outcome")
    )
    reusable_method = _text(
        brief.get("reusable_method")
        or brief.get("known_good_method")
        or brief.get("method")
    )
    recurring_job = _text(brief.get("recurring_job") or brief.get("job"))
    inputs = _brief_items(brief.get("inputs")) or _brief_items(brief.get("input_description"))
    outputs = _brief_items(brief.get("outputs")) or _brief_items(brief.get("output_format"))
    boundaries = unique_lines(brief.get("boundaries"), brief.get("exclusions"), brief.get("non_goals"))
    success = success_criteria(brief)
    triggers = unique_lines(brief.get("triggers") or brief.get("trigger_examples"))
    near = unique_lines(brief.get("near_neighbors") or brief.get("near_neighbor"))
    constraints = unique_lines(brief.get("constraints"))
    materials = unique_lines(brief.get("materials")) or unique_lines(brief.get("references"))
    tools = _names(brief.get("tools") or brief.get("tooling"))
    permissions = unique_lines(brief.get("permissions") or brief.get("authorization"))
    evidence = unique_lines(brief.get("evidence") or brief.get("evidence_sources"))
    components = _names(brief.get("components"))
    composition = brief.get("composition") or {}
    if isinstance(composition, str):
        composition = {"requested": composition}
    if not isinstance(composition, dict):
        composition = {}

    missing = []
    root_confirmed = brief.get("root_confirmed") is True and bool(_text(brief.get("root_problem")))
    if not root_confirmed:
        missing.append("root_problem")
    for key, value in (
        ("target_user", target_user),
        ("recurring_job", recurring_job),
        ("inputs", inputs),
        ("outputs", outputs),
        ("boundaries", boundaries),
        ("success_signals", success),
    ):
        if not value:
            missing.append(key)
    if not near:
        missing.append("near_neighbors")
    if not triggers:
        missing.append("triggers")

    if not user_result and outputs:
        user_result = "; ".join(outputs)
        assumptions.append("用户结果由输出契约暂代；尚未单独确认")
    if not user_result:
        missing.append("user_result")

    design = choose_design_pattern({"components": components, "composition": composition, "delegation": brief.get("delegation")})
    required = {"root_problem", "user_result", "recurring_job", "outputs", "boundaries", "success_signals"}
    # 名称、目标用户和输入细节可以在低风险第一版中作为假设；不强制填满表格。
    readiness = round(1 - len(required.intersection(missing)) / len(required), 2)
    if design == "skill-family" and not composition.get("router"):
        missing.append("router_contract")
        required.add("router_contract")
        readiness = min(readiness, 0.7)

    tension = _text(brief.get("tension"))
    if not tension:
        tension = "覆盖更多表达与保持准确路由之间的平衡"
        assumptions.append("设计张力使用默认的覆盖面/路由准确性")

    return {
        "schema_version": INTENT_SCHEMA_VERSION,
        "surface_request": surface,
        "root_problem": root,
        "root_confirmed": root_confirmed,
        "target_user": target_user,
        "user_result": user_result,
        "recurring_job": recurring_job,
        "reusable_method": reusable_method,
        "inputs": inputs,
        "outputs": outputs,
        "triggers": triggers,
        "near_neighbors": near,
        "boundaries": boundaries,
        "success_signals": success,
        "constraints": constraints,
        "materials": materials,
        "tools": tools,
        "permissions": permissions,
        "evidence": evidence,
        "tension": tension,
        "design_pattern": design,
        "components": components,
        "composition": composition,
        "missing": list(dict.fromkeys(missing)),
        "blocking_missing": [key for key in missing if key in required],
        "assumptions": assumptions,
        "readiness": readiness,
        "next_action": "clarify" if required.intersection(missing) else "design",
    }


QUESTION_BANK = {
    "root_problem": "这个 Skill 要让用户反复完成什么结果？如果是修复已有做法，请说明现在最影响结果的失败。",
    "user_result": "用户最终要得到什么，什么现象能证明这项能力确实有用？",
    "target_user": "谁会反复使用它？这个人的上下文或权限会怎样改变设计？",
    "recurring_job": "用户会提供什么输入，并希望每次得到什么可检查的结果？",
    "inputs": "最小必需输入是什么？缺失时应该追问、标记未知，还是拒绝继续？",
    "outputs": "输出中哪些字段或决定是必须存在，才能判断任务完成？",
    "boundaries": "最容易被误认为属于它的相邻请求是什么？哪些请求必须留给其他 Skill？",
    "success_signals": "不用主观的‘感觉更好’，怎样观察到结果满足要求？",
    "near_neighbors": "给一个看起来很像、但不该触发这个 Skill 的请求。",
    "triggers": "用户会怎样自然地表达这个需求？给一个真实说法。",
    "router_contract": "如果拆成多个 Skill，Router 根据什么证据选择子 Skill，并向它交接哪些状态？",
}


def high_information_questions(model: Dict[str, Any], limit: int = 2, include_optional: bool = False) -> List[Dict[str, Any]]:
    """按会改变架构/边界/风险的程度排序，最多返回少量问题。

    设计已就绪（无 blocking_missing）且未显式请求 include_optional 时返回空列表；
    仍需澄清时优先提阻塞问题，名额未满则补充高价值非阻塞缺口。
    """
    blocking = list(model.get("blocking_missing", model.get("missing", [])))
    all_missing = list(model.get("missing", blocking))
    if not blocking and not include_optional:
        return []
    blocking_set = set(blocking)
    candidates = blocking_set | set(all_missing)
    priority = [
        "root_problem", "user_result", "recurring_job", "outputs", "boundaries", "router_contract",
        "success_signals", "inputs", "near_neighbors", "triggers", "target_user",
    ]
    cap = min(2, max(1, limit))
    result = []
    for key in priority:
        if key in candidates and key in QUESTION_BANK:
            is_blocking = key in blocking_set
            result.append({
                "field": key,
                "question": QUESTION_BANK[key],
                "why": "会改变 Skill 的职责或验证方式" if is_blocking else "有助于明确输入或触发边界",
                "blocking": is_blocking,
            })
        if len(result) >= cap:
            break
    return result


def clarify(brief: Dict[str, Any], limit: int = 2) -> Dict[str, Any]:
    model = build_intent_model(brief)
    model["questions"] = high_information_questions(model, limit)
    return model
