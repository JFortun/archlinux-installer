import os
import sys

from archlinux_installer.common import configure_logging, fail, info, require_zipapp
from archlinux_installer.post_reboot import post_reboot
from archlinux_installer.pre_reboot import pre_reboot


def parse_args(argv):
    """Parse the installer stage, username, and log-level arguments."""

    stage = ""
    username = ""
    log_level = "info"
    i = 0
    while i < len(argv):
        current = argv[i]
        if current == "--stage" and i + 1 < len(argv):
            stage = argv[i + 1]
            i += 2
        elif current == "--username" and i + 1 < len(argv):
            username = argv[i + 1]
            i += 2
        elif current == "--log-level":
            if i + 1 >= len(argv):
                fail("missing value for --log-level", scope="main.parse_args")
            log_level = argv[i + 1]
            i += 2
        else:
            fail(
                "invalid command-line arguments",
                scope="main.parse_args",
            )
    if not stage:
        fail("--stage is required", scope="main.parse_args")
    return stage, username, log_level


def main(argv=None):
    """Dispatch the installer to the requested stage."""

    if argv is None:
        argv = sys.argv[1:]

    stage, username, log_level = parse_args(argv)
    configure_logging(log_level)
    script_name = os.path.basename(sys.argv[0])
    script_dir = os.path.abspath(os.path.dirname(sys.argv[0]) or ".")
    info(f"starting installer stage {stage} ({script_name})", scope="main.main")
    if stage == "pre-reboot":
        pre_reboot(script_name, script_dir)
        return
    if stage == "post-reboot":
        require_zipapp(os.path.join(script_dir, script_name))
        post_reboot(username)
        return
    fail(
        "unsupported --stage value",
        scope="main.main",
    )


if __name__ == "__main__":
    main(sys.argv[1:])
