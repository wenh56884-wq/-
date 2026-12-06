# -*- coding: utf-8 -*-
# auto_commit.py - 启航系统自动存档: 检测到 git 改动就自动提交(只 commit 不 push)
#
# 用法:
#   python auto_commit.py                单次检查, 有改动就提交
#   python auto_commit.py --watch        常驻模式, 改动静默 60 秒后提交
#   python auto_commit.py --watch 120    常驻模式, 自定义静默期 120 秒
#
# 暂停开关: 在 D:/qihang 下新建文件 .auto_commit_off 即暂停, 删除恢复
# 日志:     C:/Users/22124/.qihang_autocommit.log (放仓库外, 避免被自动提交)

import subprocess, sys, os, time
from datetime import datetime

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(REPO)
LOGFILE = os.path.expanduser("~/.qihang_autocommit.log")

argv = sys.argv[1:]
WATCH = "--watch" in argv
QUIET = 60
if WATCH:
    i = argv.index("--watch")
    if i + 1 < len(argv) and argv[i + 1].isdigit():
        QUIET = int(argv[i + 1])


def say(msg):
    line = "[%s] %s" % (datetime.now().strftime("%m-%d %H:%M:%S"), msg)
    print(line, flush=True)
    with open(LOGFILE, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def git_status():
    st = subprocess.run(["git", "status", "--porcelain"],
                        capture_output=True, text=True, encoding="utf-8", errors="ignore")
    return [l for l in st.stdout.splitlines() if l.strip()]


first = True
while True:
    if os.path.exists(os.path.join(REPO, ".auto_commit_off")):
        say("暂停中 (存在 .auto_commit_off)")
        if not WATCH:
            sys.exit(0)
        time.sleep(30)
        continue

    changes = git_status()

    if not changes:
        if first or not WATCH:
            say("无改动, 跳过")
        if not WATCH:
            sys.exit(0)
        first = False
        time.sleep(20)
        continue

    # watch 模式: 等静默期, 连续 QUIET 秒改动数不再变, 认为助手改完了
    if WATCH:
        n = len(changes)
        stable = 0
        while stable * 20 < QUIET:
            time.sleep(20)
            n2 = len(git_status())
            if n2 == n:
                stable += 1
            else:
                n = n2
                stable = 0
        changes = git_status()

    # 分类计数(仅用于提交信息)
    n_add = len([l for l in changes if l.startswith(("A ", "??"))])
    n_mod = len([l for l in changes if l[:2].strip() == "M"])
    n_del = len([l for l in changes if l[:2].strip() == "D"])
    msg = "自动存档 %s: %d 文件 (增%d 改%d 删%d)" % (
        datetime.now().strftime("%m-%d %H:%M"), len(changes), n_add, n_mod, n_del)

    for attempt in (1, 2):
        subprocess.run(["git", "add", "-A"], capture_output=True)
        r = subprocess.run(["git", "commit", "-m", msg],
                           capture_output=True, text=True, encoding="utf-8", errors="ignore")
        if r.returncode == 0:
            say("[OK] 第%d次提交成功 | %s" % (attempt, msg))
            break
        err = ((r.stderr or "") + (r.stdout or "")).strip()
        if attempt == 1 and "index.lock" in err:
            # 助手/其他进程正占用 git, 等 10 秒重试
            say("index.lock 冲突, 10 秒后重试")
            time.sleep(10)
            continue
        say("[FAIL] 提交失败: %s" % err[:300])
        break

    if not WATCH:
        sys.exit(0)
    time.sleep(20)
