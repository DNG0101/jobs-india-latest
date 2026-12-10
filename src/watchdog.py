"""Supervise the Linux ingestion process independently of its event loop."""
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path


MIB = 1024 * 1024
GRACE = 8
# These environment variables are private to the supervised worker.
_last_pulse = 0.0


from .errors import GracefulShutdownError


class StopRequested(GracefulShutdownError):
    pass


def progress():
    """Called only at real work boundaries; a stuck call cannot fake progress."""
    global _last_pulse
    directory = os.environ.get("SCRAPER_WATCH_DIR")
    if not directory:
        return
    now = time.monotonic()
    if now - _last_pulse < 0.25:
        return
    _last_pulse = now
    root = Path(directory)
    if (root / "stop").exists():
        raise StopRequested("Supervisor requested a safe stop")
    (root / "progress").touch()


def pressure(pid, limit_mb, disk_mb=128):
    if min(shutil.disk_usage(".").free, shutil.disk_usage(tempfile.gettempdir()).free) < disk_mb * MIB:
        return "low disk space"
    # Sum resident memory across the isolated worker group, including git children.
    rss = 0
    for stat in Path("/proc").glob("[0-9]*/stat"):
        try:
            fields = stat.read_bytes().rsplit(b")", 1)[1].split()
            if int(fields[2]) == pid:
                rss += int(fields[21]) * os.sysconf("SC_PAGE_SIZE")
        except (FileNotFoundError, ProcessLookupError, PermissionError):
            continue
    if rss >= limit_mb * MIB * 0.9:
        return "worker memory pressure"
    return None


def supervise(command, root, deadline, stall, memory_mb, *, poll=1, grace=GRACE, disk_mb=128):
    stamp = root / "progress"
    stamp.touch()
    version = stamp.stat().st_mtime_ns
    last = time.monotonic()
    if last >= deadline:
        print("::warning::Workflow time reserved for publication", flush=True)
        return 1
    worker = subprocess.Popen(command, start_new_session=True,
                              env={**os.environ, "SCRAPER_WATCH_DIR": str(root.resolve())})
    stopping = []
    def request_stop(signum, frame):
        stopping.append(signum)
    handlers = {sig: signal.signal(sig, request_stop) for sig in (signal.SIGINT, signal.SIGTERM)}
    try:
        while worker.poll() is None:
            now = time.monotonic()
            current = stamp.stat().st_mtime_ns
            if current != version:
                version, last = current, now
            reason = pressure(worker.pid, memory_mb, disk_mb)
            if stopping:
                reason = "controlled shutdown signal"
            elif now >= deadline:
                reason = "processing or workflow time limit"
            elif now-last >= stall:
                reason = "no worker progress"
            if reason:
                from .metrics import emit
                emit(timed_out=reason in ("processing or workflow time limit","no worker progress"),cancelled=bool(stopping))
                print(f"::warning::Watchdog stopped ingestion: {reason}", flush=True)
                (root / "stop").touch()
                try:
                    worker.wait(timeout=grace)
                except subprocess.TimeoutExpired:
                    pass
                return 1
            time.sleep(poll)
        return worker.returncode
    finally:
        # Descendants may still hold pipes even when their parent has exited.
        try:
            os.killpg(worker.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        try:
            worker.wait(timeout=5)
        finally:
            for sig, handler in handlers.items():
                signal.signal(sig, handler)


if __name__ == "__main__":
    from .config import load_config
    config = load_config()
    recovery = config["recovery"]
    now = time.monotonic()
    job_end = float(os.environ["SCRAPER_JOB_DEADLINE"])
    deadline = min(now + recovery["maximum_processing_seconds"],
                   job_end - recovery["publication_reserve_seconds"] - GRACE - 5)
    with tempfile.TemporaryDirectory() as directory:
        sys.exit(supervise([sys.executable, "-m", "src.safe_run", "main", *sys.argv[1:]], Path(directory),
                           deadline, recovery["maximum_stall_seconds"],
                           config["optimization"]["memory_safety_limit_mb"],
                           disk_mb=config["optimization"]["minimum_free_disk_mb"]))
