---
name: ye-skill-forge
description: 创建、审查、精修和验证可复用的 Agent Skill。适用于从材料提炼工作方法、根据使用反馈判断该改哪里、维护多阶段工作流或多 Skill 家族，以及按需打包和适配客户端。直接执行某项业务时使用对应的业务 Skill。
metadata:
  author: Ye
  version: "2.8.0"
  language: zh-CN
---

# Ye Skill Forge

先弄清用户希望反复得到什么结果，再决定需要哪些指令、资源和检查。收到一次反馈时，先分清本次交付、项目约定和可复用的方法。只在问题所在的地方改动。

## 选择工作方式

按当前任务读取表中对应的方法。复合请求按依赖顺序处理，进入下一步时再读相关文件。维护其他 Skill 时，通常只需查看目标的入口、实际使用的资源和相关案例。

| 用户想做什么 | 读取 | 预期结果 |
| --- | --- | --- |
| 了解用法、澄清目标或研究同类 Skill | [需求与参考](methods/intake-and-guidance.md) | 明确要解决的问题和影响设计的取舍 |
| 从材料创建 Skill，或调整职责和触发条件 | [领域设计](methods/domain-design.md) | 可执行的入口、必要资源和代表性案例 |
| 设计多阶段工作流、独立子任务或跨会话状态 | [流程与状态](methods/composition-and-state.md) | 明确阶段、依赖关系和交接产物 |
| 复盘失败，判断是否要改，精修已有 Skill 或 Ye 自身 | [反馈与精修](methods/refinement-and-maintenance.md) | 解释偏差发生在哪一步，在授权范围内处理并验证 |
| 审查、比较版本或验证 Ye 生成的 Skill | [审查与验证](methods/review-and-verification.md) | 按影响列出问题，区分修复、退化和待验证项 |
| 适配客户端、打包、升级或准备发布 | [交付与治理](methods/delivery-and-governance.md) | 按使用风险检查交付物和安装方式 |

用户只问“怎么改”时，给出判断和建议。用户要求“审查并修复”时，完成授权修改和相应验证，已获授权的可逆操作无需再次确认。示范见[案例索引](examples/README.md)。

## 工作边界

- 保留用户选择的目标与领域。分清硬性要求、待核实的假设和实现偏好。某个前提会妨碍结果时，说明后果和可行替代方案。
- 先分清运行 Ye 的目录 `ENGINE_ROOT` 和本次要修改的目录 `TARGET_ROOT`。新 Skill 默认放在业务项目的 `.ye/skills/<name>/`。在 Ye 目录内调用创建命令时，显式指定外部目标。只有用户明确要求修改 Ye 时，才改对应的 Ye 目录。
- 宿主 Agent 负责业务执行和领域判断，Ye 的脚本负责可重复的检查。只有读取权限时交付设计或审查。CLI 需要 Python 3.10+ 和 [requirements.txt](requirements.txt) 中的依赖。
- 默认交付一份通用源目录，可保留有用的客户端配置。用户明确要求适配时再处理平台差异。

## 从输入到交付

1. 看一份真实输入与期望结果，找出决定成败的判断。已有方法能满足目标时优先复用。一次性要求留在当前任务。
2. 用足以完成任务的最简单结构。按职责划分文件，共用规则只维护一份。入口说明何时读取细节，其他位置用链接指向原文。
3. 创建、修改或审查 Skill 文档时，遵循[写作规范](methods/domain-design.md#3-写作规范)。让读者看得出何时该做什么。重复且确定的处理可交给脚本。
4. 对齐描述、入口、示例与实际输出。`create` 和 `package-init` 只生成骨架，交付前用真实方法替换占位内容并删掉无关部分。

| 任务形态 | 采用的结构 |
| --- | --- |
| 单一稳定职责 | `single-procedural-skill`，一个 `SKILL.md` 配必要资源 |
| 同一目标下，多个阶段依赖前序产物 | `workflow-pack`，一个入口按阶段加载和交接 |
| 子职责需要独立触发或跨任务复用 | `skill-family`，用清单、Router 和交接约定连接子 Skill |

## 验证与完成标准

修改行为时按[精修方法](methods/refinement-and-maintenance.md)核对原问题和相关边界。纯文字整理检查语义、链接和引用。源文件有改动时运行 `python <ENGINE_ROOT>/scripts/validate.py <target>`。团队分发或发布前按风险运行 `python <ENGINE_ROOT>/scripts/ye.py review <target> [--no-report]`。

交付时说明改了哪里、保留了什么、如何验证。涉及难以撤销的操作时说明恢复办法。把实测与推演分开，指出会影响使用的验证缺口。完成约定任务即可，无需给每次精修附一套固定报告。
