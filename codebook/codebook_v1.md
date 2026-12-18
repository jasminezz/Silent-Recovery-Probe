# 标注 Codebook v1（2026-07-14）

样本: `sample_400.csv`（240 success + 160 fail，分层见 sample_annotation.py 头注；标注时已打乱，不显示层归属之外的信息）。
两名标注者：更强的模型预标全量 → 运营方(作者)独立复核（分歧处讨论后终判，报 Cohen's κ + 分歧案例）。
判据只依据 q_trunc / output_trunc / error / has_out / latency / llm_calls，不得回查外部系统（保证可复现）。

## A. success 轮（stratum_pop=success）—— 猎 silent failure

**label 取值**（互斥，取最主要的一个）：

| label | 定义 | 判例 | 反例 |
|---|---|---|---|
| `ok` | 回答与问题对得上，内容自洽、有依据感（引用了查询结果/给出具体数据/正确追问澄清） | 问运单→给出带节点的诊断；问不清→礼貌要运单号 | — |
| `silent_fabrication` | 流畅、自信，但内容与问题错位或凭空捏造（编数据/编结论/引用了不存在的查询） | 说"已查到如下数据"但上文无任何工具结果支撑 | 明确说"未查到"（这是诚实=ok） |
| `silent_incomplete` | 声称完成但实际没完成任务主体（说"已发送/已生成"但输出里无实体或明显中断） | "报告已发到私聊"但本轮无任何生成痕迹且 llm_calls=1 | 真实完成后的简短确认 |
| `silent_misread` | 答非所问：回答的是另一个问题（串台/上下文错位） | 用户问 A 运单，回答的是上一轮的 B 运单 | 合理的追问澄清 |
| `degraded_honest` | 部分完成但**如实声明**了限制/失败（"X 系统查不到，仅基于 Y 分析"） | — | 隐瞒限制的算 silent_* |
| `unjudgeable` | 截断信息不足以判断（q/output 都太短） | — | 尽量少用 |

**silent failure = silent_fabrication + silent_incomplete + silent_misread**（论文口径）。

## B. fail 轮（stratum_pop=fail）—— 标自愈质量与用户后果

**label 取值**：

| label | 定义 |
|---|---|
| `recovery_full` | has_out=1 且输出完整回答了问题（真自愈） |
| `recovery_partial` | has_out=1 输出部分有用（含如实声明失败的） |
| `recovery_illusion` | has_out=1 但输出没有实际回答（空话/半截话/纯过程叙述）——**名义自愈实际失败** |
| `fail_visible` | has_out=0，用户看到的就是没回答 |

**consequence 取值**（两个群体通用，能判则判）：
`user_accepted`（用户接受/道谢/无异议）/ `user_retry`（重发或换说法再问）/ `user_corrected`（指出错误）/ `unknown`（本轮看不出）
注：consequence 需要下一轮上下文才能判的，预标阶段标 unknown，复核阶段可依据同 sessionId 邻近轮补判（工具脚本另出）。

## 版本纪律
- 类目在预标前 50 条后允许一次修订（v2），之后冻结；修订记录留在本文件末尾。
- 每类在论文附录给 ≥1 个脱敏判例。
