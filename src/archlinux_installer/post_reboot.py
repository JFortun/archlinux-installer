import os
import re
import subprocess
import tempfile
import time

from archlinux_installer.common import (
    fail,
    info,
    read_resource_lines,
    read_resource_text,
    run,
    warn,
)
from archlinux_installer.configuration import (
    TextPatch,
    apply_text_patches,
    ensure_line_after_last_prefix,
    write_managed_file,
)

SECTION_HEADER = re.compile(r"^[ \t]*\[([^\]\r\n]+)\][ \t]*$")


def _is_comment_line(line):
    """Return whether a physical line is a comment."""

    return line.lstrip().startswith(("#", ";"))


def _has_line_continuation(line):
    """Return whether a physical line ends with an unescaped continuation slash."""

    text = line.rstrip("\r\n")
    backslash_count = len(text) - len(text.rstrip("\\"))
    return backslash_count % 2 == 1


def _resource_section_assignments(content):
    """Return the one section and its unique assignments from a managed resource."""

    section = None
    assignments = []
    keys = set()

    for line in content.splitlines():
        stripped = line.strip()
        if not stripped or _is_comment_line(line):
            continue
        if _has_line_continuation(line):
            fail(
                "managed configuration resource cannot contain line continuations",
                scope="post_reboot._resource_section_assignments",
            )

        section_match = SECTION_HEADER.fullmatch(line)
        if section_match is not None:
            if section is not None:
                fail(
                    "managed configuration resource must contain exactly one section",
                    scope="post_reboot._resource_section_assignments",
                )
            section = section_match.group(1)
            continue

        if section is None:
            fail(
                "managed configuration assignment appears before its section",
                scope="post_reboot._resource_section_assignments",
            )
        key, separator, value = line.partition("=")
        key = key.strip()
        if not separator or not key or any(character.isspace() for character in key):
            fail(
                "invalid managed configuration assignment",
                scope="post_reboot._resource_section_assignments",
            )
        if key in keys:
            fail(
                "managed configuration resource contains duplicate assignments",
                scope="post_reboot._resource_section_assignments",
            )
        keys.add(key)
        assignments.append((key, value))

    if section is None or not assignments:
        fail(
            "managed configuration resource must contain assignments",
            scope="post_reboot._resource_section_assignments",
        )
    return section, assignments


def _line_ending(line):
    """Return the newline suffix from one physical line."""

    if line.endswith("\r\n"):
        return "\r\n"
    if line.endswith("\n"):
        return "\n"
    if line.endswith("\r"):
        return "\r"
    return ""


def _resolved_conf_patches(path, current_text, managed_text):
    """Plan minimal edits for the installer-managed assignments in resolved.conf."""

    section, assignments = _resource_section_assignments(managed_text)
    lines = current_text.splitlines(keepends=True)
    if any(_has_line_continuation(line) and not _is_comment_line(line) for line in lines):
        fail(
            f"unexpected pre-change configuration state: {path}",
            scope="post_reboot._resolved_conf_patches",
        )
    line_starts = []
    sections = []
    offset = 0

    for line_index, line in enumerate(lines):
        line_starts.append(offset)
        section_match = SECTION_HEADER.fullmatch(line.rstrip("\r\n"))
        if section_match is not None:
            sections.append((section_match.group(1), line_index))
        offset += len(line)

    section_indices = [line_index for name, line_index in sections if name == section]
    if len(section_indices) != 1:
        fail(
            f"unexpected pre-change configuration state: {path}",
            scope="post_reboot._resolved_conf_patches",
        )

    section_index = section_indices[0]
    following_section_indices = [line_index for _, line_index in sections if line_index > section_index]
    section_end_line = following_section_indices[0] if following_section_indices else len(lines)
    section_end = line_starts[section_end_line] if section_end_line < len(lines) else len(current_text)
    newline = "\n"
    for line in lines[section_index:section_end_line]:
        if ending := _line_ending(line):
            newline = ending
            break

    patches = []
    missing_assignments = []
    for key, value in assignments:
        active_pattern = re.compile(rf"(?P<indent>[ \t]*){re.escape(key)}[ \t]*=")
        commented_pattern = re.compile(rf"(?P<indent>[ \t]*)[;#][ \t]*{re.escape(key)}[ \t]*=")
        active_matches = []
        commented_matches = []

        for line_index in range(section_index + 1, section_end_line):
            line = lines[line_index]
            line_without_ending = line.rstrip("\r\n")
            if match := active_pattern.match(line_without_ending):
                active_matches.append((line_index, match))
            elif match := commented_pattern.match(line_without_ending):
                commented_matches.append((line_index, match))

        if len(active_matches) > 1 or (not active_matches and len(commented_matches) > 1):
            fail(
                f"unexpected pre-change configuration state: {path}",
                scope="post_reboot._resolved_conf_patches",
            )
        if active_matches:
            line_index, match = active_matches[0]
        elif commented_matches:
            line_index, match = commented_matches[0]
        else:
            missing_assignments.append((key, value))
            continue

        line = lines[line_index]
        patches.append(
            TextPatch(
                line_starts[line_index],
                line_starts[line_index] + len(line),
                line,
                f"{match.group('indent')}{key}={value}{_line_ending(line)}",
            )
        )

    if missing_assignments:
        assignment_text = newline.join(f"{key}={value}" for key, value in missing_assignments)
        prefix = "" if section_end == 0 or current_text[section_end - 1] in "\r\n" else newline
        suffix = newline if section_end < len(current_text) or current_text.endswith(("\r", "\n")) else ""
        patches.append(TextPatch(section_end, section_end, "", f"{prefix}{assignment_text}{suffix}"))

    return patches


def wait_for_dns():
    """Wait until DNS resolution for archlinux.org succeeds."""

    for attempt in range(1, 61):
        if subprocess.run(["getent", "hosts", "archlinux.org"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False).returncode == 0:
            if attempt > 10:
                warn(
                    f"dns became available after delayed retries (attempt={attempt})",
                    scope="post_reboot.wait_for_dns",
                )
            break
        if attempt in (10, 30, 50):
            warn(
                f"still waiting for dns (attempt={attempt})",
                scope="post_reboot.wait_for_dns",
            )
        time.sleep(1)
    run("getent", "hosts", "archlinux.org", stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _validate_sudoers_policy(content):
    """Validate staged sudoers-rs policy content before replacing the live policy."""

    policy_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            newline="",
            prefix=".sudoers-rs.",
            dir="/etc",
            delete=False,
        ) as handle:
            policy_path = handle.name
            handle.write(content)
        run("visudo-rs", "-c", "-f", policy_path)
    except OSError as exc:
        fail(f"failed to stage sudoers-rs policy: {exc}", scope="post_reboot._validate_sudoers_policy")
    finally:
        if policy_path is not None:
            try:
                os.unlink(policy_path)
            except OSError as exc:
                warn(
                    f"failed to remove staged sudoers-rs policy {policy_path}: {exc}",
                    scope="post_reboot._validate_sudoers_policy",
                )


def post_reboot(username):
    """Run the post-reboot configuration stage inside the installed system."""

    info("loading post-reboot resources", scope="post_reboot.post_reboot")
    dns_conf = read_resource_text("post_reboot/dns.conf")
    resolved = read_resource_text("post_reboot/resolved.conf")
    pam_sudo = read_resource_text("post_reboot/pam_sudo")
    sudoers = read_resource_text("post_reboot/sudoers-rs")
    zram = read_resource_text("post_reboot/zram-generator.conf")
    packages = read_resource_lines("post_reboot/packages")

    if not username:
        fail(
            "--username is required for --stage post-reboot",
            scope="post_reboot.post_reboot",
        )

    info("configuring network stack", scope="post_reboot.post_reboot")
    run("install", "-d", "/etc/NetworkManager/conf.d")
    write_managed_file("/etc/NetworkManager/conf.d/dns.conf", dns_conf)
    apply_text_patches(
        "/etc/systemd/resolved.conf",
        lambda current_text: _resolved_conf_patches(
            "/etc/systemd/resolved.conf", current_text, resolved
        ),
    )
    run("ln", "-sf", "/run/systemd/resolve/stub-resolv.conf", "/etc/resolv.conf")
    run("systemctl", "enable", "--now", "systemd-resolved")
    run("systemctl", "enable", "--now", "NetworkManager")
    wait_for_dns()

    info("installing post-reboot packages", scope="post_reboot.post_reboot")
    run("pacman", "-S", "--noconfirm", "--needed", "--noprogressbar", *packages)

    info(f"creating user account ({username})", scope="post_reboot.post_reboot")
    run("useradd", "-m", "-G", "wheel", "--", username)
    run("passwd", "--", username)

    info("configuring sudo and pam", scope="post_reboot.post_reboot")
    write_managed_file("/etc/pam.d/sudo", pam_sudo)
    run("ln", "-sf", "/etc/pam.d/sudo", "/etc/pam.d/sudo-i")
    _validate_sudoers_policy(sudoers)
    write_managed_file("/etc/sudoers-rs", sudoers)
    run("install", "-d", "/usr/local/bin")
    for command in ("sudo", "visudo", "sudoedit", "su"):
        run("ln", "-sf", f"/usr/bin/{command}-rs", f"/usr/local/bin/{command}")

    info("configuring services", scope="post_reboot.post_reboot")
    write_managed_file("/etc/systemd/zram-generator.conf", zram)
    run("systemctl", "daemon-reload")
    run("systemctl", "restart", "systemd-zram-setup@zram0")
    run("systemctl", "enable", "--now", "tuned", "tuned-ppd", "bluetooth")
    ensure_line_after_last_prefix("/etc/pam.d/greetd", "auth", "auth       optional     pam_gnome_keyring.so")
    ensure_line_after_last_prefix("/etc/pam.d/greetd", "session", "session    optional     pam_gnome_keyring.so auto_start")
    run("systemctl", "enable", "cosmic-greeter")

    info("checking firmware updates", scope="post_reboot.post_reboot")
    run("fwupdmgr", "--json", "get-devices")
    run("fwupdmgr", "--json", "refresh")
    run("fwupdmgr", "--json", "get-updates", ok=(0, 2))
    run("fwupdmgr", "--json", "update", ok=(0, 2))

    info("rebooting after post-reboot configuration", scope="post_reboot.post_reboot")
    run("reboot")
