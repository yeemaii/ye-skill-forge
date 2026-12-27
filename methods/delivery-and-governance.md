# 检查、适配与交付

按使用范围选择检查深度。需要为指定客户端适配、跨团队分发或升级时，再执行对应步骤。

## 1. 选择检查深度

| 成熟度 `maturity_tier` | 默认 `review` 深度 | 重点检查 |
| --- | --- | --- |
| `scaffold` 或未声明 | `local` | 个人使用。检查目录、入口、权限和已有案例，提示未完成的骨架 |
| `production` | `production` | 团队重复使用。增加触发、输出用例和版本绑定的行为证据。缺证据时警告，失败或证据无效时阻断 |
| `library` | `distribution` | 共享分发。增加 Skill IR 和注册信息检查 |
| `governed` | `distribution` | 高权限或受监管的交付。还要复核授权策略、恢复方案和发布条件 |

`review` 汇总子检查、Router 和子 Skill 的结果，写入 `reports/review.json` 与 `review.md`。子组件继承包根的 `security/permission_policy.json`。只读审查加 `--no-report`。`checked` 或 `decision: pass` 只说明所选检查的结果。业务效果另按[审查与验证](review-and-verification.md)判断。

## 2. 按需适配客户端

默认用 `target_platforms: ["generic"]`，交付一份完整目录或压缩包。可以保留 `agents/openai.yaml` 等增强文件。用户指定客户端时，先看现有目录能否直接用。只有实际存在配置或入口差异时才运行 `compile`。

| 目标 | 适配结果 | 建议安装位置，以客户端为准 |
| --- | --- | --- |
| `codex` | 保留已有配置。缺少根 `agents/openai.yaml` 时补充最小界面配置 | `.agents/skills/<name>/` |
| `claude-code` | 保留源目录、根入口和原有 frontmatter | `.claude/skills/<name>/` |
| `generic` | 保留通用入口与可共存的增强文件 | `<client-skill-directory>/<name>/` |

旧别名 `openai`、`claude` 分别映射到前两项。`agent-skills-compatible` 和 `vscode` 映射到 `generic`。

`compile` 生成适配目录、`adapter.json` 和安装计划，记录源摘要、Shell 依赖及使用限制。它不会修改客户端设置，也不会自动转换 `$ARGUMENTS`、`context: fork` 或工具预授权等原生语法。依赖特定 Shell 时保留说明，在目标环境单独验证。

多 Skill 包缺少根入口时，生成指向 Router 的入口并保留相对路径。优先采用根目录的 interface。必要时继承 Router 的 `policy` 和 `dependencies`，并重定位相对图标路径。

## 3. 打包、模拟安装和升级

```text
python <ENGINE_ROOT>/scripts/ye.py package <target> --output-dir dist
python <ENGINE_ROOT>/scripts/ye.py install-simulate <target> --package-dir dist
python <ENGINE_ROOT>/scripts/ye.py upgrade-check <target> --previous <prev-manifest-or-dir>
python <ENGINE_ROOT>/scripts/ye.py release-check <target> --package-dir dist [--strict]
```

编译、打包和安装模拟的 `--output-dir` 或 `--package-dir` 相对路径从目标 Skill 的根目录算起。例如，在项目里给 `.ye/skills/notes` 打包到 `dist`，归档就在 `.ye/skills/notes/dist/`。需要放到其他位置时可用绝对路径。

**打包前**，`trust` 静态检查脚本能力、疑似秘密和权限策略。Python 通过 AST 分析，其他常见脚本按文本扫描。策略拒绝的能力会阻断交付。未声明的能力默认告警，策略为 `default: deny` 时阻断。疑似密钥或私钥也会阻断编译与打包。

**归档时**，`compile` 和 `package` 默认排除 `reports/`、`dist/`、`.ye/`、`.git/`、`tests/`、虚拟环境、编辑器状态和私有环境文件。若清单声明了 `source_entries`，源文件摘要、编译和归档只收录列出的顶层文件和目录，仍然排除本地状态，权限扫描覆盖范围不变。环境文件只保留通过检查的 `.env.example`、`.env.sample` 和 `.env.template`。需要附测试时用 `--include-tests`。只检查结构时可给 `package` 加 `--no-zip`。

`validate` 从活动入口出发，沿 Markdown 的行内链接和引用式链接核对本地文件是否随包交付，也检查多 Skill 包声明的共享文件。脚本动态读取的资源还需实际运行验证。

**模拟安装时**，`install-simulate` 在指定目录查找目标的同名 ZIP，也可直接指定 ZIP 文件。它核对文件清单，在临时目录解压并逐个比对内容，再检查结构。单 Skill 只能有一个活动入口，示例用 `SKILL.example.md`。多 Skill 包还要检查路由和交接。许可证取自目标目录。分发 Ye 时附带根目录的 `LICENSE`，用户创建的 Skill 不继承该许可证。

**升级和发布时**，`upgrade-check` 按 SemVer 2.0.0 比较版本，删除目标平台需要提升主版本。`release-check` 使用 `distribution` 深度。审查被阻断，或严格模式下出现警告时，停止生成发布归档。
