# 演示记录（合成数据）

以下输出来自 `python3 tests/smoke_test.py`，使用三个合成会话（120 天 / 20 天 / 1 天），
分别放在 WorkBuddy、Claude Code、Codex 的 session 目录下。不含任何真实用户数据。

```text
[1/7] doctor
  PASS 发现 3 个生态的会话
[2/7] scan
  PASS 盘点 3 个会话
[3/7] plan
  PASS 生成分层计划
  PASS 恰有 1 个 cold 会话
[4/7] apply + 权限
  PASS 归档 1 个对象
  PASS 存储目录权限 0o700
  PASS manifest 权限 0o600
  PASS 原始会话逐字节未变
[5/7] verify
  PASS 对象 hash 校验通过
[6/7] restore
  PASS 恢复内容与原文件一致
[7/7] 损坏拒绝
  PASS 损坏对象被 verify 检出
  PASS hash 不匹配时拒绝写出

SMOKE TEST PASSED
```

人工演示可按同样顺序执行：

```bash
python3 skills/entropy-gc/scripts/entropy_gc.py doctor
python3 skills/entropy-gc/scripts/entropy_gc.py scan --json
python3 skills/entropy-gc/scripts/entropy_gc.py plan
# 人工审 plan 文件后：
python3 skills/entropy-gc/scripts/entropy_gc.py apply --plan <plan.json>
python3 skills/entropy-gc/scripts/entropy_gc.py verify
python3 skills/entropy-gc/scripts/entropy_gc.py report --print
```

截图建议：`scan --json`、`plan` 分层表、`verify` 通过、`restore` 哈希回显、损坏拒绝。
