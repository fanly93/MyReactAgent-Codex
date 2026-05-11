"""
Phase 2 全量演示运行器

验证 Phase 2 全部成功标准（SC-001 ~ SC-008）。

用法：
  .venv/bin/python demos/phase2/run_all.py             # 运行全部
  .venv/bin/python demos/phase2/run_all.py 01 03       # 只运行指定演示
  .venv/bin/python demos/phase2/run_all.py --skip 04   # 跳过指定演示
"""

import subprocess
import sys
import time
from pathlib import Path

ROOT      = Path(__file__).parent.parent.parent
PHASE2_DIR = Path(__file__).parent


DEMOS = [
    ("01", "异步流式输出（SC-001）",              "01_async_streaming.py"),
    ("02", "arun() 与 run() 等价性（SC-002）",   "02_arun_consistency.py"),
    ("03", "OrchestratorAgent 并行模式（SC-003）", "03_orchestrator_parallel.py"),
    ("04", "OrchestratorAgent 串行模式",           "04_orchestrator_serial.py"),
    ("05", "OrchestratorAgent 流式（SC-008）",    "05_orchestrator_stream.py"),
]


class C:
    RESET  = "\033[0m"
    BOLD   = "\033[1m"
    RED    = "\033[91m"
    GREEN  = "\033[92m"
    YELLOW = "\033[93m"
    CYAN   = "\033[96m"
    GRAY   = "\033[90m"


def banner(text: str):
    line = "=" * 62
    print(f"\n{C.BOLD}{C.CYAN}{line}{C.RESET}")
    print(f"{C.BOLD}{C.CYAN}  {text}{C.RESET}")
    print(f"{C.BOLD}{C.CYAN}{line}{C.RESET}\n")


def run_demo(num: str, title: str, filename: str, timeout: int = 300) -> str:
    script = PHASE2_DIR / filename
    print(f"\n{C.BOLD}{'─'*62}{C.RESET}")
    print(f"{C.BOLD}▶  演示 {num}：{title}{C.RESET}")
    print(f"{C.GRAY}   {script.relative_to(ROOT)}{C.RESET}\n")

    t0 = time.perf_counter()
    try:
        proc = subprocess.run(
            [sys.executable, str(script)],
            cwd=str(ROOT),
            timeout=timeout,
            check=False,
        )
        elapsed = time.perf_counter() - t0
        if proc.returncode == 0:
            print(f"\n{C.GREEN}  ✅ 演示 {num} 通过  ({elapsed:.1f}s){C.RESET}")
            return "pass"
        else:
            print(f"\n{C.RED}  ❌ 演示 {num} 失败（exit {proc.returncode}）  ({elapsed:.1f}s){C.RESET}")
            return "fail"
    except subprocess.TimeoutExpired:
        elapsed = time.perf_counter() - t0
        print(f"\n{C.YELLOW}  ⚠️  演示 {num} 超时（>{timeout}s）{C.RESET}")
        return "timeout"
    except Exception as e:
        print(f"\n{C.RED}  ❌ 演示 {num} 异常: {e}{C.RESET}")
        return "fail"


def parse_args():
    args = sys.argv[1:]
    selected = set()
    skipped  = set()
    i = 0
    while i < len(args):
        if args[i] == "--skip" and i + 1 < len(args):
            for s in args[i + 1].split(","):
                skipped.add(s.strip().zfill(2))
            i += 2
        elif not args[i].startswith("--"):
            selected.add(args[i].zfill(2))
            i += 1
        else:
            i += 1
    return selected, skipped


if __name__ == "__main__":
    selected, skipped = parse_args()

    banner("MyReactAgent Phase 2 演示套件")
    print("  验证目标：SC-001 / SC-002 / SC-003 / SC-008")
    print("  演示范围：异步流式 · arun() · OrchestratorAgent 并行/串行/流式")

    results = {}
    for num, title, filename in DEMOS:
        if selected and num not in selected:
            continue
        if num in skipped:
            print(f"\n{C.GRAY}  ⏭  跳过演示 {num}：{title}{C.RESET}")
            results[num] = "skip"
            continue
        results[num] = run_demo(num, title, filename)

    # ── 汇总报告 ──────────────────────────────────────────────────────────────
    banner("Phase 2 演示结果汇总")

    status_icons = {
        "pass":    f"{C.GREEN}✅ 通过{C.RESET}",
        "fail":    f"{C.RED}❌ 失败{C.RESET}",
        "timeout": f"{C.YELLOW}⚠️  超时{C.RESET}",
        "skip":    f"{C.GRAY}⏭  跳过{C.RESET}",
    }

    counts = {"pass": 0, "fail": 0, "timeout": 0, "skip": 0}
    for num, title, _ in DEMOS:
        if num in results:
            s = results[num]
            counts[s] += 1
            icon = status_icons.get(s, s)
            print(f"  演示 {num}  {icon}  {title}")

    print(f"\n  通过: {counts['pass']}  失败: {counts['fail']}  "
          f"超时: {counts['timeout']}  跳过: {counts['skip']}")

    # SC 验收状态（根据演示结果推断）
    sc_mapping = {
        "SC-001": results.get("01"),
        "SC-002": results.get("02"),
        "SC-003": results.get("03"),
        "SC-008": results.get("05"),
    }
    print()
    for sc, status in sc_mapping.items():
        if status == "pass":
            print(f"  {C.GREEN}✅ {sc} 验收通过{C.RESET}")
        elif status == "fail":
            print(f"  {C.RED}❌ {sc} 验收失败{C.RESET}")
        elif status == "timeout":
            print(f"  {C.YELLOW}⚠️  {sc} 超时{C.RESET}")
        else:
            print(f"  {C.GRAY}⏭  {sc} 未运行{C.RESET}")

    if counts["fail"] == 0 and counts["timeout"] == 0:
        print(f"\n{C.BOLD}{C.GREEN}  🎉 Phase 2 全部演示通过！{C.RESET}")
        sys.exit(0)
    else:
        print(f"\n{C.BOLD}{C.RED}  ❌ 存在失败/超时演示，请检查日志{C.RESET}")
        sys.exit(1)
