"""잡코리아 보조 수집 (국내 PC용, 윈도우 작업 스케줄러가 1시간마다 실행)

깃허브(해외) 서버가 잡코리아에 막히거나 수집이 늦어져 잡코리아 목록이 3시간 넘게 오래됐을 때만
이 PC에서 잡코리아를 받아 jk_local.json 으로 올린다. 페이지는 둘 중 더 최신 것을 보여 준다.
--force: 오래되지 않았어도 바로 수집
이 폴더는 보조 수집 전용 사본이라 실행할 때마다 저장소 최신 상태로 맞춘다. 여기서 코드를 고치지 말 것.
"""
import json, os, subprocess, sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOG = ROOT / "jk_helper.log"
KST = timezone(timedelta(hours=9))
STALE = timedelta(hours=3)
ENV = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never", "PYTHONIOENCODING": "utf-8"}


def log(msg):
    old = LOG.read_text(encoding="utf-8").splitlines()[-300:] if LOG.exists() else []
    old.append(f"{datetime.now(KST):%Y-%m-%d %H:%M} {msg}")
    LOG.write_text("\n".join(old) + "\n", encoding="utf-8")


def run(*cmd, timeout=120):
    r = subprocess.run(cmd, cwd=ROOT, env=ENV, capture_output=True, text=True, encoding="utf-8", errors="replace",
                       stdin=subprocess.DEVNULL, timeout=timeout, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if r.returncode:
        raise RuntimeError(f"{' '.join(cmd[:3])} 실패({r.returncode}): {(r.stderr or r.stdout).strip()[-300:]}")
    return r.stdout.strip()


def read(name):
    p = ROOT / name
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def newest():
    """페이지가 지금 보여 주는 잡코리아 목록의 시각"""
    d = read("jobs.json")
    main = d.get("jk_updated")
    if main is None:
        main = "" if "잡코리아" in d.get("down", []) or d.get("mode") == "quick" else d.get("updated", "")
    return max(main, read("jk_local.json").get("updated", ""))


def sync():
    run("git", "fetch", "-q", "origin", "main")
    run("git", "reset", "-q", "--hard", "origin/main")


def main():
    sync()
    last = newest()
    if last and "--force" not in sys.argv:
        age = datetime.now(KST) - datetime.strptime(last, "%Y-%m-%d %H:%M").replace(tzinfo=KST)
        if age < STALE:
            return log(f"건너뜀: 잡코리아 목록이 최신 ({last})")
    py = str(Path(sys.executable).with_name("python.exe")) if os.name == "nt" else sys.executable
    out = run(py, "-I", "collect.py", "--only-jk", timeout=1500)
    new = (ROOT / "jk_local.json").read_bytes()
    for attempt in range(3):  # 그 사이 깃허브 수집이 올라왔으면 최신 상태 위에 다시 얹음
        sync()
        (ROOT / "jk_local.json").write_bytes(new)
        run("git", "add", "jk_local.json")
        run("git", "-c", "user.name=kims-log", "-c", "user.email=kims-log@users.noreply.github.com",
            "commit", "-q", "-m", f"잡코리아 보조 수집 {datetime.now(KST):%Y-%m-%d %H:%M}")
        try:
            run("git", "push", "-q", "origin", "HEAD:main")
            return log("올림: " + out.splitlines()[-1])
        except RuntimeError as e:
            err = e
    raise err


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        log(f"실패: {e}")
        sys.exit(1)
