# 选择一个示例

先读与手头问题相关的设计说明，需要时再打开入口或完整演示。示例中的预期结果用于教学，实际验证需要另行运行。

| 想了解的问题 | 从哪里开始 |
| --- | --- |
| 怎样区分已确认的决定、建议和更正？ | [会议纪要](note-cleanup/design.md) |
| 一个入口如何处理复杂的依赖、授权与恢复检查？ | [故障诊断](incident-diagnosis/design.md) |
| 多个独立职责之间如何交接证据？ | [研究工作流](research-package/design.md) |
| 怎样检查一次修复是否误伤相似任务？ | [会议纪要改进对照](note-cleanup-improvement/design.md) |

## 在副本中试用

示例入口叫 `SKILL.example.md`，防止安装 Ye 时被当作独立 Skill 加载。在 Ye 目录下执行以下命令，指定一个位于 Skill 搜索范围外的新目录。复制工具会把副本入口改为 `SKILL.md`，保留原示例。

```text
python scripts/materialize_example.py note-cleanup --output-dir <new-directory>
python scripts/ye.py review <new-directory> --no-report
```

研究包可用同一方式复制，再运行 `package-validate`、`route-eval` 或 `handoff-check`。改进对照目录用于比较旧版与候选版，不能整体安装。试用候选版时复制 `note-cleanup`。

[审查与验证](../methods/review-and-verification.md)解释怎样记录实际表现。[跨任务评测计划](../evals/generation-suite.json)用来比较不同版本的 Ye。
