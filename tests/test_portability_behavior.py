"""Verify discoverable artifacts and honest evidence without running agents."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core.behavior import compare_evidence, summarize_evidence
from core.generator import generate_interface
from core.lifecycle import atlas, build_skill_ir, compile_targets, install_simulate, package_manifest, package_skill, record_behavior_evidence, tree_sha256, upgrade_check
from core.package import create_package_scaffold, validate_package, validate_target
from core.review import review_skill
from core.skill_utils import validate_skill
from scripts.create import create_package
from scripts.materialize_example import materialize_example


def make_skill(root, **options):
    create_package({
        "name": "source-notes", "job": "Preserve source quotations in notes",
        "description": "Organize research notes while preserving original quotations and citations.",
        "workflow_steps": ["Read sources", "Check citations"],
        "input_description": "Source text", "output_format": "Cited notes",
        "exclusions": ["No unsupported claims"], "quality_standards": "Citations match the source",
        "author": "Tester", "license": "MIT",
        **options,
    }, root)


def evidence(source_hash, statuses=("passed", "passed")):
    suite = [
        {"id": "normal", "input": "Organize source text", "expected": "Cited notes"},
        {"id": "missing", "input": "Organize absent text", "expected": "Ask for text"},
    ]
    return {
        "schema_version": "2", "source_sha256": source_hash,
        "judge_mode": "human-review", "environment": {"client": "test-client", "model": "test-model"},
        "suite": suite,
        "cases": [{**case, "status": status, **({"reason": "Client unavailable"} if status == "not-run" else {"observed": "Actual output"})} for case, status in zip(suite, statuses)],
    }


def save(path, value):
    path.write_text(json.dumps(value), encoding="utf-8")


class PortabilityBehaviorTests(unittest.TestCase):
    def test_relative_delivery_uses_the_skill_directory_and_checks_the_exact_contents(self):
        with tempfile.TemporaryDirectory() as temp:
            project = Path(temp)
            notes, other = project / "work/notes", project / "other"
            make_skill(notes)
            make_skill(other, name="other")
            wrong = package_skill(other, project / "dist")["archive"]
            archive = Path(package_skill(notes, "dist")["archive"])
            self.assertEqual(archive.parent, notes / "dist")
            command = [sys.executable, str(ROOT / "scripts/ye.py"), "install-simulate", "work/notes", "--package-dir", "dist"]
            checked = subprocess.run(command, cwd=project, capture_output=True, encoding="utf-8")
            self.assertEqual(checked.returncode, 0, checked.stderr or checked.stdout)
            self.assertEqual(Path(json.loads(checked.stdout)["archive"]), archive)
            self.assertFalse(install_simulate(notes, project / "dist")["ok"])
            self.assertFalse(install_simulate(notes, wrong)["ok"])
            self.assertTrue(install_simulate(notes, "dist/source-notes.zip")["ok"])
            (notes / "SKILL.md").write_bytes((notes / "SKILL.md").read_bytes() + b"\nChanged workflow.\n")
            self.assertFalse(install_simulate(notes, archive)["ok"])
            (notes / "tests").mkdir()
            (notes / "tests/test.py").write_text("# optional", encoding="utf-8")
            for include in (False, True):
                packed = package_skill(notes, include_tests=include)
                self.assertTrue(install_simulate(notes, packed["archive"])["ok"])

    def test_linked_resources_must_ship_including_indirect_links(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "notes"
            make_skill(root)
            method = root / "methods/steps.md"
            method.parent.mkdir()
            asset = root / "assets/my example(1).txt"
            asset.parent.mkdir()
            asset.write_text("example", encoding="utf-8")
            method.write_text('[example](../assets/my%20example(1).txt "copy")\n'
                              '[file](<../assets/my example(1).txt>)\n[back](../SKILL.md)', encoding="utf-8")
            with (root / "SKILL.md").open("a", encoding="utf-8") as f:
                f.write("\n[Steps](methods/steps.md#start) [web](https://example.org) [top](#top)\n"
                        "`[inline](omitted.md)`\n```text\n[example](missing.md)\n```\n")
            manifest = package_manifest(root)
            mandatory = ["SKILL.md", "manifest.json", "agents"]
            for missing in ("methods", "assets"):
                manifest["source_entries"] = mandatory + [e for e in ("methods", "assets") if e != missing]
                save(root / "manifest.json", manifest)
                with self.subTest(missing=missing):
                    self.assertFalse(review_skill(root, persist=False)["ok"])
                    with self.assertRaisesRegex(ValueError, missing):
                        package_skill(root, validate_structure=True)
                    with self.assertRaisesRegex(ValueError, missing):
                        compile_targets(root, targets=["generic"])
            manifest["source_entries"] = mandatory + ["methods", "assets"]
            save(root / "manifest.json", manifest)
            packed = package_skill(root, validate_structure=True)
            self.assertTrue(install_simulate(root, packed["archive"])["ok"])
            asset.unlink()
            self.assertFalse(review_skill(root, persist=False)["ok"])
            self.assertFalse(install_simulate(root, packed["archive"])["ok"])

    def test_reference_links_follow_used_definitions_in_each_document(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "notes"
            make_skill(root)
            original = (root / "SKILL.md").read_text(encoding="utf-8")
            method = root / "methods/edit guide.md"
            method.parent.mkdir()
            for link in ("[手册][Edit   guide]", "[Edit Guide][]", "[Edit Guide]"):
                with self.subTest(link=link):
                    method.write_text("[返回][guide]\n\n[guide]: ../SKILL.md\n", encoding="utf-8")
                    (root / "SKILL.md").write_text(
                        original + f"\n{link} [web][site] [top]\n\n"
                        '[edit guide]: <methods/edit guide.md#steps> "说明"\n'
                        "[site]: https://example.org\n[top]: #start\n[unused]: unused.md\n"
                        "`[unused]`\n```md\n[unused][]\n```\n", encoding="utf-8")
                    self.assertTrue(review_skill(root, persist=False)["ok"])
                    method.write_text("![示例][image]\n\n[image]: ../assets/missing.png\n", encoding="utf-8")
                    self.assertIn("assets/missing.png", str(validate_target(root)))
                    with self.assertRaisesRegex(ValueError, "assets/missing.png"):
                        package_skill(root, validate_structure=True)

    def test_declared_shared_resource_must_ship_even_without_a_link(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "family"
            create_package_scaffold("family", root, ["collect"])
            (root / "schema.json").write_text("{}", encoding="utf-8")
            manifest = package_manifest(root)
            manifest["shared"] = ["schema.json"]
            manifest["source_entries"] = ["package.json", "router", "skills", "evals"]
            save(root / "package.json", manifest)
            self.assertIn("package-resource", {f["code"] for f in validate_package(root)["findings"]})
            self.assertFalse(review_skill(root, persist=False)["ok"])
            manifest["source_entries"].append("schema.json")
            save(root / "package.json", manifest)
            self.assertTrue(validate_package(root)["ok"])

    def test_local_review_flags_incomplete_scaffolds(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "source"
            make_skill(root, workflow_steps=[])
            report = review_skill(root, persist=False)
            self.assertEqual(report["decision"], "review")
            structure = next(g for g in report["gates"] if g["key"] == "structure")
            self.assertEqual(structure["status"], "warn")
            self.assertIn("scaffold-content", {f["code"] for f in structure["findings"]})

    def test_rejecting_bad_evidence_preserves_the_last_valid_observations(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "notes"
            make_skill(root)
            file = Path(temp) / "run.json"
            save(file, evidence(tree_sha256(root)))
            self.assertTrue(record_behavior_evidence(root, file)["ok"])
            reports = {p: p.read_bytes() for p in (root / "reports").glob("behavior_evidence.*")}
            self.assertEqual(len(reports), 2)
            for bad in ("not json", "[]", json.dumps(evidence("0" * 64))):
                file.write_text(bad, encoding="utf-8")
                self.assertFalse(record_behavior_evidence(root, file)["ok"])
                self.assertEqual(reports, {p: p.read_bytes() for p in reports})
                self.assertTrue(review_skill(root, persist=False)["behavior_verified"])
            save(file, evidence(tree_sha256(root), ("passed", "failed")))
            self.assertTrue(record_behavior_evidence(root, file)["ok"])
            self.assertEqual(review_skill(root, persist=False)["decision"], "blocked")

    def test_creation_defaults_to_one_portable_source_without_target_builds(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "source"
            make_skill(root)
            manifest = package_manifest(root)
            self.assertEqual(manifest["target_platforms"], ["generic"])
            config = yaml.safe_load((root / "agents/interface.yaml").read_text(encoding="utf-8"))
            self.assertEqual(config["compatibility"]["adapter_targets"], ["codex", "claude-code", "generic"])
            self.assertEqual(config["compatibility"]["delivery"]["target_adaptation"], "on-request")
            self.assertFalse((root / "dist").exists())
            self.assertEqual(list(root.rglob("SKILL.md")), [root / "SKILL.md"])
            self.assertEqual(list(root.rglob("adapter.json")), [])
            self.assertFalse((root / "agents/openai.yaml").exists())

    def test_explicit_design_targets_are_preserved_without_extra_platforms(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "source"
            make_skill(root, target_platforms=["claude", "generic", "claude-code"])
            self.assertEqual(package_manifest(root)["target_platforms"], ["claude-code", "generic"])
            self.assertFalse((root / "dist").exists())

    def test_invalid_design_targets_fail_before_creating_files(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "source"
            for targets in ([], "codex", ["unknown-client"], [None]):
                with self.subTest(targets=targets):
                    with self.assertRaises(ValueError):
                        make_skill(root, target_platforms=targets)
                    self.assertFalse(root.exists())

    def test_npm_package_json_does_not_turn_single_skill_into_package(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "source"
            make_skill(root)
            (root / "package.json").write_text(json.dumps({"name": "source-notes", "dependencies": {"example": "1.0.0"}}), encoding="utf-8")
            result = compile_targets(root, Path(temp) / "build", ["generic"])
            self.assertEqual(result["targets"][0]["children"], [])
            self.assertEqual(result["targets"][0]["entry_name"], "source-notes")
            self.assertEqual(package_manifest(root)["created_by"], "ye-skill-forge")
            self.assertTrue(review_skill(root)["ok"])
            archive = package_skill(root, Path(temp) / "archives")
            self.assertTrue(install_simulate(root, archive["archive"])["ok"])

    def test_existing_package_entry_uses_root_ui_and_router_native_defaults(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "family"
            create_package_scaffold("research-workbench", root, ["collect"])
            (root / "SKILL.md").write_text("---\nname: research-workbench\ndescription: Package entry for research workbench tasks.\n---\n# Entry\n\n## Workflow\nRead router.\n", encoding="utf-8")
            (root / "agents").mkdir()
            (root / "agents/interface.yaml").write_text(yaml.safe_dump({"interface": {"display_name": "Root entry", "short_description": "Root package entry for research workbench", "default_prompt": "Use $research-workbench to route this request."}}), encoding="utf-8")
            (root / "router/assets").mkdir(parents=True)
            (root / "router/agents").mkdir(parents=True)
            (root / "router/assets/icon.png").write_bytes(b"icon")
            (root / "router/agents/interface.yaml").write_text(yaml.safe_dump(generate_interface({"name": "research-workbench-router", "shell": "powershell"})), encoding="utf-8")
            (root / "router/agents/openai.yaml").write_text(yaml.safe_dump({"interface": {"display_name": "Router", "icon_small": "assets/icon.png"}, "policy": {"allow_implicit_invocation": False}, "dependencies": {"tools": ["router-tool"]}}), encoding="utf-8")
            self.assertTrue(validate_package(root)["ok"])
            result = compile_targets(root, Path(temp) / "build", ["codex"])
            self.assertEqual(result["targets"][0]["execution"]["shell"], "powershell")
            target = Path(temp) / "build/codex"
            native = yaml.safe_load((target / "agents/openai.yaml").read_text(encoding="utf-8"))
            self.assertEqual(native["interface"]["display_name"], "Root entry")
            self.assertEqual(native["interface"]["default_prompt"], "Use $research-workbench to route this request.")
            self.assertEqual(native["policy"]["allow_implicit_invocation"], False)
            self.assertEqual(native["dependencies"]["tools"], ["router-tool"])
            self.assertEqual(native["interface"]["icon_small"], "router/assets/icon.png")
            self.assertTrue((target / "router/assets/icon.png").is_file())

            (root / "agents/interface.yaml").unlink()
            (root / "router/agents/interface.yaml").write_text(yaml.safe_dump({"interface": {"display_name": "Router fallback", "short_description": "Route research requests using the family", "default_prompt": "Use $research-workbench-router", "icon_small": "assets/icon.png"}}), encoding="utf-8")
            compile_targets(root, Path(temp) / "fallback", ["codex"])
            native = yaml.safe_load((Path(temp) / "fallback/codex/agents/openai.yaml").read_text(encoding="utf-8"))
            self.assertEqual(native["interface"]["icon_small"], "router/assets/icon.png")
            self.assertFalse(native["policy"]["allow_implicit_invocation"])

            root_native = root / "agents/openai.yaml"
            original = b'interface:\n  display_name: "Custom native"\npolicy:\n  allow_implicit_invocation: true\n'
            root_native.write_bytes(original)
            compile_targets(root, Path(temp) / "root-native", ["codex"])
            self.assertEqual((Path(temp) / "root-native/codex/agents/openai.yaml").read_bytes(), original)

    def test_unconsumed_native_metadata_is_preserved_without_parsing(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "source"
            make_skill(root)
            native = root / "agents/openai.yaml"
            original = b"interface: [invalid-yaml\n"
            native.write_bytes(original)
            compile_targets(root, Path(temp) / "build", ["codex", "claude-code", "generic"])
            for platform in ("codex", "claude-code", "generic"):
                self.assertEqual((Path(temp) / "build" / platform / "agents/openai.yaml").read_bytes(), original)

    def test_thin_entry_inherits_router_native_policy_dependencies_and_assets(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "family"
            create_package_scaffold("research-workbench", root, ["collect"])
            (root / "router/agents").mkdir()
            (root / "router/assets").mkdir()
            (root / "router/assets/icon.png").write_bytes(b"icon")
            config = {"interface": {"display_name": "Router", "short_description": "Route research requests using the family", "default_prompt": "Use $research-workbench-router", "icon_small": "./assets/icon.png"}, "policy": {"allow_implicit_invocation": False}, "dependencies": {"tools": [{"type": "mcp", "value": "test-tool"}]}}
            file = root / "router/agents/openai.yaml"
            file.write_text(yaml.safe_dump(config), encoding="utf-8")
            original = file.read_bytes()
            compile_targets(root, Path(temp) / "build", ["codex"])
            target = Path(temp) / "build/codex"
            native = yaml.safe_load((target / "agents/openai.yaml").read_text(encoding="utf-8"))
            self.assertEqual(native["policy"], config["policy"])
            self.assertEqual(native["dependencies"], config["dependencies"])
            self.assertEqual(native["interface"]["icon_small"], "router/assets/icon.png")
            self.assertEqual(native["interface"]["default_prompt"], "Use $research-workbench to complete the requested task.")
            self.assertEqual((target / "router/agents/openai.yaml").read_bytes(), original)

    def test_invalid_or_mismatched_package_root_blocks_review_and_install(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "family"
            create_package_scaffold("research-workbench", root, ["collect"])
            save(root / "evals/route_cases.json", [{"input": "Collect sources", "expected": "collect"}, {"input": "Unrelated request", "expected": "out-of-scope"}, {"input": "Ambiguous request", "expected": "clarify"}])
            self.assertTrue(validate_package(root)["ok"])
            for text in ("# No frontmatter\n", "---\nname: different-name\ndescription: Read the research Router to complete requests.\n---\n# Entry\nRead Router.\n"):
                with self.subTest(text=text):
                    (root / "SKILL.md").write_text(text, encoding="utf-8")
                    self.assertFalse(validate_package(root)["ok"])
                    self.assertFalse(review_skill(root)["ok"])
                    archive = package_skill(root, Path(temp) / "archives")
                    self.assertFalse(install_simulate(root, archive["archive"])["ok"])

    def test_manifest_family_can_include_unrelated_npm_package_json(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "family"
            create_package_scaffold("research-workbench", root, ["collect"])
            (root / "package.json").rename(root / "manifest.json")
            router = root / "router/SKILL.md"
            router.write_text(router.read_text(encoding="utf-8").replace("../package.json", "../manifest.json"), encoding="utf-8")
            save(root / "package.json", {"name": "script-dependencies", "dependencies": {}})
            save(root / "evals/route_cases.json", [{"input": "Collect sources", "expected": "collect"}, {"input": "Unrelated request", "expected": "out-of-scope"}, {"input": "Ambiguous request", "expected": "clarify"}])
            self.assertTrue(validate_package(root)["ok"])
            self.assertEqual(package_manifest(root)["name"], "research-workbench")
            compile_targets(root, Path(temp) / "build", ["generic"])
            target = Path(temp) / "build/generic"
            self.assertTrue(validate_package(target)["ok"])
            archive = package_skill(target, Path(temp) / "archives")
            self.assertTrue(install_simulate(target, archive["archive"])["ok"])

    def test_ye_distribution_includes_license_without_licensing_user_skills(self):
        with tempfile.TemporaryDirectory() as temp:
            source_license = (ROOT / "LICENSE").read_bytes()
            with patch("core.lifecycle.write_report", side_effect=lambda _root, _name, value, *args, **kwargs: value):
                compile_targets(ROOT, Path(temp) / "engine", ["generic"])
                archive = package_skill(ROOT, Path(temp) / "engine-archives")
            self.assertEqual((Path(temp) / "engine/generic/LICENSE").read_bytes(), source_license)
            with zipfile.ZipFile(archive["archive"]) as handle:
                self.assertEqual(handle.read("LICENSE"), source_license)
            self.assertEqual((ROOT / "LICENSE").read_bytes(), source_license)
            user = Path(temp) / "user"
            make_skill(user)
            compile_targets(user, Path(temp) / "user-build", ["generic"])
            self.assertFalse((Path(temp) / "user-build/generic/LICENSE").exists())

    def test_source_entries_follow_the_manifest_and_not_the_skill_name(self):
        with tempfile.TemporaryDirectory() as temp:
            for slug, restricted in (("ye-skill-forge", False), ("business-notes", True)):
                with self.subTest(slug=slug):
                    skill = Path(temp) / slug
                    make_skill(skill, name=slug)
                    manifest = package_manifest(skill)
                    if restricted:
                        manifest["source_entries"] = ["SKILL.md", "manifest.json", "agents"]
                        (skill / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
                    before = tree_sha256(skill)
                    material = skill / "参考资料" / "notes.md"
                    material.parent.mkdir()
                    material.write_text("original", encoding="utf-8")
                    self.assertEqual(tree_sha256(skill) == before, restricted)
                    archive = package_skill(skill)
                    with zipfile.ZipFile(archive["archive"]) as handle:
                        self.assertEqual("参考资料/notes.md" in handle.namelist(), not restricted)
                        self.assertIn("SKILL.md", handle.namelist())
                    (skill / "SKILL.md").write_text("changed", encoding="utf-8")
                    self.assertNotEqual(before, tree_sha256(skill))

    def test_invalid_source_entries_do_not_produce_a_partial_archive(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "notes"
            make_skill(root)
            manifest = package_manifest(root)
            for entries in ("*", [], [1], ["SKILL.md"], ["manifest.json"], ["../outside", "manifest.json", "SKILL.md"]):
                with self.subTest(entries=entries):
                    manifest["source_entries"] = entries
                    (root / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
                    with self.assertRaisesRegex(ValueError, "source_entries"):
                        package_skill(root)
                    self.assertFalse(list((root / "dist").glob("*.zip")))

    def test_extracted_ye_can_create_from_a_project_without_git_or_fixed_depth(self):
        with tempfile.TemporaryDirectory() as temp:
            project = Path(temp) / "工作空间"
            engine = project / "tools" / "local" / "ye-skill-forge"
            with patch("core.lifecycle.write_report", side_effect=lambda _root, _name, value, *a, **kw: value):
                archive = package_skill(ROOT, Path(temp) / "archives")
            with zipfile.ZipFile(archive["archive"]) as handle:
                handle.extractall(engine)
            self.assertFalse((engine / ".git").exists())
            self.assertFalse((engine / "tests").exists())
            self.assertTrue((engine / "docs/usage.md").is_file())
            commands = (
                ["ye.py", "create", "Notes", "--slug", "notes", "--job", "整理资料"],
                ["create.py", "Notes", "--slug", "notes", "--job", "整理资料"],
                ["ye.py", "package-init", "family", "--child", "notes"],
            )
            for args in commands:
                cmd = [sys.executable, str(engine / "scripts" / args[0]), *args[1:]]
                inside = subprocess.run(cmd, cwd=engine / "scripts", capture_output=True, encoding="utf-8")
                self.assertNotEqual(inside.returncode, 0)
                self.assertIn("业务项目", inside.stderr + inside.stdout)
                self.assertFalse((engine.parents[1] / ".ye").exists())
            package_init = [sys.executable, str(engine / "scripts/ye.py"), "package-init", "family", "--child", "notes"]
            created = subprocess.run(package_init, cwd=project, capture_output=True, encoding="utf-8")
            self.assertEqual(created.returncode, 0, created.stdout + created.stderr)
            self.assertTrue(validate_package(project / ".ye/skills/family")["ok"])

    def test_upgrade_check_normalizes_legacy_platform_aliases(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "skill"
            root.mkdir()
            (root / "manifest.json").write_text(json.dumps({"name": "skill", "version": "2.2.0", "owner": "Ye", "license": "MIT", "review_cadence": "quarterly", "target_platforms": ["codex", "claude-code", "generic"]}), encoding="utf-8")
            previous = Path(temp) / "previous.json"
            previous.write_text(json.dumps({"version": "2.1.0", "target_platforms": ["openai", "claude", "generic", "agent-skills-compatible", "vscode"]}), encoding="utf-8")
            result = upgrade_check(root, previous)
            self.assertTrue(result["ok"])
            self.assertEqual(result["recommended"], "patch-or-minor")
            current = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
            current["target_platforms"].remove("codex")
            save(root / "manifest.json", current)
            self.assertFalse(upgrade_check(root, previous)["ok"])

    def test_adapters_preserve_resources_and_native_policy(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "source"
            make_skill(root)
            (root / "references").mkdir()
            (root / "references/source.md").write_text("Quoted source", encoding="utf-8")
            (root / "assets").mkdir()
            icon = b"<svg/>"
            (root / "assets/icon.svg").write_bytes(icon)
            config = {"interface": {"display_name": "Existing", "icon_small": "./assets/icon.svg"}, "policy": {"allow_implicit_invocation": False}, "dependencies": {"tools": []}}
            native = root / "agents/openai.yaml"
            native.write_text(yaml.safe_dump(config), encoding="utf-8")
            original = native.read_bytes()
            original_source = (root / "SKILL.md").read_bytes()
            result = compile_targets(root, Path(temp) / "build", ["codex", "claude-code", "generic"])
            for adapter in result["targets"]:
                target = Path(temp) / "build" / adapter["target"]
                self.assertEqual((target / "SKILL.md").read_bytes(), original_source)
                self.assertEqual((target / "agents/openai.yaml").read_bytes(), original)
                self.assertTrue((target / "references/source.md").is_file())
                self.assertFalse(adapter["runtime_behavior_verified"])
                self.assertFalse(adapter["execution"]["scheduler_included"])
                self.assertEqual(adapter["execution"]["shell"], "environment")
                self.assertEqual((target / "assets/icon.svg").read_bytes(), icon)
            archive = package_skill(root, Path(temp) / "archive")
            with zipfile.ZipFile(archive["archive"]) as handle:
                self.assertEqual(handle.read("agents/openai.yaml"), original)
                self.assertEqual(handle.read("assets/icon.svg"), icon)
                self.assertEqual(handle.read("SKILL.md"), original_source)
                self.assertNotIn("adapter.json", handle.namelist())
                self.assertFalse(any(name.startswith(("codex/", "claude-code/", "generic/", "dist/")) for name in handle.namelist()))
            self.assertTrue(install_simulate(root, archive["archive"])["ok"])

    def test_codex_generates_ui_metadata_without_opt_out(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "source"
            make_skill(root)
            result = compile_targets(root, Path(temp) / "build", ["codex", "openai"])
            for target in ("codex", "openai"):
                config = yaml.safe_load((Path(temp) / "build" / target / "agents/openai.yaml").read_text(encoding="utf-8"))
                self.assertIn("$source-notes", config["interface"]["default_prompt"])
                self.assertNotIn("policy", config)
                self.assertNotIn("compatibility", config)
            self.assertEqual(result["targets"][1]["platform"], "codex")
            self.assertFalse((root / "agents/openai.yaml").exists())

    def test_family_has_root_entry_and_all_relative_resources(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "family"
            create_package_scaffold("research-workbench", root, ["collect", "synthesize"])
            (root / "shared").mkdir()
            (root / "shared/schema.md").write_text("Shared schema", encoding="utf-8")
            (root / "router/agents").mkdir()
            (root / "router/agents/interface.yaml").write_text(yaml.safe_dump({"interface": {"display_name": "Research", "short_description": "Route research tasks to reusable methods", "default_prompt": "Use $research-workbench-router"}}), encoding="utf-8")
            result = compile_targets(root, Path(temp) / "build", ["codex", "claude-code", "generic"])
            for adapter in result["targets"]:
                target = Path(temp) / "build" / adapter["target"]
                self.assertTrue(validate_package(target)["ok"])
                self.assertFalse(any(item["severity"] == "error" for item in validate_skill(target)))
                text = (target / "SKILL.md").read_text(encoding="utf-8")
                self.assertIn("router/SKILL.md", text)
                self.assertTrue((target / "skills/collect/SKILL.md").is_file())
                self.assertTrue((target / "shared/schema.md").is_file())
                self.assertFalse(adapter["child_discovery_required"])
                self.assertEqual(adapter["entry_name"], "research-workbench")
                if adapter["platform"] == "codex":
                    interface = yaml.safe_load((target / "agents/openai.yaml").read_text(encoding="utf-8"))["interface"]
                    self.assertEqual(interface["default_prompt"], "Use $research-workbench to complete the requested task.")
            self.assertFalse((root / "SKILL.md").exists())

    def test_interface_is_not_bound_to_powershell(self):
        self.assertEqual(generate_interface({"name": "notes"})["compatibility"]["execution"]["shell"], "environment")
        self.assertEqual(generate_interface({"name": "notes", "shell": "bash"})["compatibility"]["execution"]["shell"], "bash")

    def test_adapter_reports_existing_shell_requirement(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "source"
            make_skill(root)
            file = root / "agents/interface.yaml"
            config = yaml.safe_load(file.read_text(encoding="utf-8"))
            config["compatibility"]["execution"]["shell"] = "powershell"
            file.write_text(yaml.safe_dump(config), encoding="utf-8")
            original = file.read_bytes()
            result = compile_targets(root, Path(temp) / "build", ["generic"])
            self.assertEqual(result["targets"][0]["execution"]["shell"], "powershell")
            self.assertEqual((Path(temp) / "build/generic/agents/interface.yaml").read_bytes(), original)

    def test_repository_examples_compile_package_and_install(self):
        with tempfile.TemporaryDirectory() as temp:
            for example in ("note-cleanup", "research-package", "incident-diagnosis"):
                root = Path(temp) / example
                materialize_example(example, root)
                output = Path(temp) / (example + "-targets")
                compile_targets(root, output, ["codex", "claude-code", "generic"])
                for platform in ("codex", "claude-code", "generic"):
                    target = output / platform
                    archive = package_skill(target, Path(temp) / (example + "-" + platform))
                    self.assertTrue(install_simulate(target, archive["archive"])["ok"])
                    if example == "research-package":
                        self.assertTrue((target / "shared/evidence-schema.md").is_file())
                        self.assertTrue((target / "skills/evidence-synthesis/SKILL.md").is_file())
                        ir = build_skill_ir(target)
                        self.assertEqual(ir["contract"]["child_count"], 2)
                        self.assertTrue(ir["contract"]["has_router"])
                        self.assertEqual(ir["source"], "SKILL.md")

    def test_failed_record_is_stored_and_blocks_review(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "source"
            make_skill(root)
            record = evidence(tree_sha256(root), ("passed", "failed"))
            file = Path(temp) / "run.json"
            save(file, record)
            result = record_behavior_evidence(root, file)
            self.assertTrue(result["ok"])
            self.assertFalse(result["behavior_verified"])
            self.assertEqual(result["counts"]["failed"], 1)
            self.assertEqual(result["pass_rate"], 0.5)
            stored = json.loads((root / "reports/behavior_evidence.json").read_text(encoding="utf-8"))
            self.assertEqual(stored["cases"], record["cases"])
            review = review_skill(root)
            self.assertFalse(review["ok"])
            self.assertEqual(next(item for item in review["gates"] if item["key"] == "behavior")["status"], "block")

    def test_not_run_is_not_a_failure_or_success(self):
        result = summarize_evidence(evidence("a" * 64, ("passed", "not-run")))
        self.assertTrue(result["ok"])
        self.assertFalse(result["behavior_verified"])
        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["pass_rate"], 1)
        self.assertEqual(result["completion_rate"], 0.5)
        self.assertEqual(result["counts"]["executed"], 1)

    def test_denominator_cannot_drop_or_duplicate_cases(self):
        record = evidence("a" * 64)
        record["cases"].pop()
        self.assertFalse(summarize_evidence(record)["ok"])
        record = evidence("a" * 64)
        record["cases"].append(record["cases"][0])
        self.assertFalse(summarize_evidence(record)["ok"])
        record = evidence("a" * 64)
        record["cases"][0]["expected"] = "Easier condition"
        self.assertFalse(summarize_evidence(record)["ok"])

    def test_comparison_reports_regression_despite_equal_pass_rates(self):
        baseline = evidence("a" * 64, ("passed", "failed"))
        candidate = evidence("b" * 64, ("failed", "passed"))
        result = compare_evidence(baseline, candidate)
        self.assertTrue(result["ok"])
        self.assertEqual(result["fixed"], ["missing"])
        self.assertEqual(result["regressed"], ["normal"])
        legacy_flags = evidence("c" * 64)
        for case in legacy_flags["cases"]:
            case["status"] = None
            case["passed"] = True
        self.assertEqual(compare_evidence(baseline, legacy_flags)["fixed"], ["missing"])
        candidate["environment"]["model"] = "another-model"
        self.assertFalse(compare_evidence(baseline, candidate)["ok"])
        self.assertFalse(compare_evidence(baseline, evidence("b" * 64, ("passed", "not-run")))["ok"])

    def test_usage_matches_case_ids_and_never_treats_missing_measurements_as_zero(self):
        baseline, candidate = evidence("a" * 64), evidence("b" * 64)
        self.assertNotIn("usage", compare_evidence(baseline, candidate))
        baseline["cases"][0].update(input_tokens=2000, output_tokens=75, duration_ms=100)
        baseline["cases"][1].update(input_tokens=500, tool_call_count=1)
        candidate["cases"][0].update(input_tokens=1000, output_tokens=90)
        candidate["cases"][1].update(input_tokens=600, tool_call_count=0)
        candidate["cases"].reverse()
        result = compare_evidence(baseline, candidate)
        self.assertEqual((result["fixed"], result["regressed"]), ([], []))
        usage = result["usage"]
        self.assertEqual(usage["input_tokens"], {
            "matched": 2, "excluded": [], "baseline": 2500, "candidate": 1600, "delta": -900,
        })
        self.assertEqual(usage["output_tokens"]["delta"], 15)
        self.assertEqual(usage["output_tokens"]["excluded"], ["missing"])
        self.assertEqual(usage["tool_call_count"]["delta"], -1)
        self.assertEqual(usage["duration_ms"], {"matched": 0, "excluded": ["missing", "normal"]})

    def test_usage_does_not_count_early_failures_as_savings(self):
        baseline = evidence("a" * 64, ("failed", "passed"))
        candidate = evidence("b" * 64, ("passed", "failed"))
        for record in (baseline, candidate):
            for case in record["cases"]:
                case["input_tokens"] = 10 if case["status"] == "failed" else 100
        result = compare_evidence(baseline, candidate)
        self.assertEqual(result["fixed"], ["normal"])
        self.assertEqual(result["regressed"], ["missing"])
        self.assertNotIn("delta", result["usage"]["input_tokens"])

    def test_usage_rejects_invalid_values_and_unexecuted_measurements(self):
        for value in (-1, True, 1.5, "3", None):
            with self.subTest(value=value):
                record = evidence("a" * 64)
                record["cases"][0]["input_tokens"] = value
                self.assertFalse(summarize_evidence(record)["ok"])
                self.assertFalse(compare_evidence(record, evidence("b" * 64))["ok"])
        record = evidence("b" * 64, ("passed", "not-run"))
        record["cases"][1]["duration_ms"] = 0
        self.assertFalse(summarize_evidence(record)["ok"])

    def test_cli_comparison_is_read_only_and_does_not_schedule(self):
        with tempfile.TemporaryDirectory() as temp:
            baseline = Path(temp) / "baseline.json"
            candidate = Path(temp) / "candidate.json"
            before, after = evidence("a" * 64, ("failed", "passed")), evidence("b" * 64)
            before["cases"][1]["duration_ms"] = 450
            after["cases"][1]["duration_ms"] = 320
            save(baseline, before)
            save(candidate, after)
            command = [sys.executable, "-B", str(ROOT / "scripts/ye.py"), "behavior-compare", "--baseline-file", str(baseline), "--candidate-file", str(candidate)]
            result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(result.returncode, 0, result.stderr)
            comparison = json.loads(result.stdout)
            self.assertEqual(comparison["fixed"], ["normal"])
            self.assertEqual(comparison["usage"]["duration_ms"]["delta"], -130)
            self.assertEqual(sorted(item.name for item in Path(temp).iterdir()), ["baseline.json", "candidate.json"])

    def test_malformed_records_return_findings(self):
        for key in ("schema_version", "judge_mode"):
            record = evidence("a" * 64)
            record[key] = []
            self.assertFalse(summarize_evidence(record)["ok"])
        record = evidence("a" * 64)
        record["cases"][0]["status"] = {}
        self.assertFalse(summarize_evidence(record)["ok"])

    def test_atlas_detects_chinese_overlap_and_codex_preserves_chinese_short_description(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = Path(temp)
            s1 = ws / "skill-a"
            s2 = ws / "skill-b"
            make_skill(s1, name="meeting-a", job="把会议记录整理为结构化纪要", description="将会议记录整理为结构化纪要并提取行动项。")
            make_skill(s2, name="meeting-b", job="整理会议记录并提取行动项", description="整理会议记录并提取行动项与未决问题。")
            compile_targets(s1, s1 / "dist/targets", ["codex"])
            native = yaml.safe_load((s1 / "dist/targets/codex/agents/openai.yaml").read_text(encoding="utf-8"))
            self.assertEqual(native["interface"]["short_description"], "把会议记录整理为结构化纪要")
            self.assertNotIn("Reusable Skill for", native["interface"]["short_description"])
            result = atlas(ws, persist=False)
            self.assertEqual(len(result["skills"]), 2)
            self.assertEqual(len(result["collisions"]), 1)
            self.assertFalse((ws / "reports").exists())


if __name__ == "__main__":
    unittest.main()
