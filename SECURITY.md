# 安全说明

## 数据流向

```
本地 session 文件 --read-only--> scan/plan --> 本地 store (0700/0600)
                                      |--apply--> gzip + sha256 对象
                                      |--restore--> 指定输出文件（0600）
```

- 无网络请求、无遥测、无外部 API 调用。
- 依赖只有 Python 标准库（`argparse / gzip / hashlib / json / os / re / sys / time / zlib`）。
- 不执行 session 里的任何内容；只把 JSONL 当作数据解析。

## 失败安全

| 场景 | 行为 |
|---|---|
| 未 scan 就 plan / report | 退出码 2，提示先 scan |
| apply 不带 `--plan` | argparse 拒绝，退出码 2 |
| 源文件不存在 | skip 并继续，不中断其他对象 |
| 归档写后 hash 不匹配 | 跳过该对象并报告 |
| 快照损坏 / hash 不匹配 | restore 拒绝写出，退出码 1 |
| store 目录权限 | 强制 `0700`，文件 `0600` |

## 仍需用户负责

- 快照保留会话原文，**不做脱敏**。API key、token、隐私信息可能仍在其中。
- `report` 与 `inventory.json` 含会话 ID 与源文件路径；对外分享前请检查。
- 建议启用全盘加密；不要把 store 放进公开同步目录。
- `restore` 的输出路径由用户指定；覆盖同名文件前请自行确认。

发现安全问题请通过仓库 Issue 反馈，不要在公开 issue 中贴真实 session 内容。
