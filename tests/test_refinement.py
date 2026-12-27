"""Exercise authoring templates and the inputs for later model evaluation."""

import json
from pathlib import Path
import tempfile
import unittest

from core.generator import generate_skill
from core.intent import clarify
from core.package import create_package_scaffold
from core.skill_utils import load_skill, validate_skill
from scripts.create import create_package


ROOT = Path(__file__).resolve().parents[1]


class AuthoringTests(unittest.TestCase):
    def test_recognized_limits_reach_the_instructions_and_manifest_once(self):
        limit = "只生成内部核对稿，不对外发布。"
        condition = "缺少来源时保留原文并标记待核对。"
        for template in ("minimal", "standard", "advanced"):
            for alias in ("non_goals", "boundaries", "exclusions"):
                with self.subTest(template=template, alias=alias), tempfile.TemporaryDirectory() as temp:
                    data = {
                        "name": "notes", "template": template, "architecture": "两步校对", "agents": "同一编辑完成",
                        "recurring_job": "核对引用", "outputs": ["核对稿"], "inputs": ["原稿"],
                        "root_problem": "减少误引", "root_confirmed": True, "success_signals": ["逐句可追溯"],
                        alias: [limit], "constraints": [condition, limit],
                        "triggers": "Review this text, preserving the citations.", "near_neighbors": ["翻译全文"],
                    }
                    intent = clarify(data)
                    self.assertEqual(intent["next_action"], "design")
                    target = Path(temp) / "notes"
                    create_package(data, target)
                    body = (target / "SKILL.md").read_text(encoding="utf-8").split("---", 2)[2]
                    design = json.loads((target / "manifest.json").read_text(encoding="utf-8"))["design"]
                    for field in ("constraints", "boundaries", "triggers"):
                        self.assertEqual(design[field], intent[field])
                    for rule in (limit, condition):
                        self.assertEqual(body.count(rule), 1)
                    triggers = json.loads((target / "evals/trigger_cases.json").read_text(encoding="utf-8"))
                    self.assertEqual(triggers["positive"], [data["triggers"]])

    def test_output_example_preserves_indentation_blank_lines_and_literal_fences(self):
        for example in ("    甲\n    乙  ", "\n\n  {title}\n    第二行\n\n", "第一行\n```\n最后一行"):
            with self.subTest(example=example):
                text = generate_skill({"output_example": example, "job": "原样摘录"})
                fence = next(line[:-4] for line in text.splitlines() if line.endswith("text"))
                self.assertNotIn(fence, example)
                self.assertIn(fence + "text\n" + example + ("" if example.endswith("\n") else "\n") + fence, text)

    def test_format_and_checks_keep_their_punctuation_and_are_not_repeated(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "catalog"
            data = {"name": "catalog", "job": "输出目录", "output_format": "CSV header: id,name,price",
                    "success_signals": "行数一致；保留顺序", "quality_standards": "Preserve IDs, including zeros."}
            create_package(data, root)
            body = (root / "SKILL.md").read_text(encoding="utf-8")
            for field in (data["output_format"], "行数一致", "保留顺序", data["quality_standards"]):
                self.assertEqual(body.count(field), 1, field)
            design = json.loads((root / "manifest.json").read_text(encoding="utf-8"))["design"]
            self.assertEqual(design["outputs"], [data["output_format"]])
            self.assertEqual(design["success_signals"], ["行数一致", "保留顺序"])

    def test_descriptions_and_rules_remain_intact_across_brief_fields(self):
        header = "CSV header: id,name,price"
        source = "A transcript, with timestamps"
        rule = "If the author is unknown, leave the byline blank."
        for input_key, output_key, check_key in (
            ("inputs", "outputs", "success_signals"),
            ("input_description", "output_format", "quality_standards"),
        ):
            with self.subTest(output_key=output_key), tempfile.TemporaryDirectory() as temp:
                root = Path(temp) / "index"
                data = {"name": "index", "job": "整理采访目录", input_key: source,
                        output_key: header, check_key: rule, "materials": "Brown, J. (2020)"}
                create_package(data, root)
                body = (root / "SKILL.md").read_text(encoding="utf-8")
                design = json.loads((root / "manifest.json").read_text(encoding="utf-8"))["design"]
                for key, item in (("inputs", source), ("outputs", header), ("success_signals", rule),
                                  ("materials", data["materials"])):
                    self.assertEqual(design[key], [item])
                    self.assertEqual(body.count(item), 1)

    def test_atomic_list_items_and_compact_names_have_different_grammars(self):
        rule = "保留原文中的逗号（,）和分号（;）。"
        formats = ["原文；译文", "id,name;price"]
        intent = clarify({"outputs": formats, "success_signals": rule, "inputs": "稿件; 附件",
                          "tools": "reader,writer", "components": "extract,review",
                          "evidence": "报告第 3, 4 页"})
        self.assertEqual(intent["inputs"], ["稿件", "附件"])
        self.assertEqual(intent["outputs"], formats)
        self.assertEqual(intent["success_signals"], [rule])
        self.assertEqual(intent["evidence"], ["报告第 3, 4 页"])
        self.assertEqual(intent["tools"], ["reader", "writer"])
        self.assertEqual(intent["design_pattern"], "workflow-pack")

    def test_generated_description_respects_existing_sentence_endings(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "caption"
            data = {"name": "caption", "job": "整理图注。", "non_goals": ["不修图。", "不代为发布。"],
                    "near_neighbors": ["能否代发？"]}
            create_package(data, root)
            description = load_skill(root)[2]["description"]
            self.assertNotRegex(description, r"[。！？.!?][。；]")
            self.assertIn("不代为发布。", description)
            self.assertTrue(description.endswith("能否代发？"))
            self.assertEqual(json.loads((root / "manifest.json").read_text(encoding="utf-8"))["description"],
                             description)

    def test_optional_sections_and_editor_instructions_stay_out_of_skeletons(self):
        data = {"job": "为故事起名", "output_format": "三个标题"}
        for template in ("minimal", "standard", "advanced"):
            with self.subTest(template=template):
                text = generate_skill(data, template)
                for phrase in ("免责", "不处理职责之外", "Router", "参考资料", "其他限制", "```", "未指定", "仅使用"):
                    self.assertNotIn(phrase, text)
                self.assertNotRegex(text, r"(?m)^## [^\n]+\n\s*(?:## |\Z)")
                self.assertIn("三个标题", text)

    def test_derived_fields_stay_in_manifest_and_draft_check_survives(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "names"
            data = {"name": "names", "job": "为故事起名", "input_description": "简介",
                    "output_format": "三个标题", "workflow_steps": ["核对主题"], "success_signals": ["长度合适"]}
            _, findings = create_package(data, target)
            skill = (target / "SKILL.md").read_text(encoding="utf-8")
            body = skill.split("---", 2)[2]
            self.assertEqual(body.count("为故事起名"), 1)
            self.assertEqual(body.count("三个标题"), 1)
            self.assertTrue(any(f["code"] == "scaffold-content" for f in findings))
            self.assertNotIn("待作者", body)
            self.assertTrue(json.loads((target / "manifest.json").read_text(encoding="utf-8"))["design"]["user_result"])

    def test_user_content_is_not_filtered_as_boilerplate(self):
        data = {
            "job": "逐字摘录", "output_example": "仅供参考。\n\n{references}",
            "exclusions": ["只读预览，不发送"], "permissions": ["只读"],
            "composition_contract": "交付原始文本文件", "references": ["rules.md"],
            "near_neighbors": ["改写文案"], "reusable_method": "保留原有断行。",
        }
        for template in ("standard", "advanced"):
            with self.subTest(template=template):
                text = generate_skill(data, template)
                self.assertEqual(text.count("rules.md"), 1)
                for item in ("只读预览，不发送", "rules.md", "改写文案", "交付原始文本文件",
                             "保留原有断行。", "```text\n仅供参考。\n\n{references}\n```"):
                    self.assertIn(item, text)

    def test_children_reuse_draft_fields_and_router_uses_real_contract(self):
        with tempfile.TemporaryDirectory() as temp:
            target = Path(temp) / "family"
            create_package_scaffold("family", target, ["notes"])
            child = target / "skills/notes"
            text = (child / "SKILL.md").read_text(encoding="utf-8")
            self.assertIn(generate_skill({"name": "notes"}, "minimal"), text)
            self.assertTrue(any(f["code"] == "scaffold-content" for f in validate_skill(child)))
            router = (target / "router/SKILL.md").read_text(encoding="utf-8")
            manifest = json.loads((target / "package.json").read_text(encoding="utf-8"))
            self.assertIn('version: "' + manifest["version"] + '"', text)
            for key in ("routing.rules", "contracts.handoff"):
                parent, name = key.split(".")
                self.assertIn(name, manifest[parent])
                self.assertIn(key, router)

    def test_refinement_pairs_have_independent_inputs_and_criteria(self):
        suite = json.loads((ROOT / "evals/generation-suite.json").read_text(encoding="utf-8"))
        cases = suite["cases"]
        self.assertEqual(len({c["id"] for c in cases}), len(cases))
        pairs = {}
        for item in cases:
            if "pair" in item:
                pairs.setdefault(item["pair"], []).append(item)
        self.assertTrue(pairs)
        for group, items in pairs.items():
            with self.subTest(group=group):
                self.assertEqual(len(items), 2)
                for key in ("generation_input", "use_input", "rubric"):
                    self.assertTrue(all(item[key] for item in items))
                prompts = {(item["generation_input"], item["use_input"]) for item in items}
                self.assertEqual(len(prompts), 2)
                self.assertNotEqual(items[0]["rubric"], items[1]["rubric"])
