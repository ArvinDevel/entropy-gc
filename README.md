# entropy-gc

**AI 工作流的会话 GC**：分层归档、内容寻址快照、可验证恢复、熵收支账本。

给个人 AI 工作流做内存管理：**分层 → 判据 → 快照 → 账本**。
核心判断：**大部分字节是过程，不是知识。** 过程应被压成可恢复的快照，知识应被提升成可读的条目。

纯 Python 标准库，Python 3.9+，无 pip 依赖、无网络请求、无遥测。
默认扫描 WorkBuddy / Claude Code / Codex 三种 session 目录，也可 `--root` 指定任意目录。

中文解读：[《你的 AI 工作流 78% 是过程性垃圾》](docs/article.md)

## 实测数据

| 指标 | 结果 |
|---|---|
| 扫描范围 | WorkBuddy 121 + Claude Code 6 + Codex 1 = **128 个会话 / 128.9 MB** |
| 过程性条目占比（reasoning / tool call / result / snapshot） | **78.5%**（WorkBuddy 子集 93 会话 / 27,533 事件） |
| 30 天以上未活动 | 65 个 / 70.0 MB（58%，WorkBuddy 子集） |
| cold 归档 | 60.2 MB → 10.0 MB（**-83%**） |
| 完整性校验 | 69 / 69 通过；restore 抽检 sha256 通过 |

用途不是"省磁盘"——留着不贵，**找不到才贵**。它把过程压成可举证快照，把熵收支写成账本。

## 安装

### 方式 A：作为 WorkBuddy Skill（最快）

```bash
cp -r skills/entropy-gc ~/.workbuddy/skills/
```

重启后直接说："帮我盘点 session 存量，出一份熵收支表"，或显式调用 `/entropy-gc`。

### 方式 B：作为插件

本仓库根目录就是标准插件目录（含 `.codebuddy-plugin/plugin.json`）。
在支持插件市场的宿主里把它加为本地市场/插件源即可；`tests/` 与 `examples/` 不参与技能加载。

### 方式 C：只要 CLI

```bash
python3 skills/entropy-gc/scripts/entropy_gc.py doctor
```

## 使用

```bash
GC=skills/entropy-gc/scripts/entropy_gc.py

python3 $GC doctor                   # 探测会话目录（只读）
python3 $GC scan --json              # 盘点，输出一行 JSON
python3 $GC plan --cold 90           # 出计划（diff，不落地）
python3 $GC apply --plan <plan.json>  # 归档 cold（不动原文件）
python3 $GC verify                   # 校验对象 hash
python3 $GC report --print           # 熵收支表
python3 $GC restore --session <id 前缀> --out ./restored.jsonl
```

- `--root <dir>` 可重复，用于自定义 session 目录。
- 存储位置由 `$ENTROPY_GC_HOME` 指定，默认 `~/.workbuddy/entropy-gc`。
- 目录权限 `0700`，文件权限 `0600`。

**定时执行只跑 scan / plan / report，不自动 apply。** 误删率是唯一核心 KPI。

```cron
0 3 * * 0  python3 "$HOME/path/to/entropy-gc/skills/entropy-gc/scripts/entropy_gc.py" scan \
  && python3 "$HOME/path/to/entropy-gc/skills/entropy-gc/scripts/entropy_gc.py" plan \
  && python3 "$HOME/path/to/entropy-gc/skills/entropy-gc/scripts/entropy_gc.py" report
```

## 安全边界

1. 原始会话**只读**：永不修改、永不删除、永不原地重写。
2. 先 diff 后 apply：`apply` 必须显式带计划文件。
3. 写后回读校验：归档后立即解压比对 hash，失败跳过并报告。
4. 恢复失败即拒绝：hash 不匹配或快照损坏直接报错，不提供"强制恢复"。
5. 不做内容裁决：只按年龄 / 重复 / 锚点健康度分层，不评价对错。
6. 不脱敏：快照保留会话原文；请用全盘加密，导出文件谨慎分享。

详见 `skills/entropy-gc/SKILL.md` 与 `references/policy.md`。

## 与既有方案的区别

Mem0（写入时增删改）、Zep（双时态失效）、Letta（sleep-time 整理）、Anthropic memory tool + context editing、heapy / Mempenny / memory-gc（单生态 memory 文件清理）已经覆盖了"记忆管理"。
本项目补的是四件仍然缺的事：

| 缺口 | 本项目的做法 |
|---|---|
| 跨工具 | WorkBuddy / Claude Code / Codex 同一本账 |
| 可证明恢复 | 内容寻址 + sha256 校验，而不是"备份了个 zip" |
| 熵收支表 | 回收多少、为什么、能否退，全部可审计 |
| 人在环 | 自动出计划，人工批落地；Agent 不得自行 apply |

与 ontology 的关系：**ontology 是给组织立宪，熵减 GC 是给工作流做内存管理。** 只借 `derived_from / supersedes / contradicts / referenced_by` 四个谓词，不建类层次——个人场景的建模成本必须低于收益。

## 测试

```bash
python3 tests/smoke_test.py
```

用合成 session 跑完 doctor → scan → plan → apply → verify → restore → 损坏拒绝，不碰真实会话目录。
包含权限断言（store `0700` / manifest `0600`）与"原始文件逐字节未变"断言。

## 已知边界

- 语义抽取只做决策句启发式，不做 LLM 事实抽取。
- tombstone 状态机与矛盾裁决未实现（当前只做分层与归档）。
- 只归档副本，不释放原目录空间（POC 阶段刻意保守）。
- 目前按文件 mtime 分层，未读引用图谱。

## License

MIT © 2026 entropy-gc contributors
