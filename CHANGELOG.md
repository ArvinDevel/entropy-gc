# Changelog

## 1.0.0 (2026-12-01)

首个公开版本。仓库：https://github.com/ArvinDevel/entropy-gc

- 新增 `doctor / scan / plan / apply / verify / restore / report` 七个命令
- 跨生态发现 WorkBuddy / Claude Code / Codex session；支持 `--root` 自定义目录
- 分层：hot ≤7d / warm 7–30d / cold >90d / duplicate（内容 hash 相同）
- 内容寻址快照：gzip + sha256 manifest + snapshot root hash
- 写后回读校验；恢复时 hash 不匹配或损坏拒绝写出
- 原始会话只读；apply 必须显式带计划文件
- 存储目录 `0700`、文件 `0600`；全程无网络、无遥测
- SKILL.md 补齐 `description_zh / description_en / version`，对齐技能市场 frontmatter 规范
- `tests/smoke_test.py`：合成数据端到端测试 + 权限与失败拒绝断言
