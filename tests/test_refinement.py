"""Exercise authoring templates and the inputs for later model evaluation."""

import json
from pathlib import Path
import tempfile
import unittest

from core.generator import generate_skill
from core.package import create_package_scaffold
from core.skill_utils import validate_skill
from scripts.create import create_package


ROOT = Path(__file__).resolve().parents[1]


class AuthoringTests(unittest.TestCase):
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
