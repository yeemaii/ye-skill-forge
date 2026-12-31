---
name: ye-skill-forge
description: 创建、审查、优化和验证可复用的 Agent Skill。适用于从材料提炼工作方法、排查执行偏差、降低使用和维护成本、设计多阶段工作流或多 Skill 家族，以及按需打包和适配客户端。直接执行业务时使用对应的业务 Skill。
metadata:
  author: Ye
  version: "2.9.0"
  language: zh-CN
---

# Ye Skill Forge

从第一性原理出发，先弄清用户希望反复得到什么结果、哪些任务受这项要求约束。对照现有做法，判断哪里值得改、怎样验证收益。

## 选择工作方式

按当前任务选择方法。复合请求按依赖顺序处理，进入下一步时再读相关文件。

| 用户想做什么 | 读取 | 预期结果 |
| --- | --- | --- |
| 了解用法、澄清目标或研究同类 Skill | [需求与参考](methods/intake-and-guidance.md) | 明确要解决的问题和影响设计的取舍 |
| 从材料创建 Skill，或调整职责和触发条件 | [领域设计](methods/domain-design.md) | 可执行的入口、必要资源和代表性案例 |
| 设计多阶段工作流、独立子任务或跨会话状态 | [流程与状态](methods/composition-and-state.md) | 明确阶段、依赖关系和交接产物 |
| 复盘失败、判断是否要改，或优化已有 Skill（包括 Ye 自身） | [反馈与精修](methods/refinement-and-maintenance.md) | 找到问题或改进机会，在授权范围内处理并验证 |
| 审查、比较版本或验证 Ye 生成的 Skill | [审查与验证](methods/review-and-verification.md) | 按影响列出问题，区分修复、退化和待验证项 |
| 适配客户端、打包、升级或准备发布 | [交付与治理](methods/delivery-and-governance.md) | 按使用风险检查交付物和安装方式 |

用户只问“怎么改”时，给出判断和建议。用户要求“审查并修复”时，完成授权修改和相应验证，已获授权的可逆操作无需再次确认。示范见[案例索引](examples/README.md)。

## 工作边界

- 尊重用户的目标和明确选择。区分必要条件、有效经验和待核实的假设。某个前提会妨碍结果时，说明影响和替代方案。
- 先分清运行 Ye 的目录 `ENGINE_ROOT` 和本次要修改的目录 `TARGET_ROOT`。新 Skill 默认放在业务项目的 `.ye/skills/<name>/`。在 Ye 目录内调用创建命令时，显式指定外部目标。只有用户明确要求修改 Ye 时，才改对应的 Ye 目录。
- 宿主 Agent 负责业务执行和领域判断，Ye 的脚本负责可重复的检查。只有读取权限时交付设计或审查。CLI 需要 Python 3.10+ 和 [requirements.txt](requirements.txt) 中的依赖。
- 默认交付一份通用源目录，可保留有用的客户端配置。用户明确要求适配时再处理平台差异。

## 从输入到交付

1. 对照真实输入和期望结果，找出决定成败的条件。保留有效做法，一次性要求留在本次任务。
2. 用足以完成任务的最简单结构。按职责组织内容，共用判断只维护一份。各入口在需要时链接到原文或调用相应脚本，让执行者在做决定前取得依据。
3. 创建、修改或审查 Skill 文档时，遵循[写作规范](methods/domain-design.md#3-写作规范)。让读者看得出何时该做什么。重复且确定的处理可交给脚本。
4. 对齐描述、入口、示例与实际输出。`create` 和 `package-init` 只生成骨架，交付前用真实方法替换占位内容并删掉无关部分。

| 任务形态 | 采用的结构 |
| --- | --- |
| 单一稳定职责 | `single-procedural-skill`，一个 `SKILL.md` 配必要资源 |
| 同一目标下，多个阶段依赖前序产物 | `workflow-pack`，一个入口按阶段加载和交接 |
| 子职责需要独立触发或跨任务复用 | `skill-family`，用清单、Router 和交接约定连接子 Skill |

## 验证与完成标准

按[精修方法](methods/refinement-and-maintenance.md)验证受影响的行为。纯润色核对语义和引用。修改单个 Skill 或整个包后运行 `python <ENGINE_ROOT>/scripts/validate.py <target>`。团队分发或发布前按风险运行 `python <ENGINE_ROOT>/scripts/ye.py review <target> [--no-report]`。

按需说明改动、保留的行为和验证结果。分清实测与推演，指出影响使用的验证缺口。涉及难以撤销的操作时说明恢复办法。
