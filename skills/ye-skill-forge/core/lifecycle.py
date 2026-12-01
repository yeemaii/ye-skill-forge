"""Ye 的轻量生命周期能力：IR、信任、交付、运营和组合审查。"""

import ast
import contextlib
import hashlib
import json
import os
import re
import shutil
import tempfile
import threading
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path

from core.skill_utils import is_within, load_skill, validate_skill
from core.adapters import TARGETS, TARGET_ALIASES, adapt_target
from core.behavior import summarize_evidence
from core.package import read_skill_manifest


GENERATED_DIRS = {"reports", "dist", ".git", "__pycache__", ".codex", ".ye", ".venv", "venv", "env", ".pytest_cache", ".mypy_cache", ".idea", ".vscode"}
LOCAL_FILES = {".DS_Store", "Thumbs.db", "desktop.ini", ".coverage"}
ENV_TEMPLATES = {".env.example", ".env.sample", ".env.template"}
SECRET_PATTERNS = (
    re.compile(r"(?i)(api[_-]?key|secret|token|password)[\"']?\s*[:=]\s*[\"'][^\"'\r\n]{8,}[\"']"),
    re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
)
ENV_SECRET_NAME = re.compile(r"(?:^|_)(?:API_?KEY|ACCESS_KEY|PRIVATE_KEY|SECRET|TOKEN|PASSWORD)(?:_|$)", re.IGNORECASE)
ENV_PLACEHOLDER = re.compile(r"^(?:your[-_].+|replace[-_].+|change[-_]?(?:me|this)|placeholder|example|sample|dummy|<[^>]+>|\$\{[^}]+\})$", re.IGNORECASE)
CAPABILITY_PATTERNS = {
    "subprocess": re.compile(r"(?m)^\s*(?:import|from)\s+subprocess\b|\b(?:subprocess\.\w+|os\.system|os\.popen)\s*\("),
    "network": re.compile(r"(?m)^\s*(?:import|from)\s+(?:requests|urllib\.request|urllib3|httpx|socket|aiohttp)\b|\b(?:requests\.(?:get|post|put|delete|head|patch|request|Session)|urllib\.request|httpx\.\w+|socket\.socket)\b"),
    "file_write": re.compile(r"\.(?:write_text|write_bytes)\s*\(|\bopen\([^\n]*['\"][wax+]"),
    "interactive": re.compile(r"(?<!\.)\binput\s*\(|\bprompt_toolkit\b"),
}
SHELL_SCRIPT_EXTENSIONS = {".sh", ".bash", ".zsh", ".ps1", ".bat", ".cmd"}
JS_TS_SCRIPT_EXTENSIONS = {".js", ".mjs", ".cjs", ".ts"}
NON_PY_SCRIPT_EXTENSIONS = SHELL_SCRIPT_EXTENSIONS | JS_TS_SCRIPT_EXTENSIONS | {".rb", ".pl"}
NON_PY_CAPABILITY_PATTERNS = {
    "network": re.compile(r"(?i)\b(?:curl|wget|Invoke-WebRequest|Invoke-RestMethod|iwr|irm|nc|netcat|fetch|axios)\b|\bhttps?\.request\b|\bnet\.connect\b"),
    "subprocess": re.compile(r"(?i)\b(?:child_process|Start-Process|Invoke-Expression|iex)\b|\b(?:bash|sh|zsh|cmd|powershell|pwsh)\s+(?:-c|/c|-Command)\b"),
    "file_write": re.compile(r"(?i)\b(?:Set-Content|Add-Content|Out-File|Remove-Item|New-Item|tee)\b|\b(?:rm|mv|cp)\s+(?:-[A-Za-z]+\s+)*\S|\bfs\.(?:writeFile|appendFile|rm|unlink|mkdir|rename|copyFile)\w*\b|\b(?:Bun\.write|Deno\.writeTextFile|Deno\.writeFile)\b"),
    "interactive": re.compile(r"(?i)\bread\s+-[A-Za-z]*p\b|\bRead-Host\b"),
}
JS_FS_IMPORT_PATTERN = re.compile(r"""(?:from\s+['"](?:node:)?fs(?:/promises)?['"]|require\s*\(\s*['"](?:node:)?fs(?:/promises)?['"]\s*\))""")
JS_FS_DIRECT_WRITE_PATTERN = re.compile(r"\b(?:writeFile|writeFileSync|appendFile|appendFileSync|rm|rmSync|unlink|unlinkSync|mkdir|mkdirSync|rename|renameSync|copyFile|copyFileSync)\s*\(")
SHELL_REDIRECT_WRITE_PATTERN = re.compile(r"(?<![=<>-])>{1,2}\s*(?!&)(?!/dev/null\b)[\w./$~\"'`]")
ARGPARSE_PATTERN = re.compile(r"(?m)^\s*(?:import|from)\s+argparse\b|\bargparse\.ArgumentParser\b")
NETWORK_MODULES = {"requests", "urllib.request", "urllib3", "httpx", "aiohttp", "socket", "http.client", "ftplib", "smtplib", "websockets", "paramiko", "grpc", "xmlrpc"}
SUBPROCESS_MODULES = {"subprocess", "pty"}
OS_WRITE_FUNCS = {"remove", "unlink", "rename", "replace", "mkdir", "makedirs", "rmdir", "removedirs", "chmod"}
OS_READONLY_FLAGS = {
    "O_RDONLY", "O_BINARY", "O_CLOEXEC", "O_NONBLOCK", "O_NOFOLLOW",
    "O_DIRECTORY", "O_NOCTTY", "O_NOATIME", "O_LARGEFILE", "O_TEXT", "O_SEQUENTIAL", "O_RANDOM",
}
SHUTIL_WRITE_PREFIXES = ("copy", "make_archive", "unpack_archive")
SHUTIL_WRITE_FUNCS = {"move", "rmtree"}
PATH_WRITE_METHODS = {"write_text", "write_bytes", "unlink", "rmdir", "mkdir", "rename", "replace", "touch", "chmod", "symlink_to", "hardlink_to", "extractall", "extract"}
OPEN_TWO_ARG_MODULES = {"builtins", "io", "codecs", "tarfile", "gzip", "bz2", "lzma"}
MODE_LITERAL_PATTERN = re.compile(r"^[rwxabtU+]+$")


def utc_now():
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def read_json(path, default=None):
    path = Path(path)
    if not path.is_file():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return default


def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    return path


def write_report(root, name, value, title="Ye 报告", *, persist=True):
    if not persist:
        return value
    root = Path(root).resolve()
    report_dir = (root / "reports").resolve()
    if root not in report_dir.parents:
        raise ValueError("reports 目录不能通过链接超出目标边界")
    report_dir.mkdir(parents=True, exist_ok=True)
    for extension in ("json", "md"):
        if root not in (report_dir / f"{name}.{extension}").resolve().parents:
            raise ValueError("报告文件不能通过链接超出目标边界")
    json_path = write_json(report_dir / f"{name}.json", value)
    lines = [f"# {title}", "", f"生成时间：{utc_now()}", ""]
    if isinstance(value, dict):
        if "ok" in value:
            lines.append(f"状态：{'通过' if value['ok'] else '需要处理'}")
        for key, item in value.items():
            if key in {"ok", "generated_at"}:
                continue
            if isinstance(item, (str, int, float, bool)) or item is None:
                lines.append(f"- {key}: {item}")
        if name == "review":
            lines.extend(["", "## 检查结果", "", "| 检查 | 状态 |", "| --- | --- |"])
            for gate in value.get("gates", []):
                lines.append(f"| {gate['key']} | {gate['status']} |")
            lines.extend(["", "checked 仅表示静态或契约检查完成，不表示行为通过。", "", "## 发现与缺口", ""])
            for gate in value.get("gates", []):
                if gate.get("reason"):
                    lines.append(f"- {gate['key']}: {gate['reason']}")
                findings = gate.get("findings", gate.get("details", {}).get("findings", []))
                for finding in findings:
                    if finding.get("severity") != "info":
                        lines.append(f"- {gate['key']}: {finding.get('message', finding.get('code'))}")
                for child in gate.get("children", []):
                    lines.append(f"- {child['name']}: {child['decision']}，详情保存在综合 JSON 的 children 中")
            for item in value.get("skipped", []):
                lines.append(f"- 跳过 {item['key']}: {item['reason']}")
    lines.extend(["", "机器可读证据：" + json_path.name])
    (report_dir / f"{name}.md").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    return value


def package_manifest(root):
    return read_skill_manifest(root)


def is_skill_package(root):
    return package_manifest(root).get("package_type") in ("skill-package", "skill-family")


def iter_source_files(root):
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


def tree_sha256(root):
    digest = hashlib.sha256()
    entries = []
    for path, rel in iter_source_files(root):
        entries.append((rel.as_posix(), path))
    for rel_name, path in sorted(entries):
        digest.update(rel_name.encode("utf-8"))
        digest.update(b"\0")
        digest.update(path.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()


def _distribution_files(root, *, include_tests=False):
    files = [
        (path, rel)
        for path, rel in iter_source_files(root)
        if include_tests or "tests" not in rel.parts
    ]
    engine_root = Path(__file__).resolve().parents[1]
    license_file = (engine_root.parents[1] / "LICENSE") if len(engine_root.parents) > 1 else None
    # Keep the canonical license at repository level, but include it when
    # distributing Ye itself. User-created Skills do not inherit it.
    if (
        Path(root).resolve() == engine_root
        and license_file is not None
        and license_file.is_file()
        and not any(rel == Path("LICENSE") for _source, rel in files)
    ):
        files.append((license_file, Path("LICENSE")))
    return files


def build_skill_ir(root):
    root = Path(root).resolve()
    manifest = package_manifest(root)
    if is_skill_package(root):
        from core.package import package_children, validate_package
        if not validate_package(root)["ok"]:
            raise ValueError("SkillPackage 结构无效，先运行 package-validate")
        children = package_children(root, manifest)
        return {
            "schema_version": "2.0",
            "generated_at": utc_now(),
            "source": "SKILL.md" if (root / "SKILL.md").is_file() else None,
            "identity": {"name": manifest.get("name"), "description": manifest.get("description", "")},
            "contract": {"package_type": manifest.get("package_type"), "has_router": bool(manifest.get("router")), "child_count": len(children), "has_handoff": bool((manifest.get("contracts") or {}).get("handoff"))},
            "resources": {"children": [{"name": item["name"], "path": item["path"]} for item in children], "shared": manifest.get("shared", [])},
            "composition": {"router": manifest.get("router"), "routing": manifest.get("routing", {}), "handoff": (manifest.get("contracts") or {}).get("handoff", {})},
            "risk": {"maturity_tier": manifest.get("maturity_tier", "scaffold"), "target_platforms": manifest.get("target_platforms", ["generic"])},
        }
    root, skill_file, metadata, _frontmatter, body = load_skill(root)
    headings = [line.lstrip("#").strip() for line in body.splitlines() if line.startswith("#")]
    eval_files = [p.relative_to(root).as_posix() for p in (root / "evals").rglob("*") if p.is_file()] if (root / "evals").is_dir() else []
    scripts = [p.relative_to(root).as_posix() for p in (root / "scripts").glob("*.py")] if (root / "scripts").is_dir() else []
    manifest = package_manifest(root)
    design = manifest.get("design", {}) if isinstance(manifest.get("design", {}), dict) else {}
    routing = manifest.get("routing", {}) if isinstance(manifest.get("routing", {}), dict) else {}
    return {
        "schema_version": "2.0",
        "generated_at": utc_now(),
        "source": skill_file.relative_to(root).as_posix(),
        "identity": {"name": metadata.get("name"), "description": metadata.get("description", "")},
        "contract": {
            "headings": headings,
            "has_workflow": any(
                "workflow" in h.lower()
                or any(term in h for term in ("流程", "生命周期", "工作流", "工作模式", "工作方式", "步骤", "创建", "方法", "做法", "执行"))
                for h in headings
            ),
            "has_input_output": any(
                "input" in h.lower()
                or "output" in h.lower()
                or any(term in h for term in ("输入", "输出", "交付", "契约", "产物", "材料"))
                for h in headings
            ),
            "has_boundaries": any(
                "bound" in h.lower()
                or "scope" in h.lower()
                or any(term in h for term in ("范围", "边界", "非目标", "门禁", "限制", "触发", "适用"))
                for h in headings
            ),
            "has_root_problem": bool(design.get("root_problem")),
            "has_routing_boundary": bool(design.get("triggers") or design.get("near_neighbors")),
            "has_success_signals": bool(design.get("success_signals")),
        },
        "intent": {
            "root_problem": design.get("root_problem", ""),
            "root_confirmed": bool(design.get("root_confirmed", False)),
            "target_user": design.get("target_user", ""),
            "triggers": design.get("triggers", []),
            "near_neighbors": design.get("near_neighbors", []),
            "success_signals": design.get("success_signals", []),
            "pattern": design.get("pattern", "single-procedural-skill"),
            "assumptions": design.get("assumptions", []),
            "missing": design.get("missing", []),
            "readiness": design.get("readiness"),
        },
        "composition": {
            "package_type": manifest.get("package_type"),
            "router": manifest.get("router"),
            "children": manifest.get("children", []),
            "routing": routing,
            "handoff": (manifest.get("contracts") or {}).get("handoff", {}) if isinstance(manifest.get("contracts", {}), dict) else {},
        },
        "resources": {"scripts": scripts, "evals": eval_files},
        "risk": {
            "maturity_tier": manifest.get("maturity_tier", "scaffold"),
            "owner": manifest.get("owner"),
            "review_cadence": manifest.get("review_cadence"),
            "target_platforms": manifest.get("target_platforms", ["generic"]),
        },
    }


def skill_ir(root, *, persist=True):
    result = build_skill_ir(root)
    return write_report(root, "skill_ir", result, "Skill IR", persist=persist)


def _env_template_has_secret(text):
    if SECRET_PATTERNS[1].search(text):
        return True
    for line in text.splitlines():
        assignment = re.match(r"\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*?)\s*$", line)
        if not assignment or not ENV_SECRET_NAME.search(assignment[1]):
            continue
        value = assignment[2]
        if value.startswith(("'", '"')):
            quote = value[0]
            end = value.find(quote, 1)
            value = value[1:end] if end >= 0 else value[1:]
        else:
            value = re.split(r"\s+#", value, maxsplit=1)[0]
        value = value.strip()
        if value and not ENV_PLACEHOLDER.fullmatch(value):
            return True
    return False


def _dotted_name(node):
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
        return ".".join(reversed(parts))
    return None


def _call_mode_node(call, positional_index):
    for kw in call.keywords:
        if kw.arg == "mode":
            return kw.value
    if len(call.args) > positional_index:
        return call.args[positional_index]
    return None


def _mode_is_write(node):
    if node is None:
        return False
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return any(flag in node.value for flag in "wax+")
    return True


def _os_open_flags_is_write(node, resolve_dotted):
    if node is None:
        return False
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
        return _os_open_flags_is_write(node.left, resolve_dotted) or _os_open_flags_is_write(node.right, resolve_dotted)
    dotted = _dotted_name(node)
    if dotted:
        resolved = resolve_dotted(dotted)
        tail = resolved.rpartition(".")[2]
        return tail not in OS_READONLY_FLAGS
    return True


def _strip_non_py_comments(text, suffix):
    if suffix in JS_TS_SCRIPT_EXTENSIONS:
        pattern = re.compile(
            r"""("(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|`(?:\\.|[^`\\])*`)|/\*[\s\S]*?\*/|//[^\r\n]*"""
        )
        return pattern.sub(lambda m: m.group(1) if m.group(1) is not None else " ", text)
    if suffix in {".bat", ".cmd"}:
        return re.sub(r"(?im)^\s*(?:rem(?:\s|$)|::).*$", "", text)
    if suffix == ".ps1":
        block_pattern = re.compile(r"""("(?:`.|""|[^"])*"|'(?:''|[^'])*')|<#[\s\S]*?#>""")
        text = block_pattern.sub(lambda m: m.group(1) if m.group(1) is not None else " ", text)
    hash_pattern = re.compile(r"""("(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*')|(?:^|(?<=\s))#[^\r\n]*""", re.MULTILINE)
    return hash_pattern.sub(lambda m: m.group(1) if m.group(1) is not None else "", text)


def _analyze_python_script(text):
    try:
        tree = ast.parse(text)
    except SyntaxError as exc:
        return None, False, False, f"Python 语法错误 (line {exc.lineno}): {exc.msg}"

    caps = set()
    has_argparse = False
    is_internal_module = False
    module_aliases = {}
    symbol_imports = {}
    star_imports = set()
    var_aliases = {}
    path_vars = set()

    def check_module(mod_name):
        nonlocal has_argparse
        if not mod_name:
            return
        top = mod_name.split(".")[0]
        if mod_name in SUBPROCESS_MODULES or top in SUBPROCESS_MODULES:
            caps.add("subprocess")
        if mod_name in NETWORK_MODULES or top in NETWORK_MODULES:
            caps.add("network")
        if mod_name == "prompt_toolkit" or top == "prompt_toolkit":
            caps.add("interactive")
        if mod_name == "argparse" or top == "argparse":
            has_argparse = True

    def resolve_dotted(dotted):
        if not dotted:
            return ""
        parts = dotted.split(".")
        head = parts[0]
        rest = parts[1:]
        if head in var_aliases:
            base = var_aliases[head]
            return ".".join([base, *rest]) if rest else base
        if head in symbol_imports:
            mod, orig = symbol_imports[head]
            base = f"{mod}.{orig}" if mod else orig
            return ".".join([base, *rest]) if rest else base
        if head in module_aliases:
            base = module_aliases[head]
            return ".".join([base, *rest]) if rest else base
        return dotted

    def is_path_expr(expr):
        if isinstance(expr, ast.Name):
            return expr.id in path_vars
        if isinstance(expr, ast.Call):
            dotted = _dotted_name(expr.func)
            resolved = resolve_dotted(dotted) if dotted else ""
            if resolved in {"pathlib.Path", "pathlib.PosixPath", "pathlib.WindowsPath", "pathlib.PurePath"}:
                return True
            if isinstance(expr.func, ast.Attribute) and is_path_expr(expr.func.value):
                return expr.func.attr in {"resolve", "expanduser", "with_name", "with_suffix", "joinpath", "absolute"}
        if isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.Div):
            return is_path_expr(expr.left)
        if isinstance(expr, ast.Attribute) and expr.attr == "parent":
            return is_path_expr(expr.value)
        return False

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                check_module(alias.name)
                if alias.asname:
                    module_aliases[alias.asname] = alias.name
                else:
                    top = alias.name.split(".")[0]
                    module_aliases[top] = top
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            check_module(mod)
            for alias in node.names:
                if alias.name == "*":
                    if mod:
                        star_imports.add(mod)
                    continue
                full = f"{mod}.{alias.name}" if mod else alias.name
                check_module(full)
                local = alias.asname or alias.name
                symbol_imports[local] = (mod, alias.name)

    def _dynamic_import_arg(call_node):
        dotted = _dotted_name(call_node.func)
        resolved = resolve_dotted(dotted) if dotted else ""
        if resolved in {"__import__", "builtins.__import__", "importlib.import_module"} and call_node.args:
            first = call_node.args[0]
            if isinstance(first, ast.Constant) and isinstance(first.value, str):
                return first.value
        return None

    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            targets = [t for t in node.targets if isinstance(t, ast.Name)]
            value = node.value
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.value is not None:
            targets = [node.target]
            value = node.value
        else:
            continue
        for target in targets:
            if (
                target.id == "SCRIPT_INTERFACE"
                and isinstance(value, ast.Constant)
                and value.value == "internal-module"
            ):
                is_internal_module = True
            if isinstance(value, ast.Call):
                dyn_mod = _dynamic_import_arg(value)
                if dyn_mod:
                    check_module(dyn_mod)
                    module_aliases[target.id] = dyn_mod
                    continue
            if is_path_expr(value):
                path_vars.add(target.id)
                continue
            rhs_dotted = _dotted_name(value)
            if rhs_dotted:
                resolved_rhs = resolve_dotted(rhs_dotted)
                if resolved_rhs and resolved_rhs != target.id and "." in resolved_rhs:
                    var_aliases[target.id] = resolved_rhs

    def check_resolved_call(mod, attr, call_node):
        if mod == "os":
            if attr in {"system", "popen", "posix_spawn", "posix_spawnp"} or attr.startswith(("spawn", "exec", "fork")):
                caps.add("subprocess")
                return True
            if attr in OS_WRITE_FUNCS:
                caps.add("file_write")
                return True
            if attr == "open":
                flags_node = next((kw.value for kw in call_node.keywords if kw.arg == "flags"), None)
                if flags_node is None and len(call_node.args) > 1:
                    flags_node = call_node.args[1]
                if _os_open_flags_is_write(flags_node, resolve_dotted):
                    caps.add("file_write")
                return True
            if attr == "fdopen":
                if _mode_is_write(_call_mode_node(call_node, 1)):
                    caps.add("file_write")
                return True
            return False
        if mod == "shutil" and (attr in SHUTIL_WRITE_FUNCS or attr.startswith(SHUTIL_WRITE_PREFIXES)):
            caps.add("file_write")
            return True
        if mod in {"subprocess", "pty"}:
            caps.add("subprocess")
            return True
        if mod in NETWORK_MODULES or mod.startswith(("urllib.request", "http.client", "requests", "httpx", "aiohttp", "urllib3", "socket")):
            caps.add("network")
            return True
        if mod in OPEN_TWO_ARG_MODULES and attr == "open":
            if _mode_is_write(_call_mode_node(call_node, 1)):
                caps.add("file_write")
            return True
        if mod == "zipfile" and attr == "ZipFile":
            if _mode_is_write(_call_mode_node(call_node, 1)):
                caps.add("file_write")
            return True
        if mod == "getpass" and attr == "getpass":
            caps.add("interactive")
            return True
        if mod == "builtins" and attr == "input":
            caps.add("interactive")
            return True
        if mod == "asyncio" and attr in {"create_subprocess_exec", "create_subprocess_shell"}:
            caps.add("subprocess")
            return True
        if mod == "asyncio" and attr in {"open_connection", "start_server"}:
            caps.add("network")
            return True
        return False

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        dyn_mod = _dynamic_import_arg(node)
        if dyn_mod:
            check_module(dyn_mod)
            continue

        func = node.func
        # Handle getattr(mod, "func")(...) dynamic attribute dispatch
        if isinstance(func, ast.Call):
            inner_dotted = _dotted_name(func.func)
            inner_resolved = resolve_dotted(inner_dotted) if inner_dotted else ""
            if inner_resolved in {"getattr", "builtins.getattr"} and len(func.args) >= 2:
                base_dotted = _dotted_name(func.args[0])
                attr_arg = func.args[1]
                if base_dotted and isinstance(attr_arg, ast.Constant) and isinstance(attr_arg.value, str):
                    resolved_base = resolve_dotted(base_dotted)
                    check_resolved_call(resolved_base, attr_arg.value, node)
            continue

        dotted = _dotted_name(func)
        resolved = resolve_dotted(dotted) if dotted else ""

        if isinstance(func, ast.Name):
            if resolved != func.id and "." in resolved:
                mod, _, attr = resolved.rpartition(".")
                check_resolved_call(mod, attr, node)
            else:
                if func.id == "open":
                    if _mode_is_write(_call_mode_node(node, 1)):
                        caps.add("file_write")
                elif func.id == "input":
                    caps.add("interactive")
                else:
                    for mod in star_imports:
                        if check_resolved_call(mod, func.id, node):
                            break
        elif isinstance(func, ast.Attribute):
            attr = func.attr
            prefix = resolved.rpartition(".")[0] if resolved else ""
            if prefix and check_resolved_call(prefix, attr, node):
                continue
            if attr in PATH_WRITE_METHODS:
                caps.add("file_write")
            elif attr == "open":
                mode_kw = next((kw.value for kw in node.keywords if kw.arg == "mode"), None)
                if mode_kw is not None:
                    if _mode_is_write(mode_kw):
                        caps.add("file_write")
                elif is_path_expr(func.value):
                    if node.args and _mode_is_write(node.args[0]):
                        caps.add("file_write")
                elif node.args:
                    first = node.args[0]
                    first_is_mode = isinstance(first, ast.Constant) and isinstance(first.value, str) and bool(MODE_LITERAL_PATTERN.fullmatch(first.value))
                    if len(node.args) == 1:
                        if first_is_mode and _mode_is_write(first):
                            caps.add("file_write")
                    else:
                        second = node.args[1]
                        second_is_mode = isinstance(second, ast.Constant) and isinstance(second.value, str) and bool(MODE_LITERAL_PATTERN.fullmatch(second.value))
                        if second_is_mode:
                            if _mode_is_write(second):
                                caps.add("file_write")
                        elif first_is_mode:
                            if _mode_is_write(first):
                                caps.add("file_write")
                        elif not isinstance(second, ast.Constant):
                            caps.add("file_write")

    return sorted(caps), has_argparse, is_internal_module, None


def _validate_permission_policy(root, capabilities, findings, policy_root=None):
    policy_path = root / "security" / "permission_policy.json"
    policy_rel = "security/permission_policy.json"
    effective_root = root
    inherited = False
    if not policy_path.is_file() and policy_root is not None:
        effective_root = Path(policy_root).resolve()
        candidate = effective_root / "security" / "permission_policy.json"
        if candidate.is_file():
            policy_path = candidate
            inherited = True
    if not policy_path.is_file():
        if capabilities:
            findings.append({"severity": "warn", "code": "permission-policy", "path": policy_rel, "message": "脚本声明了高权限能力但缺少权限策略"})
        return False, inherited
    if policy_path.is_symlink() or not is_within(policy_path, effective_root):
        findings.append({"severity": "block", "code": "permission-policy-invalid", "path": policy_rel, "message": "permission_policy.json 不能通过链接超出包边界"})
        return False, inherited
    try:
        policy = json.loads(policy_path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        findings.append({"severity": "block", "code": "permission-policy-invalid", "path": policy_rel, "message": f"permission_policy.json 不是有效 JSON: {exc}"})
        return False, inherited
    if not isinstance(policy, dict):
        findings.append({"severity": "block", "code": "permission-policy-invalid", "path": policy_rel, "message": "permission_policy.json 必须是 JSON 对象"})
        return False, inherited
    policy_caps = policy.get("capabilities")
    if not isinstance(policy_caps, dict):
        findings.append({"severity": "warn", "code": "permission-policy-schema", "path": policy_rel, "message": "permission_policy.json 缺少 capabilities 映射对象"})
        return True, inherited
    default_decision = str(policy.get("default") or "").strip().lower()
    for cap in sorted(capabilities):
        entry = policy_caps.get(cap)
        if entry is None:
            if default_decision == "deny":
                findings.append({"severity": "block", "code": "denied-capability", "path": policy_rel, "message": f"脚本使用了未声明的 {cap} 能力，且 permission_policy.json 默认策略为 deny"})
            else:
                findings.append({"severity": "warn", "code": "undeclared-capability", "path": policy_rel, "message": f"脚本使用了 {cap} 能力，但 permission_policy.json 未声明该能力"})
            continue
        if not isinstance(entry, dict) or not isinstance(entry.get("decision"), str) or not entry["decision"].strip():
            findings.append({"severity": "warn", "code": "permission-policy-schema", "path": policy_rel, "message": f"permission_policy.json 中 {cap} 缺少有效 decision 字段"})
            continue
        decision = entry["decision"].strip().lower()
        if decision == "deny" or decision.startswith("deny-"):
            findings.append({"severity": "block", "code": "denied-capability", "path": policy_rel, "message": f"脚本使用了被 permission_policy.json 拒绝的能力: {cap}"})
    return True, inherited


def trust_audit(root, *, persist=True, policy_root=None):
    root = Path(root).resolve()
    findings = []
    capabilities = set()
    scripts = []
    for path, relative in iter_source_files(root):
        if "tests" in relative.parts:
            continue
        suffix = path.suffix.lower()
        rel = relative.as_posix()
        if suffix == ".py":
            text = path.read_text(encoding="utf-8-sig", errors="replace")
            file_caps, has_argparse, is_internal, syntax_error = _analyze_python_script(text)
            if syntax_error:
                findings.append({"severity": "warn", "code": "python-syntax", "path": rel, "message": syntax_error})
                file_caps = sorted(name for name, pattern in CAPABILITY_PATTERNS.items() if pattern.search(text))
                has_argparse = bool(ARGPARSE_PATTERN.search(text))
                is_internal = 'SCRIPT_INTERFACE = "internal-module"' in text
            capabilities.update(file_caps)
            scripts.append({"path": rel, "language": "python", "capabilities": file_caps, "argparse": has_argparse})
            for pattern in SECRET_PATTERNS:
                if pattern.search(text):
                    findings.append({"severity": "block", "code": "secret-pattern", "path": rel, "message": "发现疑似秘密或私钥模式"})
            if path.parent == root / "scripts" and not has_argparse and not is_internal:
                findings.append({"severity": "warn", "code": "help-surface", "path": rel, "message": "脚本未声明 argparse 或 internal-module 接口"})
        elif suffix in NON_PY_SCRIPT_EXTENSIONS:
            text = path.read_text(encoding="utf-8-sig", errors="replace")
            code_text = _strip_non_py_comments(text, suffix)
            file_caps_set = {name for name, pattern in NON_PY_CAPABILITY_PATTERNS.items() if pattern.search(code_text)}
            if suffix in SHELL_SCRIPT_EXTENSIONS and SHELL_REDIRECT_WRITE_PATTERN.search(code_text):
                file_caps_set.add("file_write")
            if suffix in JS_TS_SCRIPT_EXTENSIONS and JS_FS_IMPORT_PATTERN.search(code_text) and JS_FS_DIRECT_WRITE_PATTERN.search(code_text):
                file_caps_set.add("file_write")
            file_caps = sorted(file_caps_set)
            capabilities.update(file_caps)
            scripts.append({"path": rel, "language": suffix.lstrip("."), "capabilities": file_caps, "argparse": None})
            for pattern in SECRET_PATTERNS:
                if pattern.search(text):
                    findings.append({"severity": "block", "code": "secret-pattern", "path": rel, "message": "脚本中发现疑似秘密或私钥模式"})
        else:
            # 部署配置和引用中的秘密同样会进入分发面；tests 中的虚构凭据是审计回归素材。
            if suffix in {".md", ".json", ".yaml", ".yml", ".txt", ".toml", ".ini", ".cfg", ".pem", ".key"} or relative.name in ENV_TEMPLATES:
                text = path.read_text(encoding="utf-8-sig", errors="replace")
                has_secret = _env_template_has_secret(text) if relative.name in ENV_TEMPLATES else any(pattern.search(text) for pattern in SECRET_PATTERNS)
                if has_secret:
                    findings.append({"severity": "block", "code": "secret-pattern", "path": rel, "message": "配置或引用中发现疑似秘密或私钥模式"})
            if relative.name == "requirements.txt":
                for line in path.read_text(encoding="utf-8-sig", errors="replace").splitlines():
                    if line.strip() and not line.lstrip().startswith("#") and "==" not in line:
                        findings.append({"severity": "warn", "code": "unpinned-dependency", "path": rel, "message": line.strip()})
    policy_present, policy_inherited = _validate_permission_policy(root, capabilities, findings, policy_root=policy_root)
    return write_report(root, "security_trust", {
        "ok": not any(item["severity"] == "block" for item in findings),
        "generated_at": utc_now(),
        "capabilities": sorted(capabilities),
        "scripts": scripts,
        "permission_policy_present": policy_present,
        "permission_policy_inherited": policy_inherited,
        "findings": findings,
        "evidence_status": "static",
        "limitations": ["秘密扫描和 AST/模式分析基于静态源码，不能证明不存在动态敏感数据或反射调用", "未证明目标客户端的原生权限执行", "未证明外部网络服务或真实客户端行为"],
    }, "信任与权限审计", persist=persist)


def _case_documents(path):
    try:
        text = path.read_text(encoding="utf-8-sig")
        if path.suffix.lower() == ".jsonl":
            return [json.loads(line) for line in text.splitlines() if line.strip()], None
        return [json.loads(text)], None
    except (OSError, ValueError) as exc:
        return [], str(exc)


def _nonempty_case_value(value):
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, (dict, list)):
        return bool(value)
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def trigger_eval(root, *, persist=True):
    root = Path(root).resolve()
    files = []
    findings = []
    groups = (("positive", "should_trigger"), ("negative", "should_not_trigger"), ("near_neighbor", "near_neighbors"))
    counts = [0, 0, 0]
    for path in (root / "evals").rglob("*") if (root / "evals").is_dir() else []:
        if not path.is_file() or path.suffix.lower() not in {".json", ".jsonl"}:
            continue
        rel = path.relative_to(root).as_posix()
        values, error = _case_documents(path)
        dedicated = "trigger" in rel.lower()
        if error:
            if dedicated:
                files.append(rel)
                findings.append({"severity": "error", "code": "trigger-json", "path": rel, "message": error})
            continue
        relevant = dedicated or any(isinstance(value, dict) and any(key in value for group in groups for key in group) for value in values)
        if not relevant:
            continue
        files.append(rel)
        for value in values:
            if not isinstance(value, dict) or not any(key in value for group in groups for key in group):
                findings.append({"severity": "error", "code": "trigger-shape", "path": rel, "message": "触发案例需要 positive/negative/near_neighbor 分组对象"})
                continue
            for index, aliases in enumerate(groups):
                key = next((key for key in aliases if key in value), None)
                if key is None:
                    continue
                entries = value[key]
                if not isinstance(entries, list) or any(not (isinstance(entry, str) and entry.strip() or isinstance(entry, dict) and isinstance(entry.get("input"), str) and entry["input"].strip()) for entry in entries):
                    findings.append({"severity": "error", "code": "trigger-cases", "path": rel, "message": f"{key} 必须是非空请求字符串或含 input 的对象列表"})
                    continue
                counts[index] += len(entries)
    positives, negatives, near = counts
    status = "invalid" if findings else "pass" if positives and negatives else "missing"
    return write_report(root, "trigger_eval", {
        "ok": not findings and bool(positives and negatives),
        "status": status,
        "counts": {"positive": positives, "negative": negatives, "near_neighbor": near},
        "files": files,
        "findings": findings,
        "metrics": {
            "trigger_recall": None,
            "trigger_precision": None,
            "negative_rejection_rate": None,
            "near_neighbor_confusions": None,
            "reason": "只发现静态案例，尚未执行模型或客户端路由；不能计算准确率。",
        },
        "evidence_status": "static;未执行模型路由",
    }, "触发评测", persist=persist)


def output_eval(root, *, persist=True):
    root = Path(root).resolve()
    files = [p for p in (root / "evals").rglob("*") if p.is_file() and p.suffix.lower() in {".json", ".jsonl"} and "output" in p.relative_to(root).as_posix().lower()] if (root / "evals").is_dir() else []
    cases = 0
    findings = []
    for path in files:
        rel = path.relative_to(root).as_posix()
        values, error = _case_documents(path)
        if error:
            findings.append({"severity": "error", "code": "output-json", "path": rel, "message": error})
            continue
        if path.suffix.lower() == ".json":
            document = values[0]
            values = document if isinstance(document, list) else document.get("cases") if isinstance(document, dict) else None
        if not isinstance(values, list):
            findings.append({"severity": "error", "code": "output-shape", "path": rel, "message": "输出 JSON 需要案例列表或 cases 列表对象"})
            continue
        for case in values:
            if not isinstance(case, dict) or not _nonempty_case_value(case.get("input")) or not any(_nonempty_case_value(case.get(key)) for key in ("expected", "expected_output", "expected_behavior", "required_sections", "rubric", "success_signals")):
                findings.append({"severity": "error", "code": "output-case", "path": rel, "message": "输出案例需要具体 input 和 expected、rubric 或行为/结构检查标准"})
            else:
                cases += 1
    return write_report(root, "output_eval", {"ok": not findings and cases > 0, "status": "invalid" if findings else "present" if cases else "missing", "cases": cases, "files": [p.relative_to(root).as_posix() for p in files], "findings": findings, "evidence_status": "static;未运行模型或人工盲审", "limitations": ["不能证明 with-skill 相对 baseline 的实际质量提升"]}, "输出评测", persist=persist)


def validate_behavior_evidence(root, evidence):
    """Bind supplied observations to source without grading or executing them."""
    root = Path(root).resolve()
    result = summarize_evidence(evidence)
    if isinstance(evidence, dict) and evidence.get("source_sha256") != tree_sha256(root):
        result["findings"].append({"code": "stale-source", "message": "行为证据绑定的源摘要与当前 Skill 不一致"})
        result.update(ok=False, status="invalid", behavior_verified=False)
    return result


def record_behavior_evidence(root, evidence_file):
    """Record externally produced behavior evidence after binding it to source."""
    root = Path(root).resolve()
    evidence_path = Path(evidence_file).expanduser().resolve()
    if is_within(evidence_path, root) and root / "reports" not in evidence_path.parents:
        raise ValueError("行为证据输入应放在 Skill 目录外，或放在 reports/ 下；不要把私有证据打进源包")
    evidence = read_json(evidence_path, None)
    if not isinstance(evidence, dict):
        return write_report(root, "behavior_evidence", {"ok": False, "status": "invalid", "error": "证据文件必须是 JSON 对象", "evidence_status": "invalid-input"}, "行为证据")
    result = validate_behavior_evidence(root, evidence)
    if result["ok"]:
        stored = dict(evidence)
        stored.update({key: value for key, value in result.items() if key != "cases"})
        stored["recorded_at"] = utc_now()
        stored["evidence_status"] = "version-bound;语义判断由声明的评审方式负责"
        write_report(root, "behavior_evidence", stored, "行为证据")
        return {**result, "recorded_at": stored["recorded_at"], "evidence_status": stored["evidence_status"]}
    result["evidence_status"] = "invalid-input"
    return write_report(root, "behavior_evidence", result, "行为证据")


def behavior_evidence(root):
    """Read and validate the evidence currently recorded for this source tree."""
    root = Path(root).resolve()
    path = root / "reports" / "behavior_evidence.json"
    if not path.is_file():
        return {"ok": False, "status": "missing", "cases": 0, "findings": [], "evidence_status": "missing"}
    evidence = read_json(path, None)
    result = validate_behavior_evidence(root, evidence)
    result["path"] = str(path)
    result["evidence_status"] = "version-bound" if result["ok"] else "invalid-recorded-evidence"
    return result


def _safe_output_dir(root, output_dir):
    root = Path(root).resolve()
    output = Path(output_dir).expanduser()
    if not output.is_absolute():
        output = root / output
    output = output.resolve()
    if output == root:
        raise ValueError("输出目录不能等于 skill 源目录")
    if root in output.parents and output.relative_to(root).parts[0] != "dist":
        raise ValueError("源目录内的交付输出必须位于 dist/；也可以选用源目录外的新目录")
    return output


def compile_targets(root, output_dir=None, targets=None, *, include_tests=False):
    root = Path(root).resolve()
    output = _safe_output_dir(root, output_dir or root / "dist" / "targets")
    targets = targets or ["generic"]
    invalid = sorted(set(targets) - set(TARGETS))
    if invalid:
        raise ValueError(f"未知目标: {', '.join(invalid)}")
    manifest = package_manifest(root)
    if is_skill_package(root):
        from core.package import validate_package
        validation = validate_package(root)
        if not validation["ok"]:
            raise ValueError("SkillPackage 结构无效，先运行 package-validate")
    else:
        findings = validate_skill(root)
        if any(item["severity"] == "error" for item in findings):
            raise ValueError("Skill 结构无效，先运行 validate")
    trust = trust_audit(root, persist=False)
    if not trust["ok"]:
        codes = ", ".join(sorted({item["code"] for item in trust.get("findings", []) if item.get("severity") == "block"}))
        raise ValueError(f"信任扫描发现阻断项（{codes or 'trust-block'}）；拒绝编译进分发目标")
    # 在复制前固定源列表，避免自定义输出目录被递归编译进自身。
    sources = _distribution_files(root, include_tests=include_tests)
    if any(output == source.parent or output in source.parents for source, _rel in sources):
        raise ValueError("输出目录包含源文件；请选择空目录或 dist 下的新目录")
    output.mkdir(parents=True, exist_ok=True)
    results = []
    for target in targets:
        target_dir = output / target
        target_dir.mkdir(parents=True, exist_ok=True)
        if target_dir.exists() and any(target_dir.iterdir()):
            raise FileExistsError(f"目标目录非空，避免残留旧资源: {target_dir}")
        # 单 Skill 的脚本、引用和资产同样是运行所需源文件。
        for source, rel in sources:
            destination = target_dir / rel
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, destination)
        adapter = {
            "target": target,
            "source_sha256": tree_sha256(root),
            **adapt_target(target_dir, target),
        }
        write_json(target_dir / "adapter.json", adapter)
        results.append(adapter)
    report = {"ok": True, "output_dir": str(output), "targets": results, "manifest_name": manifest.get("name"), "evidence_status": "executed-structure"}
    return write_report(root, "compiled_targets", report, "目标编译")


def package_skill(root, output_dir=None, make_zip=True, *, validate_structure=False, include_tests=False):
    root = Path(root).resolve()
    output = _safe_output_dir(root, output_dir or root / "dist")
    trust = trust_audit(root, persist=False)
    if not trust["ok"]:
        codes = ", ".join(sorted({item["code"] for item in trust.get("findings", []) if item.get("severity") == "block"}))
        raise ValueError(f"信任扫描发现阻断项（{codes or 'trust-block'}）；拒绝打包")
    sources = _distribution_files(root, include_tests=include_tests)
    if is_skill_package(root):
        from core.package import validate_package
        pkg_validation = validate_package(root)
        structure_ok = bool(pkg_validation["ok"])
        structure_findings = pkg_validation.get("findings", [])
    else:
        structure_findings = list(validate_skill(root))
        nested_entries = [rel.as_posix() for _path, rel in sources if rel.name == "SKILL.md" and rel != Path("SKILL.md")]
        for entry in nested_entries:
            structure_findings.append({"severity": "error", "code": "undeclared-entry", "path": entry, "message": f"单 Skill 包含未声明的嵌套 SKILL.md: {entry}"})
        structure_ok = not any(item["severity"] == "error" for item in structure_findings)
    if validate_structure and not structure_ok:
        detail = "; ".join(item.get("message", item.get("code", "invalid")) for item in structure_findings if item.get("severity") == "error")
        raise ValueError(f"Skill 结构无效，拒绝打包: {detail}")
    if any(output == source.parent or output in source.parents for source, _rel in sources):
        raise ValueError("输出目录包含源文件；请选择空目录或 dist 下的新目录")
    name = package_manifest(root).get('name', root.name)
    if not isinstance(name, str) or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", name):
        raise ValueError("归档名称必须是合法 Skill 名称")
    archive = output / f"{name}.zip"
    if make_zip:
        output.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as handle:
            for path, rel in sources:
                if rel.as_posix().startswith("dist/"):
                    continue
                handle.write(path, rel.as_posix())
        with zipfile.ZipFile(archive) as check:
            for info in check.infolist():
                if info.filename.startswith("/") or ".." in Path(info.filename).parts:
                    raise ValueError(f"归档包含不安全路径: {info.filename}")
            entry_count = len(check.infolist())
    else:
        entry_count = 0
    excluded = sorted(GENERATED_DIRS | LOCAL_FILES | (set() if include_tests else {"tests"})) + [".env", ".env.* (except example/sample/template)"]
    result = {
        "ok": structure_ok and (archive.is_file() if make_zip else True),
        "structure_ok": structure_ok,
        "structure_findings": [item for item in structure_findings if item.get("severity") == "error"],
        "archive": str(archive) if make_zip else None,
        "source_sha256": tree_sha256(root),
        "entries": entry_count,
        "excluded": excluded,
        "evidence_status": "executed-structure",
    }
    return write_report(root, "package_verification", result, "包校验")


def install_simulate(root, package_dir):
    root = Path(root).resolve()
    package_dir = Path(package_dir).expanduser().resolve()
    archives = sorted(package_dir.glob("*.zip")) if package_dir.is_dir() else [package_dir]
    if not archives:
        return write_report(root, "install_simulation", {"ok": False, "error": "未找到 zip 归档", "evidence_status": "missing"}, "安装模拟")
    expected = package_dir / f"{package_manifest(root).get('name', root.name)}.zip"
    if expected in archives:
        archive = expected
    elif len(archives) == 1:
        archive = archives[0]
    else:
        raise ValueError("目录含多个归档且没有匹配名称；请指定准确 zip 文件")
    with tempfile.TemporaryDirectory(prefix="ye-install-") as temp:
        temp_root = Path(temp).resolve()
        with zipfile.ZipFile(archive) as handle:
            for info in handle.infolist():
                target = (temp_root / info.filename).resolve()
                if target != temp_root and temp_root not in target.parents:
                    return write_report(root, "install_simulation", {"ok": False, "error": f"路径穿越: {info.filename}", "evidence_status": "executed"}, "安装模拟")
            handle.extractall(temp_root)
        if is_skill_package(temp_root):
            from core.package import validate_package, route_eval, handoff_check
            validation = validate_package(temp_root)
            routes = route_eval(temp_root)
            handoff = handoff_check(temp_root)
            return write_report(root, "install_simulation", {"ok": validation["ok"] and routes["ok"] and handoff["ok"], "archive": str(archive), "package": validation, "routing": routes, "handoff": handoff, "evidence_status": "executed-temporary-install"}, "安装模拟")
        candidates = [p.parent for p in temp_root.rglob("SKILL.md")]
        if not candidates:
            return write_report(root, "install_simulation", {"ok": False, "error": "归档缺少 SKILL.md", "evidence_status": "executed"}, "安装模拟")
        if len(candidates) != 1:
            return write_report(root, "install_simulation", {"ok": False, "error": "归档有多个入口但未声明 SkillPackage，无法推断安装目标", "evidence_status": "executed"}, "安装模拟")
        findings = validate_skill(candidates[0])
        result = {"ok": not any(item["severity"] == "error" for item in findings), "archive": str(archive), "extracted_skill": str(candidates[0]), "validation": findings, "evidence_status": "executed-temporary-install"}
    return write_report(root, "install_simulation", result, "安装模拟")


SEMVER_PATTERN = re.compile(
    r"v?(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)"
    r"(?:-([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?"
    r"(?:\+([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?"
)


def _version(value):
    match = SEMVER_PATTERN.fullmatch(str(value or "").strip())
    if not match:
        return None
    core = tuple(int(item) for item in match.groups()[:3])
    pre_raw = match.group(4)
    if pre_raw is None:
        return (*core, None)
    pre_parts = []
    for part in pre_raw.split("."):
        if part.isdigit():
            if len(part) > 1 and part.startswith("0"):
                return None
            pre_parts.append((0, int(part)))
        else:
            pre_parts.append((1, part))
    return (*core, tuple(pre_parts))


def _compare_versions(left, right):
    if left[:3] != right[:3]:
        return -1 if left[:3] < right[:3] else 1
    lpre, rpre = left[3], right[3]
    if lpre == rpre:
        return 0
    if lpre is None:
        return 1
    if rpre is None:
        return -1
    for litem, ritem in zip(lpre, rpre):
        if litem != ritem:
            return -1 if litem < ritem else 1
    return -1 if len(lpre) < len(rpre) else 1


def upgrade_check(root, previous):
    root = Path(root).resolve()
    current = package_manifest(root)
    previous_data = read_json(previous, {}) if Path(previous).is_file() else package_manifest(previous)
    old = _version(previous_data.get("version"))
    new = _version(current.get("version"))
    issues = []
    if not old or not new:
        issues.append("当前或上一版本不是有效 semver")
    elif _compare_versions(new, old) <= 0:
        issues.append("当前版本没有高于上一版本")
    raw_old_targets = previous_data.get("target_platforms", [])
    raw_new_targets = current.get("target_platforms", [])
    if not isinstance(raw_old_targets, list) or not isinstance(raw_new_targets, list):
        issues.append("target_platforms 必须是平台名称列表")
        old_targets = {str(t) for t in raw_old_targets} if isinstance(raw_old_targets, list) else set()
        new_targets = {str(t) for t in raw_new_targets} if isinstance(raw_new_targets, list) else set()
    else:
        old_targets = {str(t) for t in raw_old_targets}
        new_targets = {str(t) for t in raw_new_targets}
    old_capabilities = {TARGET_ALIASES.get(target, target) for target in old_targets}
    new_capabilities = {TARGET_ALIASES.get(target, target) for target in new_targets}
    if old_capabilities - new_capabilities and new and old and new[0] == old[0]:
        issues.append("删除目标平台应至少提升 major 版本")
    result = {"ok": not issues, "current": current.get("version"), "previous": previous_data.get("version"), "recommended": "major" if old and new and (old_capabilities - new_capabilities) else "patch-or-minor", "issues": issues, "migration_required": bool(issues or old_targets != new_targets), "evidence_status": "static-metadata"}
    return write_report(root, "upgrade_check", result, "升级检查")


def registry_audit(root, *, persist=True):
    root = Path(root).resolve()
    manifest = package_manifest(root)
    required = ("name", "version", "owner", "license", "review_cadence")
    missing = [field for field in required if not manifest.get(field)]
    result = {"ok": not missing, "missing": missing, "name": manifest.get("name"), "version": manifest.get("version"), "owner": manifest.get("owner"), "license": manifest.get("license"), "review_cadence": manifest.get("review_cadence"), "source_sha256": tree_sha256(root), "evidence_status": "executed-source-audit"}
    return write_report(root, "registry_audit", result, "注册审计", persist=persist)


DEFAULT_MAX_TELEMETRY_EVENTS = 500
TELEMETRY_ALLOWED_EVENTS = {"skill_activation", "skill_output", "script_run", "review_event"}
TELEMETRY_ALLOWED_OUTCOMES = {"accepted", "edited", "rejected", "missed", "failed", "reviewed", "unknown"}
TELEMETRY_ALLOWED_FAILURES = {"wrong_trigger", "under_trigger", "bad_output", "missing_resource", "script_error", "review_overdue", "none"}
_TELEMETRY_LOCKS_GUARD = threading.Lock()
_TELEMETRY_THREAD_LOCKS = {}


def _validate_max_events(max_events):
    if isinstance(max_events, bool) or not isinstance(max_events, int) or max_events < 1:
        raise ValueError("max_events 必须是大于等于 1 的整数")
    return max_events


def _atomic_write_text(path, content, *, replace_attempts=12):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    tmp_path = Path(tmp_name)
    try:
        with open(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(content)
        for attempt in range(replace_attempts):
            try:
                tmp_path.replace(path)
                break
            except PermissionError:
                if attempt + 1 >= replace_attempts:
                    raise
                time.sleep(0.005 * (attempt + 1))
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def _read_text_with_retry(path, *, encoding="utf-8-sig", errors="strict", attempts=8):
    path = Path(path)
    for attempt in range(attempts):
        try:
            return path.read_text(encoding=encoding, errors=errors)
        except FileNotFoundError:
            return None
        except PermissionError:
            if attempt + 1 >= attempts:
                raise
            time.sleep(0.005 * (attempt + 1))
    return None


@contextlib.contextmanager
def _telemetry_lock(lock_path, timeout=5.0, stale_seconds=30.0):
    lock_path = Path(lock_path)
    key = str(lock_path.resolve())
    with _TELEMETRY_LOCKS_GUARD:
        entry = _TELEMETRY_THREAD_LOCKS.get(key)
        if entry is None:
            entry = [threading.Lock(), 0]
            _TELEMETRY_THREAD_LOCKS[key] = entry
        entry[1] += 1
        thread_lock = entry[0]
    try:
        with thread_lock:
            lock_path.parent.mkdir(parents=True, exist_ok=True)
            deadline = time.monotonic() + timeout
            acquired = False
            while True:
                try:
                    fd = os.open(str(lock_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                    try:
                        os.write(fd, f"{os.getpid()}\n".encode("ascii"))
                    finally:
                        os.close(fd)
                    acquired = True
                    break
                except FileExistsError:
                    try:
                        stat = lock_path.stat()
                        if time.time() - stat.st_mtime > stale_seconds:
                            lock_path.unlink(missing_ok=True)
                            continue
                    except FileNotFoundError:
                        continue
                    except OSError:
                        pass
                    if time.monotonic() >= deadline:
                        raise TimeoutError(f"获取遥测锁超时: {lock_path}")
                    time.sleep(0.01)
                except PermissionError:
                    if time.monotonic() >= deadline:
                        raise
                    time.sleep(0.01)
            try:
                yield
            finally:
                if acquired:
                    lock_path.unlink(missing_ok=True)
    finally:
        with _TELEMETRY_LOCKS_GUARD:
            entry[1] -= 1
            if entry[1] == 0 and _TELEMETRY_THREAD_LOCKS.get(key) is entry:
                _TELEMETRY_THREAD_LOCKS.pop(key, None)


def _telemetry_paths(root):
    root = Path(root).resolve()
    ye_dir = root / ".ye"
    if ye_dir.is_symlink() or not is_within(ye_dir.resolve(), root):
        raise ValueError(".ye 目录不能通过链接超出目标边界")
    if ye_dir.exists() and not ye_dir.is_dir():
        raise ValueError(".ye 必须是目录")
    event_path = ye_dir / "telemetry_events.jsonl"
    meta_path = ye_dir / "telemetry_meta.json"
    lock_path = ye_dir / ".telemetry.lock"
    for candidate in (event_path, meta_path, lock_path):
        if candidate.is_symlink() or not is_within(candidate.resolve(), root):
            raise ValueError("遥测文件不能通过链接超出目标边界")
        if candidate.exists() and not candidate.is_file():
            raise ValueError(f"遥测路径必须是普通文件: {candidate.name}")
    return root, event_path, meta_path, lock_path


def _needs_newline_prefix(event_path):
    if not event_path.is_file():
        return False
    size = event_path.stat().st_size
    if size == 0:
        return False
    with event_path.open("rb") as handle:
        handle.seek(-1, os.SEEK_END)
        return handle.read(1) != b"\n"


def _read_telemetry_events(event_path):
    if not event_path.is_file():
        return [], 0
    text = _read_text_with_retry(event_path, encoding="utf-8-sig", errors="replace")
    if text is None:
        return [], 0
    lines = text.splitlines()
    events = []
    for line in lines:
        if not line.strip():
            continue
        try:
            parsed = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, dict):
            events.append(parsed)
    return events, len(lines)


def _read_telemetry_meta(meta_path):
    if not meta_path.is_file():
        return 0, {}, None
    try:
        text = _read_text_with_retry(meta_path, encoding="utf-8-sig", errors="replace")
        raw = json.loads(text) if text is not None else {}
    except (OSError, json.JSONDecodeError):
        return 0, {}, None
    if not isinstance(raw, dict):
        return 0, {}, None
    truncated = raw.get("truncated_events", 0)
    if isinstance(truncated, bool) or not isinstance(truncated, int) or truncated < 0:
        truncated = 0
    raw_failures = raw.get("archived_failures", {})
    archived_failures = {}
    if isinstance(raw_failures, dict):
        for key, value in raw_failures.items():
            if isinstance(key, str) and key != "none" and not isinstance(value, bool) and isinstance(value, int) and value > 0:
                archived_failures[key] = value
    last_compacted_at = raw.get("last_compacted_at") if isinstance(raw.get("last_compacted_at"), str) else None
    return truncated, archived_failures, last_compacted_at


def telemetry_event(root, event, outcome="unknown", failure_type="none", command="manual", max_events=DEFAULT_MAX_TELEMETRY_EVENTS):
    max_events = _validate_max_events(max_events)
    if event not in TELEMETRY_ALLOWED_EVENTS or outcome not in TELEMETRY_ALLOWED_OUTCOMES or failure_type not in TELEMETRY_ALLOWED_FAILURES:
        raise ValueError("遥测事件、结果或失败类型不在允许集合中")
    root, event_path, meta_path, lock_path = _telemetry_paths(root)
    with _telemetry_lock(lock_path):
        root, event_path, meta_path, _lock_path = _telemetry_paths(root)
        events, raw_lines = _read_telemetry_events(event_path)
        if not events:
            if meta_path.is_file():
                meta_path.unlink(missing_ok=True)
            prev_truncated, archived_failures, last_compacted_at = 0, {}, None
        else:
            prev_truncated, archived_failures, last_compacted_at = _read_telemetry_meta(meta_path)
        manifest = package_manifest(root)
        item = {
            "event": event,
            "skill": manifest.get("name", root.name),
            "version": manifest.get("version", ""),
            "source": "manual",
            "command": command,
            "outcome": outcome,
            "failure_type": failure_type,
            "timestamp": utc_now(),
        }
        events.append(item)
        overflow = max(0, len(events) - max_events)
        compacted = overflow > 0 or (raw_lines + 1 > max_events)
        if compacted:
            dropped = events[:overflow]
            retained = events[-max_events:]
            for dropped_item in dropped:
                failure = dropped_item.get("failure_type", "none")
                if isinstance(failure, str) and failure and failure != "none":
                    archived_failures[failure] = archived_failures.get(failure, 0) + 1
            truncated_total = prev_truncated + overflow
            payload = "".join(json.dumps(entry, ensure_ascii=False) + "\n" for entry in retained)
            _atomic_write_text(event_path, payload)
            if truncated_total > 0 or meta_path.is_file():
                meta = {
                    "schema_version": "1.0",
                    "max_events": max_events,
                    "retained_events": len(retained),
                    "truncated_events": truncated_total,
                    "archived_failures": archived_failures,
                    "last_compacted_at": utc_now(),
                }
                _atomic_write_text(meta_path, json.dumps(meta, ensure_ascii=False, indent=2) + "\n")
        else:
            retained = events
            truncated_total = prev_truncated
            if _needs_newline_prefix(event_path):
                payload = "".join(json.dumps(entry, ensure_ascii=False) + "\n" for entry in retained)
                _atomic_write_text(event_path, payload)
            else:
                with event_path.open("a", encoding="utf-8", newline="\n") as handle:
                    handle.write(json.dumps(item, ensure_ascii=False) + "\n")
            if meta_path.is_file():
                meta = {
                    "schema_version": "1.0",
                    "max_events": max_events,
                    "retained_events": len(retained),
                    "truncated_events": truncated_total,
                    "archived_failures": archived_failures,
                    "last_compacted_at": last_compacted_at,
                }
                _atomic_write_text(meta_path, json.dumps(meta, ensure_ascii=False, indent=2) + "\n")
    return {
        "ok": True,
        "event_path": str(event_path),
        "recorded_fields": sorted(item),
        "retained_events": len(retained),
        "max_events": max_events,
        "truncated_events": truncated_total,
        "compacted": compacted,
        "privacy": "metadata-only",
    }


def drift_report(root, max_events=DEFAULT_MAX_TELEMETRY_EVENTS):
    max_events = _validate_max_events(max_events)
    root, event_path, meta_path, _lock_path = _telemetry_paths(root)
    events, _raw_lines = _read_telemetry_events(event_path)
    prev_truncated, archived_failures, _last = _read_telemetry_meta(meta_path) if events else (0, {}, None)
    overflow = max(0, len(events) - max_events)
    if overflow > 0:
        for dropped_item in events[:overflow]:
            failure = dropped_item.get("failure_type", "none")
            if isinstance(failure, str) and failure and failure != "none":
                archived_failures[failure] = archived_failures.get(failure, 0) + 1
    window = events[-max_events:]
    failures = {}
    for item in window:
        failure = item.get("failure_type", "none")
        if isinstance(failure, str) and failure and failure != "none":
            failures[failure] = failures.get(failure, 0) + 1
    truncated_total = prev_truncated + overflow
    result = {
        "ok": True,
        "status": "no-data" if not window else "drift" if failures else "healthy",
        "events": len(window),
        "retained_events": len(window),
        "window_limit": max_events,
        "truncated_events": truncated_total,
        "total_recorded_events": len(window) + truncated_total,
        "failures": failures,
        "archived_failures": archived_failures,
        "privacy": "metadata-only;原始事件不进入分发包",
        "evidence_status": "local-aggregate",
    }
    return write_report(root, "adoption_drift", result, "采用与漂移报告")


def _atlas_terms(description):
    text = str(description or "").lower()
    terms = set(re.findall(r"[a-z0-9]{2,}", text))
    for chunk in re.findall(r"[\u4e00-\u9fff]{2,}", text):
        parts = [p for p in re.split(r"(?:不要|不能|用于|使用|处理|进行|通过|可以|需要|或者|以及|并且|当用户|如果|什么|这些|那个|[的了和与或及在中对将把为并时不])+", chunk) if len(p) >= 2]
        for part in parts or [chunk]:
            if 2 <= len(part) <= 6:
                terms.add(part)
            for idx in range(len(part) - 1):
                bigram = part[idx:idx + 2]
                if bigram not in {"技能", "任务", "请求", "用户", "结果", "文件", "内容"}:
                    terms.add(bigram)
    return sorted(terms)


def atlas(workspace, *, persist=True):
    workspace = Path(workspace).expanduser().resolve()
    if not workspace.is_dir():
        raise FileNotFoundError(f"工作区目录不存在: {workspace}")
    engine_root = Path(__file__).resolve().parents[1]
    skills = []
    for skill_file in workspace.rglob("SKILL.md"):
        try:
            rel_parts = skill_file.relative_to(workspace).parts
        except ValueError:
            rel_parts = skill_file.parts
        if skill_file.parent.resolve() == engine_root or "ye-skill-forge" in rel_parts[:-1]:
            continue
        if any(part in GENERATED_DIRS or part == "examples" for part in rel_parts[:-1]):
            continue
        try:
            _root, _file, metadata, _front, _body = load_skill(skill_file.parent)
        except Exception:
            continue
        terms = _atlas_terms(metadata.get("description", ""))
        skills.append({"path": str(skill_file.parent), "name": metadata.get("name"), "description": metadata.get("description", ""), "terms": terms})
    collisions = []
    for index, left in enumerate(skills):
        for right in skills[index + 1:]:
            overlap = sorted(set(left["terms"]) & set(right["terms"]))
            if len(overlap) >= 3:
                collisions.append({"left": left["name"], "right": right["name"], "overlap": overlap})
    result = {"ok": True, "skills": skills, "collisions": collisions, "status": "portfolio-signal-only", "evidence_status": "static-metadata"}
    if persist:
        report_dir = workspace / "reports"
        write_json(report_dir / "skill_atlas.json", result)
    return result
