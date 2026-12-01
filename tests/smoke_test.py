#!/usr/bin/env python3
"""端到端冒烟测试：用合成 session 验证只读、归档、校验、恢复、失败拒绝。

不访问真实会话目录，不写用户 HOME。运行：
    python3 tests/smoke_test.py
"""

import hashlib
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
GC = ROOT / "skills" / "entropy-gc" / "scripts" / "entropy_gc.py"
DAY = 86400

ENTRIES = [
    {"type": "user", "role": "user", "content": "决定采用内容寻址快照，必须能验证恢复"},
    {"type": "reasoning", "content": "这只是过程性推理，不是结论"},
    {"type": "function_call", "name": "read_file", "arguments": "{}"},
    {"type": "function_call_result", "content": "file contents ..."},
    {"type": "assistant", "role": "assistant", "content": "结论：先出 diff 再落地"},
]


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def make_session(path, age_days):
    path.parent.mkdir(parents=True, exist_ok=True)
    entries = [dict(e) for e in ENTRIES]
    entries[0]["content"] += f"（会话 {path.stem}）"
    path.write_text("\n".join(json.dumps(e, ensure_ascii=False) for e in entries) + "\n")
    ts = time.time() - age_days * DAY
    os.utime(path, (ts, ts))


def run(env, *args):
    return subprocess.run(
        [sys.executable, str(GC), *map(str, args)],
        env=env, text=True, capture_output=True,
    )


def expect(cond, msg):
    if not cond:
        raise AssertionError(msg)
    print("  PASS", msg)


def main():
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="entropy-gc-smoke-"))
    try:
        home = tmp / "home"
        roots = [
            home / ".workbuddy" / "projects" / "demo",
            home / ".claude" / "projects" / "demo",
            home / ".codex" / "sessions",
        ]
        make_session(roots[0] / "old.jsonl", 120)
        make_session(roots[1] / "mid.jsonl", 20)
        make_session(roots[2] / "new.jsonl", 1)
        before = {p.name: sha(p) for r in roots for p in r.glob("*.jsonl")}

        env = os.environ.copy()
        env["HOME"] = str(home)
        env["ENTROPY_GC_HOME"] = str(tmp / "store")
        common = []
        for r in roots:
            common += ["--root", str(r)]

        print("[1/7] doctor")
        p = run(env, "doctor", *common)
        expect(p.returncode == 0 and "3 个会话" in p.stdout, "发现 3 个生态的会话")

        print("[2/7] scan")
        p = run(env, "scan", *common, "--json")
        expect(p.returncode == 0 and '"sessions": 3' in p.stdout, "盘点 3 个会话")

        print("[3/7] plan")
        p = run(env, "plan", *common)
        expect(p.returncode == 0 and "cold" in p.stdout, "生成分层计划")
        plans = sorted((tmp / "store" / "plans").glob("*.json"))
        plan = json.loads(plans[-1].read_text())
        expect(plan["summary"]["by_tier"].get("cold") == 1, "恰有 1 个 cold 会话")

        print("[4/7] apply + 权限")
        p = run(env, "apply", *common, "--plan", str(plans[-1]))
        expect(p.returncode == 0 and "归档 1 个会话" in p.stdout, "归档 1 个对象")
        mode = oct((tmp / "store").stat().st_mode & 0o777)
        expect(mode == "0o700", f"存储目录权限 {mode}")
        mode = oct((tmp / "store" / "manifest.json").stat().st_mode & 0o777)
        expect(mode == "0o600", f"manifest 权限 {mode}")
        after = {p.name: sha(p) for r in roots for p in r.glob("*.jsonl")}
        expect(before == after, "原始会话逐字节未变")

        print("[5/7] verify")
        p = run(env, "verify", *common)
        expect(p.returncode == 0 and "0 bad" in p.stdout, "对象 hash 校验通过")

        print("[6/7] restore")
        man = json.loads((tmp / "store" / "manifest.json").read_text())
        sid = next(iter(man["objects"].values()))["session"]
        out = tmp / "restored.jsonl"
        p = run(env, "restore", *common, "--session", sid, "--out", str(out))
        expect(p.returncode == 0 and sha(out) == before["old.jsonl"], "恢复内容与原文件一致")

        print("[7/7] 损坏拒绝")
        obj = tmp / "store" / next(iter(man["objects"].values()))["object"]
        data = bytearray(obj.read_bytes())
        data[len(data) // 2] ^= 0xFF
        obj.write_bytes(data)
        p = run(env, "verify", *common)
        expect(p.returncode == 1 and "1 bad" in p.stdout, "损坏对象被 verify 检出")
        p = run(env, "restore", *common, "--session", sid, "--out", str(tmp / "bad.jsonl"))
        expect(p.returncode == 1 and not (tmp / "bad.jsonl").exists(), "hash 不匹配时拒绝写出")

        print("\nSMOKE TEST PASSED")
        return 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
