---
name: ye-skill-forge
description: 创建、审查、从第一性原理精修重构和维护可复用的 Agent Skill、多阶段工作流包或多 Skill 家族。用于提炼领域方法、设计职责边界与状态产物、验证行为及按需跨应用交付，也可按需引导入门或研究同类 Skill；不作为目标 Skill 或子 Agent 的运行调度器。
metadata:
  author: Ye
  version: "2.6.0"
  language: zh-CN
---

# Ye Skill Forge

把用户意图和真实材料转化为最小、完整、可复用、可验证的 Skill。模型负责领域判断与结构设计，脚本负责确定性检查；衡量“更好”的唯一依据是用户结果、稳定方法、上下文效率与真实使用证据。

## 工作模式与按需加载

先判定请求类型，**只按命中条件读取对应的 L3 方法文件**。不默认全读，不串联读取无关文件；操作其他目标 Skill 时，无需读取 Ye 自身的 `core/`、`tests/` 源码或无关 `examples/`：

| 请求情形 | 模式 | 必读 L3 文件（一步直达） | 交付结果 |
| --- | --- | --- | --- |
| 首次调用、方向模糊、或要求先例研究 | 引导 / 澄清 | [methods/intake-and-guidance.md](methods/intake-and-guidance.md) | 入口建议、用户结果简报、1~2 个高信息量问题或先例取舍 |
| 从想法或材料设计、创建或重构触发边界 | 设计 / 构建 | [methods/domain-design.md](methods/domain-design.md) | 可执行 `SKILL.md`、配套资源、具体案例与结构验证 |
| 多阶段长流程、多 Skill 家族、或持续落盘状态 | 编排与状态 | [methods/composition-and-state.md](methods/composition-and-state.md) | 阶段隔离或 Router/handoff 契约、热冷分离状态设计 |
| 局部精修、诊断重构、规则删减与维护 | 精修 / 维护 | [methods/refinement-and-maintenance.md](methods/refinement-and-maintenance.md) | 根因诊断、原位精修（删/并/改）、四类样本核对 |
| 高风险留痕改动、版本回放、或自进化 Ye | 受控进化 | [methods/evolution.md](methods/evolution.md) | `proposal` 提案、显式变更集预览、绑定回放写入与回滚点 |
| 审查 Skill、记录行为证据或元能力对比 | 审查 / 验证 | [methods/review-and-verification.md](methods/review-and-verification.md) | 按严重度排序的发现、版本绑定证据、样本外验证与缺口 |
| 团队分发、跨应用适配、打包升级或发布预检 | 交付 / 治理 | [methods/delivery-and-governance.md](methods/delivery-and-governance.md) | 风险分级门禁、单源或按需适配包、安装模拟与升级结论 |

复合请求须顺序完成（如“审查并优化”须落盘修改，“分析失败并更新”须完成回归）。用户仅要求分析时不写源文件；已授权的可逆本地修改不再重复索取确认。参考示范按需查 [examples/README.md](examples/README.md)。

## 边界与宿主能力

- **路径隔离**：区分运行 Ye 的 `ENGINE_ROOT` 与用户授权的 `TARGET_ROOT`。新 Skill 优先写入用户指定路径，否则写入项目 `.ye/skills/<name>/`；严禁把生成产物写入 Ye 源目录或安装目录。修改 Ye 自身仅限明确授权的源仓库，不自动同步安装副本。
- **宿主适配**：先确认当前的读、写与脚本执行能力。缺编辑能力时只交付设计或审查；缺脚本运行环境时如实报告验证缺口（CLI 需 Python 3.10+ 与 [requirements.txt](requirements.txt)）。实际业务与子 Skill 执行由宿主 Agent 完成，Ye 不提供运行调度引擎。
- **默认通用交付**：默认产出单份完整通用 Skill 源目录，开场不询问应用包选择，不默认编译多平台副本；允许保留有实际用途的 `agents/openai.yaml` 等增强文件。仅在用户明确要求特定应用转换时按需适配。
- **保留目标，审查前提**：不替换用户选定的领域与目标。区分硬约束、事实假设和实现偏好，对会妨碍结果的前提说明后果与替代方案。同类职责优先复用或精修已有 Skill，一次性任务不包装成 Skill。

## 第一性原理设计与精修准则

1. **机制优于禁令，审慎保留负面约束**：先排查步骤倒置、指令冲突与判断依据缺失，优先靠调整步骤顺序、收紧输出契约或删除干扰词根治问题。确需保留负面规则时，须符合四类真实边界（不可逆红线、授权与隐私、近邻排他路由、带触发条件与替代动作的纠偏护栏）并通过“删掉它是否仍会犯错”的反事实检验；删净免责与防御性套话。
2. **精炼易读、单一事实源与反过拟合**：修改遵循 `delete > merge / rewrite > create`。在准确不失真的前提下优先追求精炼与高信息密度，但不用生僻造词或嵌套长句硬压字数，保持人机易读。每条原则只在一处定义（SSOT）；不把单次个案写死进规则，也不为迎合检查器或模板塞入空章节。
3. **全链路省上下文与产物卫生**：L1 只放路由语义，L2 保持紧凑并写明 L3 加载条件。职责内高内聚，阶段与模块边界零隐式依赖。持久化状态、日志与报告须做热冷分离、索引正文分离与有界 Schema，脚本默认只输出精简摘要。

## 形态选型与交付契约

| 形态 | 适用条件 | 最小交付结构 |
| --- | --- | --- |
| `single-procedural-skill` | 单一稳定职责 | 单入口 `SKILL.md` + 按需资源/脚本 |
| `workflow-pack` | 单一目标含多个强相依阶段（如大纲 -> 正文 -> 审核） | 单入口 L2 编排 + 阶段 L3 隔离加载 + 显式落盘产物交接 |
| `skill-family` | 子职责需独立触发或跨任务独立复用 | `package.json` + Router + 子 Skill + `shared/` + `handoff` + `route_cases.json` |

**输入与构建闭环**：接收目标、真实材料或已有 Skill -> 锁定最小形态与输入输出契约 -> 按 `适用条件 -> 判断依据 -> 行动 -> 缺值出口` 提炼领域方法 -> 对齐 `SKILL.md`、`description`、示例与元数据，并删去不适用模板章节。确定性重复处理才写脚本；`create` / `package-init` 仅产出骨架，替换泛化占位后才算完成。

## 风险分级验证与完成标准

- **按风险分级验证**：个人与局部精修完成 `validate.py`、边界核对与四类样本验证（正常或原问题、样本外新输入、近邻负例、原成功例）。生产与团队分发按成熟度运行 `python <ENGINE_ROOT>/scripts/ye.py review <target> [--no-report]`，覆盖触发与输出计划、信任审计、版本绑定行为证据、打包及安装模拟；完整 CLI 见 `python <ENGINE_ROOT>/scripts/ye.py --help`。
- **诚实交付与停止条件**：交付总结单独写清实际改动路径、根因与机制变化、保留行为、验证方式与证据类别（`static` / `executed` / `observed` / `missing`）、未验证缺口和回滚方式。完成授权改动与相称验证，且范围内无已知严重缺陷即停止，不为形式完美无限叠加规则或报告。
