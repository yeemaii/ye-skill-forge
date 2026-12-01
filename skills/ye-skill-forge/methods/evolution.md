# 受控账本进化与回滚

> 加载条件：高风险改动、跨案例自进化（修改 Ye 自身），或需要版本化提案、源摘要绑定回放与可验证回滚账本时读取。常规局部精修直接按 [refinement-and-maintenance.md](refinement-and-maintenance.md) 执行。

## 1. 进化对象与提案边界

- **两种目标**：修复某个业务 Skill 只改该目标；只有跨案例暴露通用机制缺口且获用户明确授权时，才修改 Ye 源仓库自身（不自动同步安装副本或历史产物）。
- **状态分离**：`proposal`（提案）、`provisional`（局部待验证已应用）、`accepted`（具备与风险匹配行为证据）、`quarantined`（已隔离/回滚）和 `rejected` 严格区分。`improve` 与 `evolve record` 只生成提案，不改源文件；用户明确要求修复时须完成授权落盘与回归，不能停在建议报告。
- **结构化反馈**：记录实际请求与上下文、实际输出与期望、应保留的有效行为、问题类型（路由/工作流/输出契约/边界/上下文/运行时）及证据限制。关键词解析只做初筛，不能替代阅读目标 Skill 与失败案例。

## 2. 受控进化闭环

1. **记录提案（`evolve record`）**：生成绑定 `source_sha256` 的 `proposal` packet，包含 `observations`、`preserved_behaviors`、`nearest_assets`（仅文件名初筛，需人工核查语义）与资产动作（`create / merge / discard`）。
2. **第一性原理定位根因**：按 [refinement-and-maintenance.md](refinement-and-maintenance.md) 锁定最小变更面；已有同职责规则优先原位合并或删除冗余文件，不为单次报错叠加警告补丁。
3. **预览显式变更集（`evolve apply`）**：在临时目录校验候选结构、路由契约、Python 语法、身份不变性及静态信任门禁，返回 `candidate_sha256`。
4. **版本绑定回放并应用（`--evidence-file ... --apply`）**：在相同源与候选上完成回放后写入；写入前保存旧内容快照，中途失败自动恢复。
5. **按需回滚（`evolve rollback`）**：校验文件当前摘要确认无后续手工改动，精确恢复应用前内容（包括恢复被删除的文件）。

## 3. 显式变更集与回放格式

`changes.json` 仅允许目标包内的源文本文件（`.md .json .jsonl .yaml .yml .txt .py .sh .ps1 .toml .cfg .ini` 及 `VERSION`），支持写入与删除（`action: "delete"`），禁止编辑运行状态、更改 Skill `name` 或执行补丁代码：

```json
{
  "source_sha256": "记录提案时的源树摘要",
  "changes": [
    {"path": "SKILL.md", "content": "完整的新文件文本"},
    {"path": "references/obsolete.md", "action": "delete"}
  ]
}
```

`replay.json` 须绑定 `source_sha256`、`candidate_sha256` 与合法 `judge_mode`（`human-review / model-replay / same-context-agent / client-smoke`），并覆盖 `observed-failure`、`near-neighbor`（有 `preserved_behaviors` 时另须 `preserved-success`）；每个案例须全部通过且无 `status`/`passed` 矛盾：

```json
{
  "source_sha256": "预览返回的源摘要",
  "candidate_sha256": "预览返回的候选摘要",
  "judge_mode": "human-review",
  "cases": [
    {"kind": "observed-failure", "input": "真实失败请求", "expected": "预期行为", "observed": "候选实际输出", "status": "passed"},
    {"kind": "near-neighbor", "input": "近邻负例", "expected": "正确退出或路由", "observed": "实际输出", "status": "passed"}
  ]
}
```

### CLI 命令

```text
python <ENGINE_ROOT>/scripts/ye.py evolve <target> record --feedback "问题：... 好的：..."
python <ENGINE_ROOT>/scripts/ye.py evolve <target> apply --packet reports/evolution/<proposal>.json --change-file changes.json
python <ENGINE_ROOT>/scripts/ye.py evolve <target> apply --packet reports/evolution/<proposal>.json --change-file changes.json --evidence-file replay.json --apply
python <ENGINE_ROOT>/scripts/ye.py evolve <target> rollback --packet reports/evolution/<application>.json
```

`apply` 的 `--packet` 必须是 `record_type == "proposal"` 记录；修改 Ye 自身另须 `--allow-self-edit` 且此前已获用户授权。变更集与回放文件放在 `reports/` 或包外，避免改动源摘要。进化账本保存在 `reports/evolution/`，不进入分发包。
