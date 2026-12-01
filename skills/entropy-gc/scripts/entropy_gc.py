#!/usr/bin/env python3
"""
entropy_gc.py — AI 工作流的会话整理与自动 GC

可移植版本：不依赖任何仓库路径，纯标准库，Python 3.9+。

默认扫描（存在才扫）：
  ~/.workbuddy/projects    WorkBuddy
  ~/.claude/projects       Claude Code
  ~/.codex/sessions        Codex

默认存储：$ENTROPY_GC_HOME 或 ~/.workbuddy/entropy-gc

铁律：
  1. 原始会话只读，永不修改、永不删除。
  2. 先出 plan（diff），apply 才落地。
  3. 归档写后立即回读校验；恢复时 hash 不匹配拒绝写出。
  4. 不判断内容好坏，只按可观测信号分层。
  5. 存储目录 0700、文件 0600；全程无网络、无遥测。

用法：
  python3 entropy_gc.py doctor
  python3 entropy_gc.py scan
  python3 entropy_gc.py plan --hot 7 --warm 30 --cold 90
  python3 entropy_gc.py apply --plan store/plans/<id>.json
  python3 entropy_gc.py verify
  python3 entropy_gc.py report
  python3 entropy_gc.py restore --session <id-prefix> --out ./restored.jsonl
"""

import argparse
import gzip
import hashlib
import json
import os
import re
import sys
import time
import zlib
from collections import Counter
from datetime import datetime, timezone

HOME = os.path.expanduser("~")
DAY = 86400
CJK = re.compile(r"[\u4e00-\u9fff]")
DECISION = re.compile(
    r"(决定|结论|选择|采用|不要|必须|方案是|最终|改成|放弃|优先|判断是|定下来|取舍|"
    r"decided|decision|instead|rather than|we chose)"
)
PROCESS_TYPES = {
    "reasoning", "function_call", "function_call_result", "file-history-snapshot",
    "tool_use", "tool_result", "response_item", "event_msg",
}

ROOTS = [
    ("workbuddy", os.path.join(HOME, ".workbuddy", "projects")),
    ("claude-code", os.path.join(HOME, ".claude", "projects")),
    ("codex", os.path.join(HOME, ".codex", "sessions")),
]


def store_dir():
    return os.environ.get("ENTROPY_GC_HOME") or os.path.join(HOME, ".workbuddy", "entropy-gc")


def now():
    return time.time()


def sha_bytes(b):
    return hashlib.sha256(b).hexdigest()


def sha_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def private_dir(path):
    """存储目录只给当前用户读写；失败不阻断，但绝不放大权限。"""
    os.makedirs(path, mode=0o700, exist_ok=True)
    try:
        os.chmod(path, 0o700)
    except OSError:
        pass


def private_file(path):
    """返回以 0600 打开的文件对象，避免快照被同机其他用户读取。"""
    f = open(path, "w")
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    return f


def secure_json_dump(obj, path):
    with private_file(path) as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)


def est_tokens(text):
    cjk = len(CJK.findall(text))
    return int(cjk + max(0, len(text) - cjk) / 4)


def text_of(entry):
    """跨格式取文本：WorkBuddy / Claude Code / Codex 都能覆盖。"""
    parts = []
    for key in ("content", "rawContent", "text", "message"):
        v = entry.get(key)
        if isinstance(v, str):
            parts.append(v)
        elif isinstance(v, list):
            for b in v:
                if isinstance(b, dict):
                    parts.append(b.get("text") or b.get("content") or "")
                elif isinstance(b, str):
                    parts.append(b)
        elif isinstance(v, dict):
            c = v.get("content")
            if isinstance(c, str):
                parts.append(c)
            elif isinstance(c, list):
                for b in c:
                    if isinstance(b, dict):
                        parts.append(b.get("text") or b.get("content") or "")
    return " ".join(p for p in parts if isinstance(p, str))


def role_of(entry):
    r = entry.get("role") or entry.get("type")
    if isinstance(entry.get("message"), dict):
        r = entry["message"].get("role") or r
    return r


def strip_noise(t):
    t = re.sub(r"<system-reminder[\s\S]*?</system-reminder>", " ", t)
    t = re.sub(r"<[^>]{1,60}>", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def load_entries(path):
    out = []
    with open(path, "r", errors="ignore") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                out.append({"type": "_unparsable"})
    return out


def session_files(roots):
    """返回 [(source, project, path)]。"""
    found = []
    for source, root in roots:
        if not os.path.isdir(root):
            continue
        for dirpath, _dirnames, filenames in os.walk(root):
            for name in filenames:
                if not (name.endswith(".jsonl") or name.endswith(".ndjson")):
                    continue
                if name.endswith(".file-rollback.ndjson"):
                    continue
                path = os.path.join(dirpath, name)
                project = os.path.basename(dirpath)
                found.append((source, project, path))
    return sorted(found, key=lambda x: x[2])


def resolve_roots(args):
    if args.root:
        return [("custom", os.path.abspath(r)) for r in args.root]
    return ROOTS


# ---------------------------------------------------------------- commands


def cmd_doctor(args):
    print(f"store   : {store_dir()}")
    print(f"python  : {sys.version.split()[0]}")
    total = 0
    for source, root in resolve_roots(args):
        ok = os.path.isdir(root)
        n = len(session_files([(source, root)])) if ok else 0
        total += n
        flag = "ok  " if ok else "skip"
        print(f"[{flag}] {source:<12} {root}  sessions={n}")
    print(f"\n合计 {total} 个会话文件。")
    if total == 0:
        print("没有发现会话目录。用 --root 指定你自己的 session 目录。")
    print("下一步：python3 entropy_gc.py scan")


def cmd_scan(args):
    sd = store_dir()
    private_dir(sd)
    rows = []
    for source, project, path in session_files(resolve_roots(args)):
        st = os.stat(path)
        entries = load_entries(path)
        types = Counter(e.get("type", "?") for e in entries)
        tokens = 0
        durable = []
        for e in entries:
            t = text_of(e)
            tokens += est_tokens(t)
            if role_of(e) == "user":
                clean = strip_noise(t)
                for sent in re.split(r"[。\n！？!?]", clean):
                    sent = sent.strip()
                    if 8 <= len(sent) <= 240 and DECISION.search(sent):
                        durable.append(sent)
        proc = sum(v for k, v in types.items() if k in PROCESS_TYPES)
        rows.append({
            "source": source,
            "project": project,
            "session": os.path.splitext(os.path.basename(path))[0],
            "path": path,
            "bytes": st.st_size,
            "age_days": round((now() - st.st_mtime) / DAY, 1),
            "mtime": datetime.fromtimestamp(st.st_mtime, timezone.utc).isoformat(),
            "entries": len(entries),
            "types": dict(types),
            "est_tokens": tokens,
            "process_ratio": round(proc / max(1, len(entries)), 3),
            "durable_lines": len(durable),
            "durable_samples": durable[:5],
            "sha256": sha_file(path),
        })
    inv = {"generated_at": datetime.now(timezone.utc).isoformat(), "sessions": rows}
    path = os.path.join(sd, "inventory.json")
    secure_json_dump(inv, path)
    total = sum(r["bytes"] for r in rows)
    print(f"[scan] {len(rows)} sessions / {total/1e6:.1f} MB -> {path}")
    if args.json:
        print(json.dumps({"sessions": len(rows), "bytes": total}, ensure_ascii=False))
    return 0


def cmd_plan(args):
    sd = store_dir()
    inv_path = os.path.join(sd, "inventory.json")
    if not os.path.exists(inv_path):
        print("[plan] 先运行 scan")
        return 2
    rows = json.load(open(inv_path))["sessions"]
    dup = Counter(r["sha256"] for r in rows)
    out = []
    for r in rows:
        age = r["age_days"]
        if dup[r["sha256"]] > 1:
            tier, why, action = "duplicate", "内容与其他会话完全相同", "dedupe"
        elif age <= args.hot:
            tier, why, action = "hot", f"{age:.0f} 天内有活动", "keep"
        elif age <= args.warm:
            tier, why, action = "warm", f"{age:.0f} 天，保留索引", "keep"
        elif age > args.cold:
            tier, why, action = "cold", f"{age:.0f} 天未活动，可归档", "archive"
        else:
            tier, why, action = "warm", f"{age:.0f} 天", "keep"
        out.append({
            "source": r["source"], "project": r["project"], "session": r["session"],
            "path": r["path"], "tier": tier, "reason": why, "action": action,
            "bytes": r["bytes"], "sha256": r["sha256"],
            "reclaim_bytes": r["bytes"] if action in ("archive", "dedupe") else 0,
        })
    plan = {
        "plan_id": datetime.now().strftime("%Y%m%dT%H%M%S"),
        "policy": {"hot_days": args.hot, "warm_days": args.warm, "cold_days": args.cold},
        "rows": out,
        "summary": {
            "total": len(out),
            "total_bytes": sum(r["bytes"] for r in out),
            "reclaim_bytes": sum(r["reclaim_bytes"] for r in out),
            "by_tier": dict(Counter(r["tier"] for r in out)),
        },
    }
    private_dir(os.path.join(sd, "plans"))
    p = os.path.join(sd, "plans", plan["plan_id"] + ".json")
    secure_json_dump(plan, p)

    s = plan["summary"]
    print(f"\n{'tier':<10}{'count':>7}{'MB':>10}   action")
    for tier in ("hot", "warm", "cold", "duplicate"):
        subset = [r for r in out if r["tier"] == tier]
        if not subset:
            continue
        mb = sum(r["bytes"] for r in subset) / 1e6
        act = {"hot": "keep", "warm": "keep", "cold": "archive", "duplicate": "dedupe"}[tier]
        print(f"{tier:<10}{len(subset):>7}{mb:>10.1f}   {act}")
    print(f"\n可归档 {s['reclaim_bytes']/1e6:.1f} MB / 共 {s['total_bytes']/1e6:.1f} MB")
    print(f"计划文件：{p}")
    print("审完再执行：apply --plan " + p)
    return 0


def load_manifest(sd):
    p = os.path.join(sd, "manifest.json")
    if os.path.exists(p):
        return json.load(open(p))
    return {"objects": {}, "snapshots": []}


def cmd_apply(args):
    sd = store_dir()
    obj_dir = os.path.join(sd, "objects")
    private_dir(obj_dir)
    plan = json.load(open(args.plan))
    man = load_manifest(sd)
    added = []
    for row in plan["rows"]:
        if row["action"] != "archive":
            continue
        src = row["path"]
        if not os.path.exists(src):
            print(f"[skip] 源文件不存在：{row['session']}")
            continue
        raw = open(src, "rb").read()
        digest = sha_bytes(raw)
        objs = os.path.join(obj_dir, digest + ".jsonl.gz")
        if not os.path.exists(objs):
            with gzip.open(objs, "wb", compresslevel=9) as f:
                f.write(raw)
            try:
                os.chmod(objs, 0o600)
            except OSError:
                pass
        with gzip.open(objs, "rb") as f:
            if sha_bytes(f.read()) != digest:
                print(f"[fail] 归档校验失败，跳过：{row['session']}")
                continue
        man["objects"][digest] = {
            "session": row["session"], "source": row["source"], "project": row["project"],
            "sha256": digest, "bytes": len(raw), "object": os.path.relpath(objs, sd),
            "source_path": src, "archived_at": datetime.now(timezone.utc).isoformat(),
        }
        added.append(digest)
    if added:
        man["snapshots"].append({
            "snapshot_id": "snap-" + datetime.now().strftime("%Y%m%dT%H%M%S"),
            "created_at": datetime.now(timezone.utc).isoformat(),
            "plan_id": plan["plan_id"],
            "object_count": len(added),
            "root": sha_bytes(json.dumps(sorted(added)).encode()),
            "objects": added,
        })
    secure_json_dump(man, os.path.join(sd, "manifest.json"))
    print(f"[apply] 归档 {len(added)} 个会话；原始文件未删除。")
    return 0


def cmd_verify(args):
    sd = store_dir()
    man = load_manifest(sd)
    bad = 0
    for digest, obj in man["objects"].items():
        p = os.path.join(sd, obj["object"])
        if not os.path.exists(p):
            print(f"[missing] {obj['session']}")
            bad += 1
            continue
        try:
            with gzip.open(p, "rb") as f:
                corrupt = sha_bytes(f.read()) != digest
        except (OSError, EOFError, zlib.error):
            corrupt = True
        if corrupt:
            print(f"[corrupt] {obj['session']}")
            bad += 1
    print(f"[verify] {len(man['objects'])} objects, {bad} bad")
    return 1 if bad else 0


def cmd_restore(args):
    sd = store_dir()
    man = load_manifest(sd)
    hit = next((o for o in man["objects"].values() if o["session"].startswith(args.session)), None)
    if not hit:
        print("[restore] 没找到该会话的快照")
        return 2
    out = args.out or os.path.join(os.getcwd(), hit["session"] + ".restored.jsonl")
    try:
        with gzip.open(os.path.join(sd, hit["object"]), "rb") as f:
            raw = f.read()
    except (OSError, EOFError, zlib.error):
        print("[restore] 快照读取失败，拒绝写出")
        return 1
    if sha_bytes(raw) != hit["sha256"]:
        print("[restore] hash 校验失败，拒绝写出")
        return 1
    with open(out, "wb") as f:
        f.write(raw)
    try:
        os.chmod(out, 0o600)
    except OSError:
        pass
    print(f"[restore] {out}")
    print(f"[restore] sha256={hit['sha256'][:16]}… 校验通过")
    return 0


def cmd_report(args):
    sd = store_dir()
    inv = json.load(open(os.path.join(sd, "inventory.json")))
    rows = inv["sessions"]
    man = load_manifest(sd)
    pd = os.path.join(sd, "plans")
    plans = sorted(os.listdir(pd)) if os.path.isdir(pd) else []
    plan = json.load(open(os.path.join(pd, plans[-1]))) if plans else None

    total = sum(r["bytes"] for r in rows)
    entries = sum(r["entries"] for r in rows)
    proc = sum(v for r in rows for k, v in r["types"].items() if k in PROCESS_TYPES)
    durable = sum(r["durable_lines"] for r in rows)
    old = [r for r in rows if r["age_days"] > 30]

    L = [
        "# 熵减 GC 报告",
        "",
        f"生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M')}　存储：`{sd}`",
        "",
        "## 存量",
        "| 指标 | 数值 |",
        "|---|---|",
        f"| 会话数 | {len(rows)} |",
        f"| 总占用 | {total/1e6:.1f} MB |",
        f"| 事件条数 | {entries:,} |",
        f"| 过程性条目占比 | {proc/max(1,entries)*100:.1f}% |",
        f"| 30 天以上未活动 | {len(old)} 个 / {sum(r['bytes'] for r in old)/1e6:.1f} MB |",
        f"| 可提取决策句 | {durable} 条 |",
        "",
    ]
    if plan:
        s = plan["summary"]
        L += [
            "## 本轮计划",
            "| 层级 | 数量 | 说明 |",
            "|---|---|---|",
            f"| hot（≤{plan['policy']['hot_days']}d） | {s['by_tier'].get('hot', 0)} | 活跃窗口 |",
            f"| warm | {s['by_tier'].get('warm', 0)} | 保留索引 |",
            f"| cold（>{plan['policy']['cold_days']}d） | {s['by_tier'].get('cold', 0)} | 归档不删除 |",
            f"| duplicate | {s['by_tier'].get('duplicate', 0)} | 内容重复 |",
            "",
            f"可归档 **{s['reclaim_bytes']/1e6:.1f} MB**（占 {s['reclaim_bytes']/max(1,s['total_bytes'])*100:.0f}%）。",
            "",
        ]
    L += [
        "## 快照",
        f"- 对象数：{len(man['objects'])}　快照批次：{len(man['snapshots'])}",
    ]
    for s in man["snapshots"][-3:]:
        L.append(f"- `{s['snapshot_id']}` root=`{s['root'][:16]}…` objects={s['object_count']}")
    L += [
        "",
        "## 体积 Top 10",
        "| 会话 | 来源 | MB | 天数 | 过程占比 | 决策句 |",
        "|---|---|---|---|---|---|",
    ]
    for r in sorted(rows, key=lambda x: -x["bytes"])[:10]:
        L.append(
            f"| {r['session'][:10]} | {r['source']} | {r['bytes']/1e6:.2f} | "
            f"{r['age_days']:.0f} | {r['process_ratio']*100:.0f}% | {r['durable_lines']} |"
        )
    L += [
        "",
        "> 大部分字节是过程，不是知识。过程压成可恢复快照，知识提升成条目。",
    ]
    out = os.path.join(sd, "report.md")
    with private_file(out) as f:
        f.write("\n".join(L))
    print(f"[report] {out}")
    if args.print:
        print("\n".join(L))
    return 0


def main():
    ap = argparse.ArgumentParser(description="AI 工作流会话 GC（只读 + 可验证快照）")
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--root", action="append", help="自定义会话根目录，可重复")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("doctor", parents=[common]).set_defaults(func=cmd_doctor)

    p = sub.add_parser("scan", parents=[common])
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_scan)

    p = sub.add_parser("plan", parents=[common])
    p.add_argument("--hot", type=int, default=7)
    p.add_argument("--warm", type=int, default=30)
    p.add_argument("--cold", type=int, default=90)
    p.set_defaults(func=cmd_plan)

    p = sub.add_parser("apply", parents=[common])
    p.add_argument("--plan", required=True)
    p.set_defaults(func=cmd_apply)

    sub.add_parser("verify", parents=[common]).set_defaults(func=cmd_verify)

    p = sub.add_parser("restore", parents=[common])
    p.add_argument("--session", required=True)
    p.add_argument("--out")
    p.set_defaults(func=cmd_restore)

    p = sub.add_parser("report", parents=[common])
    p.add_argument("--print", action="store_true")
    p.set_defaults(func=cmd_report)

    args = ap.parse_args()
    return args.func(args) or 0


if __name__ == "__main__":
    sys.exit(main())
