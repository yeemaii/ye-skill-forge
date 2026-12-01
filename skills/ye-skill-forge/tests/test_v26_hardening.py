"""Regression tests for v2.6.0 security, CLI, evolution, parser, and doc-integrity fixes."""

import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
import zipfile

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core.evolution import apply_evolution, build_evidence_packet, record_evolution, rollback_evolution
from core.feedback_parser import FeedbackParser
from core.generator import generate_skill
from core.intent import clarify, high_information_questions
from core.lifecycle import (
    atlas,
    build_skill_ir,
    compile_targets,
    package_skill,
    tree_sha256,
    trust_audit,
    upgrade_check,
)
from core.package import create_package_scaffold, handoff_check, validate_package
from core.review import review_skill
from core.skill_utils import TEMPLATE_PLACEHOLDERS, estimate_tokens, load_skill, validate_skill
from scripts.create import create_package
from scripts.evaluate import evaluate_skill
from scripts.materialize_example import materialize_example


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def base_brief():
    return {
        "name": "source-notes",
        "root_problem": "整理来源时反复丢失引用",
        "root_confirmed": True,
        "recurring_job": "把资料整理为保留引用的笔记",
        "inputs": ["原始资料"],
        "outputs": ["引用笔记"],
        "boundaries": ["不写无来源结论"],
        "success_signals": ["事实均有引用"],
        "triggers": ["整理这些资料为引用笔记"],
        "near_neighbors": ["编写小说故事"],
    }


class V26HardeningTests(unittest.TestCase):
    def test_trust_audit_ast_catches_aliases_multi_imports_path_open_and_shutil(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "skill"
            create_package(base_brief(), root)
            scripts = root / "scripts"
            scripts.mkdir()
            (scripts / "clean.py").write_text(
                'import argparse\nimport urllib.parse\nfrom pathlib import Path\n'
                '# import subprocess; os.system("noop")\n'
                'p = Path("x").open("r")\n'
                's = "os.system(1)"\n',
                encoding="utf-8",
            )
            clean = trust_audit(root, persist=False)
            self.assertTrue(clean["ok"])
            self.assertEqual(clean["capabilities"], [])

            (scripts / "evasion.py").write_text(
                "import argparse\n"
                "import builtins\n"
                "import os, subprocess as sp\n"
                "from os import system as run_cmd\n"
                "from urllib import request as ureq\n"
                "import shutil as sh\n"
                "from pathlib import Path\n"
                "Path('out.txt').open('w')\n"
                "sh.copy2('a', 'b')\n"
                "run_cmd('echo hi')\n"
                "builtins.input('?')\n",
                encoding="utf-8",
            )
            evasion = trust_audit(root, persist=False)
            self.assertTrue({"subprocess", "network", "file_write", "interactive"}.issubset(set(evasion["capabilities"])))

            (scripts / "broken.py").write_text("def broken(:\n", encoding="utf-8")
            broken = trust_audit(root, persist=False)
            self.assertTrue(any(f["code"] == "python-syntax" for f in broken["findings"]))

    def test_trust_audit_scans_non_py_scripts_and_validates_permission_policy(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "skill"
            create_package(base_brief(), root)
            scripts = root / "scripts"
            scripts.mkdir()
            (scripts / "pure.js").write_text("const fn = (a, b) => a > b ? a >> 1 : b;\n", encoding="utf-8")
            pure_js = trust_audit(root, persist=False)
            self.assertEqual(pure_js["capabilities"], [])
            (scripts / "fetch.sh").write_text("curl https://example.com\n", encoding="utf-8")
            (scripts / "write.ps1").write_text("Set-Content out.txt 'hello'\n", encoding="utf-8")
            no_policy = trust_audit(root, persist=False)
            self.assertEqual(set(no_policy["capabilities"]), {"network", "file_write"})
            self.assertTrue(any(f["code"] == "permission-policy" for f in no_policy["findings"]))

            policy_path = root / "security" / "permission_policy.json"
            policy_path.parent.mkdir()
            policy_path.write_text("{not json", encoding="utf-8")
            bad_json = trust_audit(root, persist=False)
            self.assertFalse(bad_json["ok"])
            self.assertTrue(any(f["code"] == "permission-policy-invalid" for f in bad_json["findings"]))

            write_json(policy_path, {
                "default": "deny-unreviewed",
                "capabilities": {"network": {"decision": "deny"}, "file_write": {"decision": "review-required"}},
            })
            denied = trust_audit(root, persist=False)
            self.assertFalse(denied["ok"])
            self.assertTrue(any(f["code"] == "denied-capability" for f in denied["findings"]))

            write_json(policy_path, {
                "default": "deny-unreviewed",
                "capabilities": {"file_write": {"decision": "review-required"}},
            })
            undeclared = trust_audit(root, persist=False)
            self.assertTrue(undeclared["ok"])
            self.assertTrue(any(f["code"] == "undeclared-capability" for f in undeclared["findings"]))

            (scripts / "leak.sh").write_text('API_KEY="fake-secret-value-12345"\n', encoding="utf-8")
            leaked = trust_audit(root, persist=False)
            self.assertFalse(leaked["ok"])
            self.assertTrue(any(f["code"] == "secret-pattern" and f["path"] == "scripts/leak.sh" for f in leaked["findings"]))

    def test_evolution_gates_proposal_type_structure_error_contradiction_delete_and_jsonl(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "notes"
            create_package(base_brief(), root)
            (root / "references").mkdir()
            (root / "references/obsolete.md").write_text("old notes\n", encoding="utf-8")
            (root / "evals/output").mkdir(parents=True, exist_ok=True)
            (root / "evals/output/cases.jsonl").write_text('{"input":"a","expected":"b"}\n', encoding="utf-8")
            (root / "VERSION").write_text("1.0.0\n", encoding="utf-8")

            feedback = FeedbackParser().parse("问题：遗漏引用。好的：保留原文事实。")
            packet = record_evolution(root, build_evidence_packet(root, feedback))["path"]

            # Structural error must NOT be misreported as identity change
            bad_plan = Path(temp) / "bad.json"
            write_json(bad_plan, {"source_sha256": tree_sha256(root), "changes": [{"path": "SKILL.md", "content": "# No frontmatter\n"}]})
            with self.assertRaisesRegex(ValueError, "结构门禁"):
                apply_evolution(root, packet, bad_plan)

            # Support .jsonl, VERSION, and action=delete
            plan = Path(temp) / "plan.json"
            write_json(plan, {
                "source_sha256": tree_sha256(root),
                "changes": [
                    {"path": "evals/output/cases.jsonl", "content": '{"input":"a","expected":"c"}\n'},
                    {"path": "VERSION", "content": "1.0.1\n"},
                    {"path": "references/obsolete.md", "action": "delete"},
                ],
            })
            preview = apply_evolution(root, packet, plan)
            self.assertTrue(preview["ok"])

            # Contradictory passed/status must fail replay_ready
            contradictory = Path(temp) / "bad_replay.json"
            write_json(contradictory, {
                "source_sha256": preview["source_sha256"],
                "candidate_sha256": preview["candidate_sha256"],
                "judge_mode": "human-review",
                "cases": [
                    {"kind": kind, "input": "x", "expected": "y", "observed": "z", "status": "passed", "passed": False}
                    for kind in ("observed-failure", "near-neighbor", "preserved-success")
                ],
            })
            bad_preview = apply_evolution(root, packet, plan, contradictory)
            self.assertFalse(bad_preview["replay_ready"])
            with self.assertRaises(ValueError):
                apply_evolution(root, packet, plan, contradictory, apply=True)

            # Valid replay applies delete + .jsonl + VERSION, and rollback restores deleted file
            good_replay = Path(temp) / "good_replay.json"
            write_json(good_replay, {
                "source_sha256": preview["source_sha256"],
                "candidate_sha256": preview["candidate_sha256"],
                "judge_mode": "human-review",
                "cases": [
                    {"kind": kind, "input": "x", "expected": "y", "observed": "z", "status": "passed"}
                    for kind in ("observed-failure", "near-neighbor", "preserved-success")
                ],
            })
            applied = apply_evolution(root, packet, plan, good_replay, apply=True)
            self.assertTrue(applied["applied"])
            self.assertFalse((root / "references/obsolete.md").exists())
            self.assertEqual((root / "VERSION").read_text(encoding="utf-8").strip(), "1.0.1")

            # Passing application record as --packet must be rejected
            with self.assertRaisesRegex(ValueError, "proposal"):
                apply_evolution(root, applied["rollback_record"], plan)

            # Recreating a deleted file after apply must block rollback from overwriting it
            (root / "references/obsolete.md").write_text("user recreated\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "拒绝覆盖"):
                rollback_evolution(root, applied["rollback_record"])
            (root / "references/obsolete.md").unlink()

            rollback_evolution(root, applied["rollback_record"])
            self.assertEqual((root / "references/obsolete.md").read_text(encoding="utf-8"), "old notes\n")
            self.assertEqual((root / "VERSION").read_text(encoding="utf-8").strip(), "1.0.0")

    def test_evolution_allows_empty_scaffold_family_preview_but_blocks_clearing_existing_cases(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "family"
            create_package_scaffold("family", root, ["alpha"])
            packet = record_evolution(root, build_evidence_packet(root, FeedbackParser().parse("问题：路由说明不清楚")))["path"]
            router_text = (root / "router/SKILL.md").read_text(encoding="utf-8") + "\n补充路由说明。\n"
            plan = Path(temp) / "plan.json"
            write_json(plan, {"source_sha256": tree_sha256(root), "changes": [{"path": "router/SKILL.md", "content": router_text}]})
            preview = apply_evolution(root, packet, plan)
            self.assertTrue(preview["ok"])

            # Once route cases exist, emptying them must be blocked
            write_json(root / "evals/route_cases.json", [{"input": "A", "expected": "alpha"}])
            packet2 = record_evolution(root, build_evidence_packet(root, FeedbackParser().parse("问题：清空测试")))["path"]
            wipe_plan = Path(temp) / "wipe.json"
            write_json(wipe_plan, {"source_sha256": tree_sha256(root), "changes": [{"path": "evals/route_cases.json", "content": "[]\n"}]})
            with self.assertRaisesRegex(ValueError, "路由门禁"):
                apply_evolution(root, packet2, wipe_plan)

    def test_cli_create_overrides_all_brief_fields_and_renders_clean_templates(self):
        with tempfile.TemporaryDirectory() as temp:
            brief_file = Path(temp) / "brief.json"
            write_json(brief_file, base_brief())
            target = Path(temp) / "notes"
            cmd = [
                sys.executable, str(ROOT / "scripts/ye.py"), "create", "Notes",
                "--slug", "notes", "--brief-file", str(brief_file),
                "--job", "覆盖后的任务",
                "--input-description", "覆盖后的输入",
                "--output-format", "覆盖后的输出",
                "--exclude", "覆盖后的边界",
                "--trigger", "覆盖后的触发",
                "--quality-check", "覆盖后的质量检查",
                "--material", "文档A", "--material", "文档B",
                "--tool", "git", "--tool", "python",
                "--permission", "只读", "--permission", "本地报告",
                "--output-dir", str(target),
            ]
            completed = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(completed.returncode, 0, completed.stderr)
            result = json.loads(completed.stdout)
            self.assertGreaterEqual(len(result["paths"]), 4)
            skill_text = (target / "SKILL.md").read_text(encoding="utf-8")
            self.assertNotIn("---\n\n---\n", skill_text)
            self.assertIn("覆盖后的任务", skill_text)
            self.assertIn("覆盖后的输入", skill_text)
            self.assertIn("覆盖后的输出", skill_text)
            self.assertIn("覆盖后的边界", skill_text)
            self.assertIn("覆盖后的触发", skill_text)
            self.assertIn("- 覆盖后的质量检查", skill_text)
            self.assertNotIn("- - 覆盖后的质量检查", skill_text)
            self.assertIn("- 材料：文档A；文档B", skill_text)
            self.assertIn("- 工具：git；python", skill_text)
            self.assertIn("- 权限：只读；本地报告", skill_text)
            manifest = json.loads((target / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["design"]["inputs"], ["覆盖后的输入"])
            self.assertEqual(manifest["design"]["outputs"], ["覆盖后的输出"])
            self.assertEqual(manifest["design"]["boundaries"], ["覆盖后的边界"])
            self.assertEqual(manifest["design"]["triggers"], ["覆盖后的触发"])
            self.assertEqual(manifest["design"]["success_signals"], ["覆盖后的质量检查"])
            self.assertNotIn("lifecycle_stage", manifest)

            # Minimal template passes evaluate.py --strict, and validate/evaluate --json use ensure_ascii=False
            minimal_dir = Path(temp) / "中文目录" / "min-skill"
            data = {**base_brief(), "name": "min-skill", "template": "minimal"}
            create_package(data, minimal_dir)
            eval_proc = subprocess.run(
                [sys.executable, str(ROOT / "scripts/evaluate.py"), str(minimal_dir), "--strict", "--json"],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(eval_proc.returncode, 0, eval_proc.stdout)
            self.assertIn("中文目录", eval_proc.stdout)
            self.assertNotIn("\\u4e2d", eval_proc.stdout)
            val_proc = subprocess.run(
                [sys.executable, str(ROOT / "scripts/validate.py"), str(minimal_dir), "--json"],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(val_proc.returncode, 0, val_proc.stdout)
            self.assertIn("中文目录", val_proc.stdout)
            self.assertNotIn("\\u4e2d", val_proc.stdout)

    def test_create_validates_before_commit_and_skill_utils_checks_tokens_placeholders_maturity(self):
        with tempfile.TemporaryDirectory() as temp:
            bad_target = Path(temp) / "bad-maturity"
            data = {**base_brief(), "maturity_tier": "nonexistent-tier"}
            with self.assertRaisesRegex(ValueError, "maturity_tier"):
                create_package(data, bad_target)
            self.assertFalse(bad_target.exists())

            root = Path(temp) / "ok-skill"
            create_package(base_brief(), root)
            # All 5 previously missing placeholders trigger template-token-review
            for token in ("{user_result}", "{reusable_method}", "{materials}", "{tools}", "{permissions}"):
                with self.subTest(token=token):
                    (root / "SKILL.md").write_text(f"---\nname: source-notes\ndescription: Organize notes with citations and provenance.\n---\n# Test\n{token}\n", encoding="utf-8")
                    findings = validate_skill(root)
                    self.assertTrue(any(f["code"] == "template-token-review" for f in findings), findings)

            # CJK-aware token estimation catches large Chinese entrypoints
            big_cn = "这是一段用于测试中文上下文估算的规则说明。" * 280  # ~5600 CJK chars -> > 6000 tokens
            self.assertGreater(estimate_tokens(big_cn), 6000)
            (root / "SKILL.md").write_text(f"---\nname: source-notes\ndescription: Organize notes with citations and provenance.\n---\n# Test\n{big_cn}\n", encoding="utf-8")
            findings = validate_skill(root)
            self.assertTrue(any(f["code"] == "large-entrypoint" for f in findings))

    def test_intent_uses_optional_questions_only_while_clarifying_or_explicitly_requested(self):
        data = base_brief()
        data.pop("boundaries")
        data.pop("inputs")
        result = clarify(data, limit=2)
        self.assertEqual(result["next_action"], "clarify")
        self.assertEqual([q["field"] for q in result["questions"]], ["boundaries", "inputs"])
        self.assertTrue(result["questions"][0]["blocking"])
        self.assertFalse(result["questions"][1]["blocking"])

        ready = clarify(base_brief())
        self.assertEqual(ready["questions"], [])
        opt = high_information_questions(ready, limit=2, include_optional=True)
        self.assertEqual(opt[0]["field"], "target_user")

    def test_package_validation_checks_name_root_details_handoff_dedup_and_policy_inheritance(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "family"
            create_package_scaffold("family", root, ["alpha"])
            pkg_file = root / "package.json"
            original = json.loads(pkg_file.read_text(encoding="utf-8"))

            # Invalid package name rejected
            write_json(pkg_file, {**original, "name": "Bad Name!"})
            val = validate_package(root)
            self.assertFalse(val["ok"])
            self.assertTrue(any(f["code"] == "package-name" for f in val["findings"]))

            # Missing handoff fields not duplicated in handoff_check
            write_json(pkg_file, {**original, "contracts": {"handoff": {"input": "", "output": "x", "state": "y"}}})
            hc = handoff_check(root)
            handoff_errors = [f for f in hc["findings"] if f["code"] in {"handoff-contract", "handoff-fields"}]
            self.assertEqual(len(handoff_errors), 1)

            # Restore valid package.json and verify root SKILL.md error details preserved
            write_json(pkg_file, original)
            (root / "SKILL.md").write_text("---\nname: family\ndescription: ''\n---\n\n", encoding="utf-8")
            val_root = validate_package(root)
            self.assertFalse(val_root["ok"])
            self.assertIsNotNone(val_root["root_entry_result"])
            self.assertTrue(any(f["code"] == "root-entry-invalid" and "description" in f["message"] for f in val_root["findings"]))
            (root / "SKILL.md").unlink()

            # Child skill inherits root security/permission_policy.json
            child_scripts = root / "skills/alpha/scripts"
            child_scripts.mkdir()
            (child_scripts / "save.py").write_text("import argparse\nfrom pathlib import Path\nPath('x').write_text('ok')\n", encoding="utf-8")
            write_json(root / "security/permission_policy.json", {
                "default": "deny-unreviewed",
                "capabilities": {"file_write": {"decision": "review-required"}},
            })
            write_json(root / "evals/route_cases.json", [
                {"input": "A", "expected": "alpha"},
                {"input": "out", "expected": "out-of-scope"},
                {"input": "amb", "expected": "clarify"},
            ])
            rev = review_skill(root, persist=False)
            children_gate = next(g for g in rev["gates"] if g["key"] == "children")
            alpha = next(c for c in children_gate["children"] if c["name"] == "alpha")
            trust_gate = next(g for g in alpha["gates"] if g["key"] == "trust")
            self.assertEqual(trust_gate["status"], "checked")
            self.assertTrue(trust_gate["details"]["permission_policy_inherited"])

    def test_feedback_parser_english_order_inline_labels_and_negation_guards(self):
        parser = FeedbackParser()
        parsed = parser.parse("Problem: output is too verbose. Good: preserves citations. Suggestion: add concise mode.")
        self.assertEqual(len(parsed["issues"]), 1)
        self.assertEqual(parsed["issues"][0]["type"], "output_too_verbose")
        self.assertEqual(parsed["good"], ["preserves citations"])
        self.assertEqual(parsed["suggestions"], ["add concise mode"])

        glued = parser.parse("好的：保留原文事实。建议：提供简洁模式。")
        self.assertEqual(glued["good"], ["保留原文事实"])
        self.assertEqual(glued["suggestions"], ["提供简洁模式"])
        comma_glued = parser.parse("问题：输出太啰嗦，建议：提供简洁模式")
        self.assertEqual(comma_glued["issues"][0]["description"], "输出太啰嗦")
        self.assertEqual(comma_glued["suggestions"], ["提供简洁模式"])

        self.assertEqual(parser.parse("问题：没有触发这个 skill")["issues"][0]["type"], "trigger_false_negative")
        self.assertEqual(parser.parse("Issue: didn't trigger on valid request")["issues"][0]["type"], "trigger_false_negative")
        self.assertEqual(parser.parse("Issue: scope is ambiguous")["issues"][0]["type"], "boundary_unclear")
        self.assertEqual(parser.parse("Issue: response is too slow")["issues"][0]["type"], "performance")
        self.assertEqual(parser.parse("Issue: missing CSV export")["issues"][0]["type"], "missing_feature")

        mixed = parser.parse("没有任何问题，但输出太啰嗦")
        self.assertEqual(len(mixed["issues"]), 1)
        self.assertEqual(mixed["issues"][0]["type"], "output_too_verbose")

        clean = parser.parse("Not too long and nothing missing.\n不太慢，没有遗漏。")
        self.assertEqual(clean["issues"], [])

    def test_packaging_no_silent_trust_report_excludes_tests_and_cli_controls(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "notes"
            create_package(base_brief(), root)
            (root / "tests").mkdir()
            (root / "tests/test_dummy.py").write_text("assert True\n", encoding="utf-8")

            compile_targets(root, Path(temp) / "targets", ["generic"])
            self.assertFalse((root / "reports/security_trust.json").exists())
            self.assertFalse((Path(temp) / "targets/generic/tests/test_dummy.py").exists())

            archive = package_skill(root, Path(temp) / "dist")
            self.assertFalse((root / "reports/security_trust.json").exists())
            with zipfile.ZipFile(archive["archive"]) as zf:
                self.assertFalse(any(name.startswith("tests/") for name in zf.namelist()))

            with_tests = package_skill(root, Path(temp) / "dist-tests", include_tests=True)
            with zipfile.ZipFile(with_tests["archive"]) as zf:
                self.assertIn("tests/test_dummy.py", zf.namelist())

            # --no-zip works via CLI and does not create an empty output dir
            no_zip_dir = Path(temp) / "no-zip"
            proc = subprocess.run(
                [sys.executable, str(ROOT / "scripts/ye.py"), "package", str(root), "--output-dir", str(no_zip_dir), "--no-zip"],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            payload = json.loads(proc.stdout)
            self.assertIsNone(payload["archive"])
            self.assertFalse(no_zip_dir.exists())

            # CLI package refuses structurally broken skill by default
            (root / "SKILL.md").write_text("broken", encoding="utf-8")
            bad_pkg = subprocess.run(
                [sys.executable, str(ROOT / "scripts/ye.py"), "package", str(root), "--output-dir", str(Path(temp) / "bad-dist")],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(bad_pkg.returncode, 2)
            self.assertFalse(json.loads(bad_pkg.stdout)["ok"])

    def test_release_check_skips_packaging_when_blocked_and_ignores_stale_review(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "notes"
            data = {**base_brief(), "maturity_tier": "library", "author": "Tester", "license": "MIT"}
            create_package(data, root)
            write_json(root / "evals/output/cases.json", {"cases": [{"input": "a", "expected": "b"}]})
            pkg_dir = Path(temp) / "dist"
            proc = subprocess.run(
                [sys.executable, str(ROOT / "scripts/ye.py"), "release-check", str(root), "--package-dir", str(pkg_dir)],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(proc.returncode, 2)
            payload = json.loads(proc.stdout)
            self.assertFalse(payload["ok"])
            self.assertIsNone(payload["package"])
            self.assertFalse(pkg_dir.exists())

            # Stale passing reports/review.json must NOT mask a review_skill failure
            stale_dir = Path(temp) / "stale-skill"
            create_package(base_brief(), stale_dir)
            write_json(stale_dir / "reports/review.json", {"ok": True, "warnings": 0, "decision": "pass"})
            (stale_dir / "manifest.json").write_text("{broken", encoding="utf-8")
            (stale_dir / "SKILL.md").unlink()
            stale_proc = subprocess.run(
                [sys.executable, str(ROOT / "scripts/ye.py"), "release-check", str(stale_dir), "--package-dir", str(Path(temp) / "stale-dist")],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(stale_proc.returncode, 2)
            stale_payload = json.loads(stale_proc.stdout)
            self.assertFalse(stale_payload["ok"])
            self.assertFalse(stale_payload["review"]["ok"])
            self.assertIsNone(stale_payload["package"])

    def test_atlas_ancestor_path_semver_prerelease_materialize_and_cli_error_boundary(self):
        with tempfile.TemporaryDirectory() as temp:
            # Ancestor folder literally named ye-skill-forge must NOT hide workspace skills
            ws = Path(temp) / "ye-skill-forge" / "workspace"
            create_package({**base_brief(), "name": "alpha-notes"}, ws / "alpha-notes")
            found = atlas(ws, persist=False)
            self.assertEqual([s["name"] for s in found["skills"]], ["alpha-notes"])

            # Pre-release SemVer ordering
            skill = Path(temp) / "ver"
            skill.mkdir()
            prev = Path(temp) / "prev.json"
            for old_v, new_v, expected_ok in (
                ("1.0.0-alpha.1", "1.0.0-alpha.2", True),
                ("1.0.0-alpha.2", "1.0.0-alpha.10", True),
                ("1.0.0-beta.1", "1.0.0-rc.1", True),
                ("1.0.0-rc.1", "1.0.0", True),
                ("1.0.0", "1.0.0-rc.1", False),
                ("1.0.0-rc.1", "1.0.0-rc.1", False),
            ):
                with self.subTest(old_v=old_v, new_v=new_v):
                    write_json(prev, {"version": old_v, "target_platforms": ["generic"]})
                    write_json(skill / "manifest.json", {"name": "ver", "version": new_v, "target_platforms": ["generic"]})
                    self.assertEqual(upgrade_check(skill, prev)["ok"], expected_ok)

            # materialize_example refuses writing anywhere inside Ye source tree
            with self.assertRaises(ValueError):
                materialize_example("note-cleanup", ROOT / "must-not-exist-copy")

            # ye.py atlas on missing dir returns clean JSON error without traceback
            missing = subprocess.run(
                [sys.executable, str(ROOT / "scripts/ye.py"), "atlas", str(Path(temp) / "nonexistent"), "--no-report"],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(missing.returncode, 2)
            self.assertNotIn("Traceback", missing.stderr)
            self.assertFalse(json.loads(missing.stdout)["ok"])

            # improve.py handles FileExistsError cleanly without traceback
            imp_skill = Path(temp) / "imp"
            create_package(base_brief(), imp_skill)
            existing_report = imp_skill / "reports" / "prop.md"
            existing_report.parent.mkdir(parents=True)
            existing_report.write_text("existing", encoding="utf-8")
            imp_proc = subprocess.run(
                [sys.executable, str(ROOT / "scripts/improve.py"), str(imp_skill), "--feedback", "问题：输出太啰嗦", "--report", "reports/prop.md"],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(imp_proc.returncode, 2)
            self.assertNotIn("Traceback", imp_proc.stderr)

    def test_docs_version_links_and_method_consolidation_integrity(self):
        version = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
        manifest = json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))
        _root, _file, metadata, _fm, _body = load_skill(ROOT)
        self.assertEqual(version, manifest["version"])
        self.assertEqual(version, metadata["metadata"]["version"])

        methods = sorted(p.name for p in (ROOT / "methods").glob("*.md"))
        self.assertEqual(methods, [
            "composition-and-state.md",
            "delivery-and-governance.md",
            "domain-design.md",
            "evolution.md",
            "intake-and-guidance.md",
            "refinement-and-maintenance.md",
            "review-and-verification.md",
        ])

        # Verify every markdown relative link in SKILL.md, methods/*.md, and examples/README.md exists
        link_re = re.compile(r"\[[^\]]+\]\(([^)#]+)(?:#[^)]+)?\)")
        md_files = [ROOT / "SKILL.md", ROOT / "examples/README.md", *(ROOT / "methods").glob("*.md")]
        for md in md_files:
            text = md.read_text(encoding="utf-8")
            for target in link_re.findall(text):
                if target.startswith(("http://", "https://")):
                    continue
                resolved = (md.parent / target).resolve()
                self.assertTrue(resolved.exists(), f"Broken link in {md.relative_to(ROOT)}: {target}")

        # SKILL.md stays concise and passes strict evaluation without regex-appeasing parentheses
        self.assertLess((ROOT / "SKILL.md").stat().st_size, 8500)
        ir = build_skill_ir(ROOT)
        self.assertTrue(ir["contract"]["has_workflow"])
        self.assertTrue(ir["contract"]["has_input_output"])
        self.assertTrue(ir["contract"]["has_boundaries"])
        eval_report = evaluate_skill(ROOT)
        self.assertTrue(eval_report["ok"])
        self.assertFalse(any(item["status"] == "review" for item in eval_report["checklist"]))

    def test_ast_and_non_py_hardening_against_evasion_and_false_positives(self):
        from core.lifecycle import _analyze_python_script

        # Read-only false positives must stay clean
        self.assertEqual(_analyze_python_script('import zipfile\nwith zipfile.ZipFile("a.zip") as zf:\n    zf.open(info)\n')[0], [])
        self.assertEqual(_analyze_python_script('import builtins\nbuiltins.open("x", "r")\n')[0], [])
        self.assertEqual(_analyze_python_script('import os\nos.open("x", os.O_RDONLY | os.O_CLOEXEC)\n')[0], [])
        self.assertEqual(_analyze_python_script('import os\nos.fdopen(3, "r")\n')[0], [])

        # Dynamic/indirect evasion vectors must be caught
        self.assertIn("file_write", _analyze_python_script('from builtins import open as o\no("a.txt", "w")\n')[0])
        self.assertIn("interactive", _analyze_python_script('from builtins import input as ask\nask("?")\n')[0])
        self.assertIn("subprocess", _analyze_python_script('import os\nfn = os.system\nfn("echo 1")\n')[0])
        self.assertIn("subprocess", _analyze_python_script('import os\ngetattr(os, "system")("echo 1")\n')[0])
        self.assertIn("subprocess", _analyze_python_script('import importlib\nimportlib.import_module("subprocess")\n')[0])
        self.assertIn("network", _analyze_python_script('__import__("requests")\n')[0])
        self.assertIn("subprocess", _analyze_python_script('from os import *\nsystem("echo 1")\n')[0])
        self.assertIn("subprocess", _analyze_python_script('import os\nos.posix_spawn("/bin/echo", ["echo"], {})\n')[0])
        self.assertIn("file_write", _analyze_python_script('import os\nos.open("x", os.O_WRONLY | os.O_CREAT)\n')[0])
        self.assertIn("file_write", _analyze_python_script('from pathlib import Path\np = Path("x")\np.open(mode_var)\n')[0])

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "skill"
            create_package(base_brief(), root)
            scripts = root / "scripts"
            scripts.mkdir()
            # Commented commands in shell/ps1/js must not produce false capability positives
            (scripts / "clean.sh").write_text('# curl https://example.com\n# rm -rf /tmp/x\necho ok 2>&1 >/dev/null\n', encoding="utf-8")
            (scripts / "clean.js").write_text('// fetch("https://example.com")\n/* fs.writeFile("a", "b") */\nconst x = 1;\n', encoding="utf-8")
            (scripts / "clean.ps1").write_text('<# Invoke-WebRequest https://example.com #>\n# Set-Content a.txt hi\nWrite-Output "ok"\n', encoding="utf-8")
            clean = trust_audit(root, persist=False)
            self.assertTrue(clean["ok"])
            self.assertEqual(clean["capabilities"], [])

            # Numeric fd redirection (2>err.log) and JS fs/promises writeFile must be caught
            (scripts / "redir.sh").write_text("cmd 2>error.log\n", encoding="utf-8")
            (scripts / "esm.mjs").write_text("import { writeFile } from 'node:fs/promises';\nawait writeFile('out.txt', 'x');\n", encoding="utf-8")
            caught = trust_audit(root, persist=False)
            self.assertEqual(caught["capabilities"], ["file_write"])

            # Strict default: "deny" blocks undeclared capabilities
            write_json(root / "security/permission_policy.json", {"default": "deny", "capabilities": {}})
            strict_denied = trust_audit(root, persist=False)
            self.assertFalse(strict_denied["ok"])
            self.assertTrue(any(f["code"] == "denied-capability" for f in strict_denied["findings"]))
            with self.assertRaisesRegex(ValueError, "denied-capability"):
                package_skill(root, Path(temp) / "dist")

    def test_feedback_parser_nested_labels_route_disambiguation_and_examples(self):
        parser = FeedbackParser()
        nested = parser.parse("Problem: output: missing citations")
        self.assertEqual(len(nested["issues"]), 1)
        self.assertIn("output: missing citations", nested["issues"][0]["description"])

        inline_user = parser.parse("问题：在 User: hi 场景下误触发了")
        self.assertEqual(len(inline_user["issues"]), 1)
        self.assertEqual(inline_user["issues"][0]["type"], "trigger_false_positive")

        api_route = parser.parse("Issue: missing /health route in generated code")
        self.assertEqual(api_route["issues"][0]["type"], "missing_feature")

        skill_route = parser.parse("Issue: request was wrongly routed to another skill")
        self.assertEqual(skill_route["issues"][0]["type"], "trigger_false_positive")

        exp_actual = parser.parse("期望：输出实际文件路径\n实际：输出相对路径")
        self.assertEqual(exp_actual["examples"], [{"type": "expectation", "expected": "输出实际文件路径"}])

        convo = parser.parse("User: 翻译这段话\nAgent: 触发了代码审查\n期望：不要触发")
        self.assertEqual(convo["examples"][0], {"type": "conversation", "input": "翻译这段话", "output": "触发了代码审查"})
        self.assertEqual(convo["examples"][1], {"type": "expectation", "expected": "不要触发"})

    def test_create_direct_cli_merges_quality_checks_and_inline_io_formatting(self):
        with tempfile.TemporaryDirectory() as temp:
            direct = Path(temp) / "direct"
            proc = subprocess.run([
                sys.executable, str(ROOT / "scripts/create.py"), "Direct Skill",
                "--slug", "direct-skill", "--job", "整理会议纪要",
                "--success-signal", "每项结论有出处",
                "--quality-check", "缺失字段标未知",
                "--exclude", "- 不编造负责人",
                "--output", str(direct),
            ], capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            text = (direct / "SKILL.md").read_text(encoding="utf-8")
            manifest = json.loads((direct / "manifest.json").read_text(encoding="utf-8"))
            self.assertIn("- 每项结论有出处", text)
            self.assertIn("- 缺失字段标未知", text)
            self.assertEqual(manifest["design"]["success_signals"], ["每项结论有出处", "缺失字段标未知"])
            self.assertNotIn("- - 不编造负责人", text)
            self.assertNotIn("边界：- ", load_skill(direct)[2]["description"])

            # Multi-item inputs/outputs stay on a single bullet line
            multi = Path(temp) / "multi-io"
            create_package({
                **base_brief(),
                "name": "multi-io",
                "inputs": ["会议录音文字", "参会人列表"],
                "outputs": ["决定清单", "行动项表格"],
            }, multi)
            multi_text = (multi / "SKILL.md").read_text(encoding="utf-8")
            self.assertIn("- 输入：会议录音文字；参会人列表", multi_text)
            self.assertIn("- 输出格式：决定清单；行动项表格", multi_text)

            # ye.py create splits semicolon-separated --input-description/--output-format consistently
            semi = Path(temp) / "semi"
            ye_proc = subprocess.run([
                sys.executable, str(ROOT / "scripts/ye.py"), "create", "Semi",
                "--slug", "semi", "--job", "整理资料",
                "--input-description", "原始笔记; 参考文献",
                "--output-format", "摘要; 引用列表",
                "--output-dir", str(semi),
            ], capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(ye_proc.returncode, 0, ye_proc.stderr)
            semi_manifest = json.loads((semi / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(semi_manifest["design"]["inputs"], ["原始笔记", "参考文献"])
            self.assertEqual(semi_manifest["design"]["outputs"], ["摘要", "引用列表"])

    def test_resilience_against_invalid_utf8_null_targets_and_evolution_edge_cases(self):
        from core.adapters import _normalize_short_description
        from core.lifecycle import read_json
        from core.package import read_skill_manifest

        self.assertEqual(_normalize_short_description("  ", "  ", "a"), "Reusable Skill for a")

        with tempfile.TemporaryDirectory() as temp:
            temp = Path(temp)
            bad = temp / "bad-utf8"
            create_package(base_brief(), bad)
            (bad / "manifest.json").write_bytes(b"\xff\xfe")
            (bad / "agents/interface.yaml").write_bytes(b"\xff\xfe")
            (bad / "security").mkdir()
            (bad / "security/permission_policy.json").write_bytes(b"\xff\xfe")
            self.assertEqual(read_json(bad / "manifest.json", "fallback"), "fallback")
            self.assertEqual(read_skill_manifest(bad), {})
            findings = validate_skill(bad)
            self.assertTrue(any(f["code"] == "manifest-json" for f in findings))
            self.assertTrue(any(f["code"] == "interface-yaml" for f in findings))
            trust = trust_audit(bad, persist=False)
            self.assertFalse(trust["ok"])
            self.assertTrue(any(f["code"] == "permission-policy-invalid" for f in trust["findings"]))

            # upgrade_check handles null target_platforms without TypeError
            ver = temp / "ver-null"
            ver.mkdir()
            write_json(ver / "manifest.json", {"name": "ver-null", "version": "1.1.0", "target_platforms": None})
            prev = temp / "prev.json"
            write_json(prev, {"version": "1.0.0", "target_platforms": ["generic"]})
            upg = upgrade_check(ver, prev)
            self.assertFalse(upg["ok"])
            self.assertTrue(any("target_platforms" in issue for issue in upg["issues"]))

            # Family evolution identifies failing child path and blocks deleting shared resource
            fam = temp / "fam"
            create_package_scaffold("fam", fam, ["alpha"])
            (fam / "shared").mkdir()
            (fam / "shared/schema.md").write_text("schema\n", encoding="utf-8")
            pkg = json.loads((fam / "package.json").read_text(encoding="utf-8"))
            pkg["shared"] = ["shared/schema.md"]
            write_json(fam / "package.json", pkg)
            pkt = record_evolution(fam, build_evidence_packet(fam, FeedbackParser().parse("问题：修改包")))["path"]

            del_shared = temp / "del_shared.json"
            write_json(del_shared, {"source_sha256": tree_sha256(fam), "changes": [{"path": "shared/schema.md", "action": "delete"}]})
            with self.assertRaisesRegex(ValueError, "共享资源不存在"):
                apply_evolution(fam, pkt, del_shared)

            bad_child = temp / "bad_child.json"
            write_json(bad_child, {"source_sha256": tree_sha256(fam), "changes": [{"path": "skills/alpha/SKILL.md", "content": "broken\n"}]})
            with self.assertRaisesRegex(ValueError, r"skills/alpha"):
                apply_evolution(fam, pkt, bad_child)

            # rollback rejects target replaced by a directory cleanly
            skill = temp / "rb-dir"
            create_package(base_brief(), skill)
            pkt2 = record_evolution(skill, build_evidence_packet(skill, FeedbackParser().parse("问题：新增参考")))["path"]
            add_plan = temp / "add.json"
            write_json(add_plan, {"source_sha256": tree_sha256(skill), "changes": [{"path": "references/new.md", "content": "hello\n"}]})
            prev_add = apply_evolution(skill, pkt2, add_plan)
            replay = temp / "replay.json"
            write_json(replay, {
                "source_sha256": prev_add["source_sha256"],
                "candidate_sha256": prev_add["candidate_sha256"],
                "judge_mode": "human-review",
                "cases": [
                    {"kind": k, "input": "x", "expected": "y", "observed": "z", "status": "passed"}
                    for k in ("observed-failure", "near-neighbor")
                ],
            })
            applied = apply_evolution(skill, pkt2, add_plan, replay, apply=True)
            (skill / "references/new.md").unlink()
            (skill / "references/new.md").mkdir()
            with self.assertRaisesRegex(ValueError, "目录"):
                rollback_evolution(skill, applied["rollback_record"])


if __name__ == "__main__":
    unittest.main()
