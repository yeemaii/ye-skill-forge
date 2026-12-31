# Ye Skill Forge 使用手册

## 1. 先确定要处理的目录

[入口文件](../SKILL.md) 与 `methods/`、`scripts/` 和 `core/` 同级。安装时保留整套文件。只想使用 Ye，可以直接解压分发包。需要保留 Git 历史时，把仓库克隆到宿主的 Skill 目录即可。

日常使用时，提供真实输入、期望结果或一次失败输出。已有 Skill 时，指明它的目录。只问建议时 Ye 保留原文件，明确要求修改时会处理授权范围内的文件。

## 2. 让 Ye 创建或改进 Skill

**创建。** 可以从一份材料开始。比如“把这份会议流程做成 Skill。每项决定要能追溯到原话，提议和已确认的决定要分开。”如果需要研究同类做法，说明想比较的问题或给出参考链接。详见[需求与参考](../methods/intake-and-guidance.md)。

**精修。** 可以提供失败案例，也可以直接提出优化目标。例如“周报一直没出错，但手机简报每次都要读完整的归档规范。请减少读取量，保留两种输出各自的引用要求。”Ye 会检查哪些步骤确实需要这些材料，再用原来能完成的任务核对收益和退化。详见[反馈与精修](../methods/refinement-and-maintenance.md)。

**润色。** 说明要改的是指令、示例还是最终产物。要求精简创作 Skill 的说明时，小说正文仍可保留舒缓、细腻的节奏。创建、精修和审查都遵循同一份[写作规范](../methods/domain-design.md#3-写作规范)。

**修改 Ye。** 发现多个新 Skill 有相同缺陷，可以让 Ye 追查生成环节。确认问题来自共用方法、模板或脚本，并且已授权修改 Ye 时，直接改指定目录。普通文件夹也能维护。放在其他项目里时，先确认 Git 管理的范围，保留该项目已有的改动。

## 3. 在业务项目里使用命令行

以下 PowerShell 示例假设 Ye 位于项目的 `.agents/skills/ye-skill-forge/`。按实际位置设置 `$ye`。只用对话时无需手动执行命令。

```powershell
$ye = ".agents/skills/ye-skill-forge/scripts/ye.py"
python $ye intent --idea "把会议记录整理成决定和待办"
python $ye create "会议纪要" --slug meeting-notes --job "从会议记录中提取决定和待办"
python $ye review .ye/skills/meeting-notes --no-report
```

`create` 生成骨架。交付前还要补齐领域方法和实际输出案例。已有 [JSON 简报](../methods/intake-and-guidance.md) 时可用 `--brief-file brief.json --require-ready` 代替 `--job`，在关键信息不足时停止创建。

`create` 和 `package-init` 默认写到当前业务项目的 `.ye/skills/<name>/`。在 Ye 自身目录内运行时，用 `--output-dir` 指定外部目标。独立脚本 `scripts/create.py` 对应的参数是 `--output`。这些命令保留已有目录，不覆盖同名 Skill。

| 需要做什么 | 命令或方法 |
| --- | --- |
| 查看命令和参数 | `python $ye --help` 或 `python $ye create --help` |
| 检查入口和引用文件 | `validate` 自动识别单个 Skill 和多 Skill 包 |
| 检查触发案例、输出案例 | `trigger-eval`、`output-eval` |
| 创建和检查多 Skill 包 | `package-init`、`package-validate`、`route-eval`、`handoff-check`，见[流程与状态](../methods/composition-and-state.md) |
| 记录实测结果、比较两个版本的表现和用量 | `behavior-evidence`、`behavior-compare`，见[审查与验证](../methods/review-and-verification.md) |
| 检查权限、适配、归档和升级 | `trust`、`compile`、`package`、`install-simulate`、`upgrade-check`，见[交付与治理](../methods/delivery-and-governance.md) |

`review` 通常把报告写到目标的 `reports/`。只读检查加 `--no-report`。即使审查通过，仍需按改动范围试用，确认原问题得到修复、换材料后仍然有效、关键条件变化时能选对分支、过去的成功例没有退化。打包、安装模拟和升级检查需单独运行。

## 4. 维护和分发 Ye

在 Ye 根目录运行下列命令。单元测试需要含 `tests/` 的源码目录。

```powershell
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
python scripts/validate.py . --strict
python scripts/evaluate.py . --strict
python scripts/ye.py review . --no-report
python scripts/ye.py package . --output-dir dist
python scripts/ye.py install-simulate . --package-dir dist
```

分发包为 `dist/ye-skill-forge.zip`，默认不含测试。需要连同测试交付时给 `package` 加 `--include-tests`。Ye 用 [manifest.json](../manifest.json) 的 `source_entries` 列出要分发的顶层文件和目录，新增资源时一并核对。没有声明该字段的 Skill 沿用默认收集方式。

## 5. 从旧版迁移到 2.8

- 从 2.8.1 起，`install-simulate --package-dir dist` 与 `package --output-dir dist` 都使用目标 Skill 下的 `dist/`。旧脚本若依赖执行命令时所在的目录，改用绝对路径。模拟安装会核对归档与当前源文件是否一致，改动后请重新打包。

- 原来的 `skills/ye-skill-forge/` 已移到仓库根目录。更新本地脚本、快捷方式和宿主配置里的路径，检查是否留下两个可触发的入口。
- `improve` 和 `evolve` 命令已移除。直接提供原始反馈、目标目录和希望保留的行为。旧提案可作为历史材料阅读，旧的应用与回滚记录无法在新版执行。
- 历史改动由已有 Git 仓库或文件备份管理。`VERSION`、`manifest.json` 和入口元数据仍记录发布版本。需要比较模型表现时，保留相同案例和环境下的实际输出。
- [2.0 至 2.6 的改造说明](upgrade-2.0.md)仅用于查阅历史。
