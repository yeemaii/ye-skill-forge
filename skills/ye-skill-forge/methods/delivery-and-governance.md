# 风险分级治理、可移植性与发布交付

> 加载条件：按成熟度选择审查与工具门禁、用户要求特定应用适配、跨团队分发打包、版本升级检查或执行发布预检时读取。

## 1. 风险分级与能力筛选

引入工程能力前先问三件事：是否改善真实决策？是否产生可复核证据？成本是否匹配目标风险？任一不成立即降级为可选。

| 成熟度 (`maturity_tier`) | 默认 `review` 深度 | 适用场景与必要门禁 |
| --- | --- | --- |
| `scaffold`（或未声明） | `local` | 个人或探索期：结构、静态信任、已有样例/证据（无基准时不强制）；覆盖约定完整任务，仅在用户要求原型时缩小范围 |
| `production` | `production` | 团队重复使用：增加触发/输出计划与版本绑定行为证据（缺口标 `warn`，失败或无效证据标 `block`） |
| `library` | `distribution` | 共享基础设施：增加 Skill IR、分发注册审计、安全归档、安装模拟与升级检查；`release-check` 默认严格模式 |
| `governed` | `distribution` | 高权限/合规/外部发布：在 `library` 基础上增加权限策略审查、回滚账本与严格发布阻断 |

- 综合 `review` 只输出一份 `reports/review.json` 与 `review.md`（子检查与多 Skill 包的 Router/子组件结果嵌入 JSON，子组件自动继承包根 `security/permission_policy.json`）；只读审查用 `--no-report`。
- 静态门禁的 `checked` 与 `decision: pass` 仅表示所选静态/契约检查完成，语义与行为证据口径见 [review-and-verification.md](review-and-verification.md)。

## 2. 默认通用交付与按需应用适配

- **默认单源通用交付**：新建 Skill 默认 `target_platforms: ["generic"]`，直接交付一份完整通用源目录（或其 zip 归档），不默认编译三份平台副本。核心工作流不无条件绑定固定工具名、模型、shell 或子 Agent 机制；可按需保留 `agents/openai.yaml` 等可并存增强文件，其原生策略只在对应宿主生效。
- **按需应用适配（`compile`）**：仅在用户明确指定目标应用且存在真实入口/配置/语法差异时派生目标包；无需转换则直接交付同一源目录与安装说明。

| 目标 | 适配产物 | 建议安装路径（以客户端文档为准） |
| --- | --- | --- |
| `codex` | 完整源目录；缺少根 `agents/openai.yaml` 时生成最小 UI 元数据（已有原生文件原样保留） | `.agents/skills/<name>/` |
| `claude-code` | 完整源目录与根入口，保留原有 frontmatter | `.claude/skills/<name>/` |
| `generic` | 完整通用源目录与根入口，保留可并存增强文件 | `<client-skill-directory>/<name>/` |

旧别名 `openai`、`claude` 分别映射至前两者，`agent-skills-compatible`、`vscode` 映射至 `generic`。

- **适配器边界**：`compile` 只生成入口、元数据、`adapter.json`（含源摘要、shell 依赖与限制说明）和安装计划，**不自动改写客户端原生语法**（如 Claude Code `$ARGUMENTS`、`context: fork`、工具预授权），也不修改宿主客户端设置。若源 Skill 依赖 Bash 或 PowerShell，适配器如实保留并报告，不宣称自动跨 shell 兼容。
- **多 Skill 包适配**：缺少根 `SKILL.md` 时生成薄根入口指向 Router，完整保留相对路径；已有根入口优先用根 interface，缺失时继承 Router 的原生 `policy`、`dependencies` 并重定位相对图标路径。

## 3. 打包、安装模拟、升级与发布预检

```text
python <ENGINE_ROOT>/scripts/ye.py package <target> --output-dir dist
python <ENGINE_ROOT>/scripts/ye.py install-simulate <target> --package-dir dist
python <ENGINE_ROOT>/scripts/ye.py upgrade-check <target> --previous <prev-manifest-or-dir>
python <ENGINE_ROOT>/scripts/ye.py release-check <target> --package-dir dist [--strict]
```

- **信任与打包卫生**：`trust` 通过 Python AST 扫描 `.py` 脚本能力（含多导入、别名、局部别名重绑、`getattr`/动态导入、`Path.open`、`shutil` 等）及去注释模式扫描常见非 Python 脚本（`.sh/.ps1/.js/.ts` 等），并核验 `security/permission_policy.json` 语义（被 `deny` 的能力及 `default: deny` 下未声明能力直接阻断，其余未声明能力告警）。疑似密钥/私钥在源码、脚本或 `.env.example` 非占位值中均阻断编译与打包。
- **分发排除边界**：`compile` 与 `package` 默认排除 `reports/`、`dist/`、`.ye/`、`.git/`、`tests/`、虚拟环境、编辑器状态与私有 `.env*`（保留已扫描的 `.env.example/sample/template`；确需随包带测试时显式传 `--include-tests`）。`ye.py package` 默认先做结构校验（含单 Skill 未声明嵌套 `SKILL.md` 检查），可用 `--no-zip` 仅校验不写归档。
- **安装模拟与许可证**：`install-simulate` 在临时目录解压并验证路径安全与完整结构（单 Skill 拒绝多个活动 `SKILL.md`，示例须保持 `SKILL.example.md`；多 Skill 包验证整包、路由与交接）。分发 Ye 自身时自动携带仓库根 `LICENSE`，用户创建的 Skill 不继承该许可证。
- **升级与发布预检**：`upgrade-check` 支持标准 SemVer 2.0.0（含预发布版本如 `2.6.0-rc.1 < 2.6.0`），删除目标平台要求至少提升 major 版本。`release-check` 固定使用 `distribution` 深度；审查阻断或严格模式存在 warning 时直接中止，不再生成发布归档。
