---
name: entropy-gc
display_name: "会话熵减"
display_name_en: "Entropy GC"
description: "盘点并归档 AI 工作流会话：分层、可验证快照、熵收支表；原始会话只读，apply 需人工确认。支持 WorkBuddy / Claude Code / Codex。"
description_zh: "AI 会话盘点、归档与可验证快照"
description_en: "Audit, archive and verify AI coding sessions"
version: 1.0.0
author: ArvinDevel
license: MIT
metadata:
  category: developer-tools
---

# entropy-gc · AI 工作流的熵减

给个人 AI 工作流做内存管理：**分层 → 判据 → 快照 → 账本**。

核心判断：**大部分字节是过程，不是知识。** 过程压成可恢复的快照，知识提升成可读的条目。

## 何时用

- "我的上下文越来越乱 / AI 越用越笨 / 记不住又记太多"
- "帮我看看这些 session 占了多少、哪些能归档"
- "把三个月前的会话归档，但不能丢"
- "证明你恢复出来的就是那一刻"
- "给我一份熵收支表：删了什么、为什么、能不能退"

## 60 秒上手

```bash
# 定位脚本（技能装在用户级或插件里都能找到）
GC=$(find ~/.workbuddy/skills ~/.workbuddy/plugins -path '*entropy-gc*/scripts/entropy_gc.py' 2>/dev/null | head -1)

python3 "$GC" doctor     # 看能扫到哪些生态的会话（不写任何东西）
python3 "$GC" scan       # 盘点存量
python3 "$GC" plan       # 出 GC 计划（只生成 diff）
python3 "$GC" report     # 人可读的熵收支表
```

`apply` 必须由人批准后再执行：

```bash
python3 "$GC" apply --plan ~/.workbuddy/entropy-gc/plans/<plan_id>.json
python3 "$GC" verify
python3 "$GC" restore --session <id 前缀> --out ./restored.jsonl
```

## 命令

| 命令 | 作用 | 是否写盘 |
|---|---|---|
| `doctor` | 探测会话目录、统计文件数 | 否 |
| `scan` | 全量盘点 → `inventory.json` | 只写自己的 store |
| `plan` | 分层 + 判据 → `plans/<id>.json` | 只写计划 |
| `apply` | 归档 cold：gzip + 内容寻址 + manifest | 写对象，**不动原文件** |
| `verify` | 校验所有对象 hash | 否 |
| `restore` | 按 hash 恢复单个会话 | 写指定输出 |
| `report` | 生成 `report.md` | 是 |

通用参数：`--root <dir>`（可重复，指定自己的 session 目录）；存储位置：`$ENTROPY_GC_HOME`，默认 `~/.workbuddy/entropy-gc`。

## 分层与判据

| tier | 判据 | 动作 |
|---|---|---|
| hot | ≤7 天有活动 | 不动 |
| warm | 7–30 天 | 保留索引，按需取回 |
| cold | >90 天 | 归档为内容寻址对象 |
| duplicate | 内容 hash 相同 | 去重，保留一份 |

判据只使用可观测信号：**年龄 / 引用 / 重复 / 锚点健康度**。不做"这条重要不重要"的语义判断——那是人来审 diff 的事。详见 `references/policy.md`。

## 安全边界（铁律）

1. **原始会话只读。** 永不修改、永不删除、永不原地重写。
2. **先 diff 后 apply。** `plan` 是默认路径，`apply` 必须显式带计划文件。
3. **写后回读校验。** 归档对象写入后立即解压比对 hash，失败则跳过并报告。
4. **恢复不通过就拒绝。** hash 不匹配或快照损坏直接报错，不提供"强制恢复"。
5. **不做内容裁决。** 只分层，不评价对错。
6. **本地运行。** 无网络请求、无遥测；存储目录 `0700`、文件 `0600`。
7. **不脱敏。** 会话里原有的密钥、隐私仍在快照内，请用全盘加密并审慎分享导出文件。

## 输出物

```
$ENTROPY_GC_HOME/
├── inventory.json              # 全量盘点
├── plans/<plan_id>.json        # GC 计划（diff）
├── manifest.json               # 快照清单（hash / 大小 / 对象 / 根 hash）
├── objects/<sha256>.jsonl.gz   # 归档对象
└── report.md                   # 熵收支表
```

## 定时执行

**只跑 scan / plan / report，不自动 apply。** 这是"误删率"的闸门。

```cron
0 3 * * 0  python3 "$GC" scan && python3 "$GC" plan && python3 "$GC" report
```

在 WorkBuddy 里也可以交给定时任务执行同样的三连，产物落在同一个 store。

## 给其他 Agent 的调用契约

- `scan --json` 输出一行 JSON：`{"sessions": n, "bytes": n}`
- 退出码：`0` 成功 / `1` 校验失败 / `2` 前置条件不满足（未 scan、找不到会话）
- 所有中间产物是 JSON，字段稳定，可直接被上游 agent 消费
- **不要让 agent 自行调用 apply**：apply 必须由人在看过 plan 后触发

## 与既有方案的区别

Mem0 / Zep / Letta 做的是应用内记忆；heapy / Mempenny / memory-gc 做的是单生态的 memory 文件清理。
本技能补四件缺的事：

1. **跨生态**：WorkBuddy / Claude Code / Codex 同一本账
2. **可证明恢复**：内容寻址 + hash 校验，不是"备份了个 zip"
3. **熵收支表**：回收多少、为什么、能否退
4. **策略化 + 人在环**：自动出计划，人工批落地

## 已知边界

- 语义抽取只做决策句启发式，不做 LLM 事实抽取
- tombstone 状态机与矛盾裁决未实现（当前只做分层与归档）
- 只归档副本，不释放原目录空间（刻意保守）

## 测试与文档

- `python3 tests/smoke_test.py` — 合成数据端到端测试，不碰真实会话
- `references/policy.md` — 分层策略、度量口径、与 ontology 的边界
- `README.md` — 安装、命令、实测数据
