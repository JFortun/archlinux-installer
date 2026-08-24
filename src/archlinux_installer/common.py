import datetime as dt
import importlib.resources
import shlex
import subprocess
import sys
import zipfile
from pathlib import Path

LOG_LEVELS = ("debug", "info", "warn", "error")
LOG_LEVEL_PRIORITIES = {"debug": 10, "info": 20, "warn": 30, "error": 40}
CURRENT_LOG_LEVEL = "info"


def _timestamp_utc():
    """Return an ISO-8601 UTC timestamp with millisecond precision."""

    return dt.datetime.now(dt.UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _log(level, scope, message):
    """Emit a formatted log record when the level is enabled."""

    if LOG_LEVEL_PRIORITIES[level] < LOG_LEVEL_PRIORITIES[CURRENT_LOG_LEVEL]:
        return
    print(f"{_timestamp_utc()} | {level.upper()} | {scope} | {message}", file=sys.stderr, flush=True)


def configure_logging(level):
    """Configure the minimum log level for runtime logging."""

    candidate = str(level).strip().lower()
    if candidate not in LOG_LEVEL_PRIORITIES:
        fail(f"invalid --log-level value: {level!r} (expected: {', '.join(LOG_LEVELS)})", scope="logging")
    global CURRENT_LOG_LEVEL
    CURRENT_LOG_LEVEL = candidate
    info(f"configured log level: {candidate}", scope="logging")


def info(message, *, scope="app"):
    """Log an informational message to stderr."""

    _log("info", scope, message)


def debug(message, *, scope="app"):
    """Log a debug message to stderr."""

    _log("debug", scope, message)


def warn(message, *, scope="app"):
    """Log a warning message to stderr."""

    _log("warn", scope, message)


def error(message, *, scope="app"):
    """Log an error message to stderr."""

    _log("error", scope, message)


def fail(message, code=1, *, scope="app"):
    """Log an error message and terminate the process."""

    error(message, scope=scope)
    raise SystemExit(code)


def read_text(path, *, allow_missing=False):
    """Read a UTF-8 text file, optionally allowing it to be missing."""

    try:
        return Path(path).read_text(encoding="utf-8", newline="")
    except FileNotFoundError:
        if allow_missing:
            return None
        fail(f"missing file: {path}", scope="common.read_text")
    except (OSError, UnicodeError) as exc:
        fail(f"failed to read {path}: {exc}", scope="common.read_text")


def read_resource_text(path):
    """Read a packaged text resource from the installer package."""

    try:
        resource = importlib.resources.files("archlinux_installer.resources").joinpath(path)
        return resource.read_text(encoding="utf-8")
    except (FileNotFoundError, ModuleNotFoundError, OSError, UnicodeError) as exc:
        fail(f"failed to read resource {path}: {exc}", scope="common.read_resource_text")


def read_resource_lines(path):
    """Read non-empty, non-comment lines from a packaged text resource."""

    return [line for line in read_resource_text(path).splitlines() if line and not line.startswith("#")]


def run(*cmd, input=None, ok=(0,), append=None, stdout=None, stderr=None):
    """Run a command, echo it to stderr, and exit on unexpected status."""

    cmd = [str(part) for part in cmd]
    shown = shlex.join(cmd) + (f" >> {shlex.quote(str(append))}" if append else "")
    print(f"+ {shown}", file=sys.stderr, flush=True)
    try:
        if append:
            with open(append, "a", encoding="utf-8") as handle:
                proc = subprocess.run(
                    cmd, input=input, text=input is not None, stdout=handle, stderr=stderr, check=False
                )
        else:
            proc = subprocess.run(
                cmd, input=input, text=input is not None, stdout=stdout, stderr=stderr, check=False
            )
    except OSError as exc:
        fail(f"failed to execute command {shlex.join(cmd)}: {exc}", scope="common.run")
    if proc.returncode not in ok:
        error(f"command failed ({proc.returncode}): {shlex.join(cmd)}", scope="common.run")
        raise SystemExit(proc.returncode)
    if proc.returncode != 0:
        warn(f"command returned accepted non-zero code ({proc.returncode}): {shlex.join(cmd)}", scope="common.run")
    return proc


def chroot(*cmd):
    """Run a command inside the mounted target system."""

    run("arch-chroot", "/mnt", *cmd)


def require_zipapp(script_path):
    """Exit unless the installer is running from a valid built zipapp."""

    if not script_path.endswith(".pyz") or not zipfile.is_zipfile(script_path):
        fail(f"installer stage must be run from the built .pyz artifact: {script_path}", scope="common.require_zipapp")
