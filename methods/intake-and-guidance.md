# 明确需求与研究参考方案

用户想了解 Ye、目标尚不明确或指定了参考资料时使用。任务已经清楚时，直接进入对应工作。

## 1. 从用户手上的材料开始

| 当前情况 | 怎么回应 |
| --- | --- |
| 只问 Ye 能做什么 | 用三四句话介绍与对方相关的用途，邀请对方选方向或给一个真实任务 |
| 只有一个想法或一串功能 | 先试着描述要交付的结果，并说明这是初步理解。每次只问一两个会影响方案的问题 |
| 已有输入、目标或失败案例 | 先读已有材料。只补充会改变职责、输入输出、授权或验收的缺口 |

优先找出用户反复要完成的工作、需要哪些输入和工具、什么情况下应转给其他任务，以及怎样判断结果合格。已有相似 Skill 时，先判断可否复用或精修。

分清目标、硬性要求、事实假设和实现偏好。某个前提会妨碍结果时，举例解释影响并提出选择。用户了解后仍坚持可行的偏好，就按该偏好执行。

真实任务或材料足以确认核心需求时，可据此设置 `root_confirmed`。核心职责仍不明确时，保持 `clarify`。不影响结果的名称、目录或文风细节可先作合理假设。只有客户端差异会改变方案时，才需要确认运行环境。

## 2. 需要脚本时，用简报生成骨架

把确认过的判断写入 JSON。`root_problem` 和 `root_confirmed` 记录问题和确认状态。用 `user_result`、`recurring_job`、`inputs`、`outputs` 和 `success_signals` 说明工作与验收要求。用 `triggers` 和 `near_neighbors` 举例说明何时该用、何时应退出。

用 `boundaries` 写职责边界，`constraints` 写执行中必须满足的条件，`permissions` 写授权范围。旧简报的 `exclusions` 和 `non_goals` 会合并到 `boundaries`。需要保留排版的输出样例放在 `output_example`。

多项内容用 JSON 数组逐条列出。`inputs`、`outputs` 和 `success_signals` 中的逗号按原文保留，字符串仍支持用分号分项。若分号本身属于内容，把整条放进数组。`tools` 和 `components` 等名称列表也支持用逗号分隔。

```text
python <ENGINE_ROOT>/scripts/ye.py intent --brief-file brief.json
python <ENGINE_ROOT>/scripts/ye.py create "<显示名>" --slug <name> --brief-file brief.json --require-ready
```

`intent` 检查字段并列出待确认的问题。多个阶段列在 `components` 时，默认建议 `workflow-pack`。独立子职责可在 `composition` 下声明 `children`、`router` 或 `independent_triggers`。

`create` 生成单个入口的骨架。加上 `--require-ready` 可在缺少必要信息时停止创建。需要多个独立入口时，按[流程与状态](composition-and-state.md)用 `package-init` 创建。

## 3. 研究同类 Skill

用户没要求对比时，直接使用已有材料。指定了链接、目录或 Skill 时，研究指定资料和必要引用。明确要求外部调研时，围绕具体设计难题查找同类实现。任务本身需要的领域资料和工具文档照常查阅。

读入口和真正决定行为的资源。区分源码里写了什么、实际运行证明了什么。下载量和星标只能辅助筛选。只读检查外部代码，未经审查不执行。

说明哪些机制值得保留、需要调整或应当舍弃，并给出理由。没有合适的做法时可以自行设计。复用代码、模板或素材时核对许可证并保留要求的声明。资料无法访问时指明缺口，继续能完成的部分。
