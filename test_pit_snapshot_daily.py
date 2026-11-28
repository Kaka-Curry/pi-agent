"""守卫：PIT 快照步骤（2c/2d）已正确接入 18:00 主链。

覆盖两类真实事故形态：
  1. **新增步骤却忘同步 `KNOWN_STEPS`** —— run_daily_decision.sh 自己记录了这条规矩，
     不同步的后果是「合法步骤被 `--from-step` 判非法 → 退出码 2 硬失败」；
  2. **PIT 快照只手工跑** —— 漏跑一天，长期组合页 L1 的 rank/score 就静默停在
     上一交易日（页面看起来完全正常，是最难发现的一类故障）。
     ⇒ 必须由主链每日自动推进，且顺序不可颠倒（RANKSNAP 目标日跟随池链 tail）。

2026-09-21 Kaka 授权纳入主链时新增。
"""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CHAIN = ROOT / "run_daily_decision.sh"
WRAPPER = ROOT / "pit_snapshot_daily.sh"


def _chain_src() -> str:
    return CHAIN.read_text(encoding="utf-8")


def test_wrapper_exists_and_syntax_ok():
    assert WRAPPER.exists(), "pit_snapshot_daily.sh 缺失"
    r = subprocess.run(["/bin/bash", "-n", str(WRAPPER)], capture_output=True, text=True)
    assert r.returncode == 0, f"语法错误: {r.stderr}"


def test_chain_syntax_ok():
    r = subprocess.run(["/bin/bash", "-n", str(CHAIN)], capture_output=True, text=True)
    assert r.returncode == 0, f"run_daily_decision.sh 语法错误: {r.stderr}"


def test_every_step_is_declared_in_known_steps():
    """★ 核心守卫：源码里出现的每个 `step <n>` 都必须在 KNOWN_STEPS 里。

    这是 run_daily_decision.sh 头部明写的规矩（不同步 ⇒ --from-step 误判合法步骤）。
    """
    src = _chain_src()
    m = re.search(r'KNOWN_STEPS="([^"]+)"', src)
    assert m, "未找到 KNOWN_STEPS 声明"
    known = set(m.group(1).split())
    used = set(re.findall(r'^\s*step\s+([0-9]+[a-z]?)\s+"', src, re.M))
    assert used, "未解析到任何 step 调用（正则失效？）"
    missing = used - known
    assert not missing, f"这些步骤未同步到 KNOWN_STEPS：{sorted(missing)}"
    # 注：step 8（自检）**故意**不经 step() 调用（它需要拿到退出码决定主链退出码），
    #     故只校验 used ⊆ known 这一个方向，不反向要求 known ⊆ used。


def test_pit_steps_present_and_ordered():
    src = _chain_src()
    assert "step 2c" in src and "pit_snapshot_daily.sh --stage=pool" in src
    assert "step 2d" in src and "pit_snapshot_daily.sh --stage=ranking" in src
    # 顺序：pool 必须先于 ranking（RANKSNAP 目标日＝池链 tail，池没建就没得跟）
    # ⚠️ 必须锚定**行首的实际调用**（卡片说明里也写了 --stage=pool 字样，
    #    用裸字符串 index() 会命中注释，得到假顺序）
    def _pos(pat: str) -> int:
        m = re.search(pat, src, re.M)
        assert m, f"未找到调用：{pat}"
        return m.start()

    i_step2 = _pos(r'^\s*step 2 "')
    i_pool = _pos(r'^\s*step 2c ')
    i_rank = _pos(r'^\s*step 2d ')
    i_step3 = _pos(r'^\s*step 3 "')
    assert i_step2 < i_pool < i_rank < i_step3, (
        f"顺序错误：step2={i_step2} pool={i_pool} ranking={i_rank} step3={i_step3}")


def test_unknown_stage_returns_2_and_writes_nothing():
    """`--stage` 非法必须**响亮失败**（不许静默回退为 both 而误建快照）。"""
    r = subprocess.run(["/bin/bash", str(WRAPPER), "--stage=bogus"],
                       capture_output=True, text=True, cwd=str(ROOT))
    assert r.returncode == 2, f"非法 stage 应退出 2，实际 {r.returncode}"
    assert "非法" in (r.stdout + r.stderr)


def test_stage_gate_is_idempotent_on_real_repo():
    """真仓库跑各 stage：已存在/未落后 ⇒ 必须 0 退出且不新增文件（幂等）。"""
    import os

    def _snap_state():
        pool = {p.name for p in (ROOT / "data" / "pool_snapshots").glob("POOLSNAP-*")}
        rank = {p.name for p in (ROOT / "data" / "ranking_snapshots").glob("RANKSNAP-*")}
        return pool, rank

    before = _snap_state()
    for stage in ("pool", "ranking", "both"):   # both = 20:00 兜底任务的实际调用
        r = subprocess.run(["/bin/bash", str(WRAPPER), f"--stage={stage}"],
                           capture_output=True, text=True, cwd=str(ROOT))
        assert r.returncode == 0, f"{stage} 幂等重跑不应失败：{r.stdout}{r.stderr}"
        assert "无需推进" in r.stdout or "已存在" in r.stdout, \
            f"{stage} 应为「无需推进/已存在」路径，实际输出：{r.stdout}"
    assert _snap_state() == before, "幂等重跑不得新增/删除任何快照文件"
    assert os.path.isdir(ROOT / "output" / "research" / "pool_pit")


def test_does_not_use_pgrep_for_mutual_exclusion():
    """★ 回归防线：互斥判断**不得**用 `pgrep -f 脚本名`。

    实测事故（2026-09-21）：plist 里写成 `bash -lc "... pit_snapshot_daily.sh ..."` 时，
    父 shell 的命令行含脚本名子串 ⇒ `pgrep -f` 把它当成第二个实例，
    两个阶段全被误跳过（而任务看起来「成功结束」）。
    ⇒ 必须用 PID 锁文件（mkdir 原子占位）。
    """
    # 只检查可执行代码（注释里保留事故说明是**有意**的，不算违规）
    code = "\n".join(l for l in WRAPPER.read_text(encoding="utf-8").splitlines()
                     if not l.lstrip().startswith("#"))
    assert "pgrep" not in code, "互斥判断不得使用 pgrep（会被父进程命令行误判）"
    assert "lock.d" in code and "mkdir -p" in code, "缺少 PID 锁文件实现"


def test_lock_is_released_after_run():
    """跑完不得残留锁（否则下次运行会误判「已有实例」而永远跳过）。"""
    lock = ROOT / "output" / ".locks" / "pit_snapshot_daily.lock.d"
    subprocess.run(["/bin/bash", str(WRAPPER), "--stage=both"],
                   capture_output=True, text=True, cwd=str(ROOT))
    assert not lock.exists(), f"残留锁目录：{lock}"


# ── 20:00 兜底任务（launchd）──────────────────────────────────────────────
PLIST = Path.home() / "Library" / "LaunchAgents" / "com.kaka.pit-snapshot.plist"


def test_fallback_plist_schedule_is_daily_2000():
    """兜底任务必须是**每天** 20:00（不带 Weekday = 每天，周末可补上周五漏掉的那份）。"""
    if not PLIST.exists():
        import pytest
        pytest.skip("本机未安装 com.kaka.pit-snapshot.plist")
    import plistlib
    d = plistlib.loads(PLIST.read_bytes())
    assert d.get("Label") == "com.kaka.pit-snapshot"
    cal = d.get("StartCalendarInterval")
    assert isinstance(cal, dict), "应为单个 dict（若给 list 会退化成特定星期几）"
    assert cal.get("Hour") == 20 and cal.get("Minute") == 0
    assert "Weekday" not in cal, "不应限定星期几（要求每天）"
    assert d.get("RunAtLoad") is False, "不得 RunAtLoad（登录时会误跑一次）"


def test_fallback_plist_invokes_wrapper_only():
    """plist 必须直调 wrapper 的 --stage=both；

    ⚠️ 不得再用 `bash -lc "... --stage=pool; ... --stage=ranking"` 形式
       （父命令行含脚本名 ⇒ 旧 pgrep 互斥会误判，见上）。
    """
    if not PLIST.exists():
        import pytest
        pytest.skip("本机未安装 com.kaka.pit-snapshot.plist")
    import plistlib
    argv = plistlib.loads(PLIST.read_bytes())["ProgramArguments"]
    assert argv[0] == "/bin/bash"
    assert argv[1] == str(WRAPPER), f"应直调 wrapper，实际：{argv[1]}"
    assert "--stage=both" in argv
    assert "-lc" not in argv, "不得用 shell 字符串包装（会踩父命令行误判）"
