import os
import re
import stat
import tempfile
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path

from archlinux_installer.common import debug, fail, read_text

MAX_DEBUG_CHANGE_LINES = 80


@dataclass(frozen=True)
class TextPatch:
    """An exact, guarded replacement span used by apply_text_patches."""

    start: int
    end: int
    expected_text: str
    replacement: str


def _detect_newline(text):
    """Return the newline convention used by a text blob."""

    if "\r\n" in text:
        return "\r\n"
    if "\r" in text:
        return "\r"
    return "\n"


def _has_trailing_newline(text):
    """Return whether a text blob ends with a newline."""

    return text.endswith(("\r\n", "\n", "\r"))


def _render_lines(lines, newline, trailing_newline):
    """Render lines using the given newline style and trailing newline policy."""

    if not lines:
        return ""
    text = newline.join(lines)
    if trailing_newline:
        text += newline
    return text


def _apply_existing_style(before_text, content):
    """Restyle content to match the original file when one exists."""

    if before_text is None:
        return content
    return _render_lines(content.splitlines(), _detect_newline(before_text), _has_trailing_newline(before_text))


def _iter_expected_states(expected_current):
    """Normalize expected pre-change content into an iterable of candidates."""

    if isinstance(expected_current, str):
        return (expected_current,)
    return tuple(expected_current)


def _validate_expected_current(path, before_text, expected_current, allow_missing):
    """Validate that the current file content matches one of the accepted states."""

    if before_text is None:
        if allow_missing:
            return
        fail(f"missing expected configuration file: {path}")

    if expected_current is None:
        return

    for candidate in _iter_expected_states(expected_current):
        if before_text == _apply_existing_style(before_text, candidate):
            return

    fail(f"unexpected pre-change configuration state: {path}")


def _validate_same_style(before_text, after_text):
    """Validate that a modified file kept the original newline style."""

    if before_text is None or after_text == "":
        return
    if _detect_newline(before_text) != _detect_newline(after_text):
        fail("modified configuration changed newline style")
    if _has_trailing_newline(before_text) != _has_trailing_newline(after_text):
        fail("modified configuration changed trailing newline style")


def _debug_log_change(scope, path, before_text, after_text):
    """Emit one compact debug record describing each text change operation."""

    if before_text == after_text:
        debug(f"no change for {path}", scope=scope)
        return
    before_lines = [] if before_text is None else before_text.splitlines()
    after_lines = [] if after_text is None else after_text.splitlines()
    matcher = SequenceMatcher(a=before_lines, b=after_lines)

    def _range_text(start, end):
        if end - start == 1:
            return f"line {start + 1}"
        return f"lines {start + 1}-{end}"

    output = [f"updated text section for {path}"]

    def _append_lines(lines, start, end, indent):
        """Append changed lines and report whether output reached its limit."""

        nonlocal emitted
        for index in range(start, end):
            if emitted >= MAX_DEBUG_CHANGE_LINES:
                output.append(f"  change output truncated for {path}")
                return True
            output.append(f"{indent}{index + 1} | {lines[index]}")
            emitted += 1
        return False

    emitted = 0
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            continue
        if tag == "insert":
            output.append(f"  INSERTED at {_range_text(j1, j2)}")
            if _append_lines(after_lines, j1, j2, "    "):
                break
            continue
        if tag == "delete":
            output.append(f"  REMOVED {_range_text(i1, i2)}")
            if _append_lines(before_lines, i1, i2, "    "):
                break
            continue
        output.append("  REPLACED")
        output.append(f"    BEFORE {_range_text(i1, i2)}")
        if _append_lines(before_lines, i1, i2, "      "):
            break
        output.append(f"    AFTER {_range_text(j1, j2)}")
        if _append_lines(after_lines, j1, j2, "      "):
            break
    debug("\n".join(output), scope=scope)


def _write_and_verify(path, before_text, expected_text):
    """Safely persist text content, then re-read it to verify the result."""

    _validate_same_style(before_text, expected_text)
    if before_text is None:
        _create_text_file(path, expected_text)
    else:
        _replace_existing_text_atomically(path, before_text, expected_text)
    after_text = read_text(path)
    if after_text != expected_text:
        fail(f"configuration write verification failed: {path}")
    return after_text


def _copy_extended_attributes(source, destination):
    """Copy all extended attributes between two regular files without following links."""

    try:
        attributes = os.listxattr(source, follow_symlinks=False)
        for attribute in attributes:
            value = os.getxattr(source, attribute, follow_symlinks=False)
            os.setxattr(destination, attribute, value, follow_symlinks=False)
    except AttributeError:
        return
    except OSError as exc:
        fail(
            f"failed to preserve extended attributes for {source}: {exc}",
            scope="configuration._replace_existing_text_atomically",
        )


def _replace_existing_text_atomically(path, before_text, expected_text):
    """Atomically replace a regular file after a pre-replace state check."""

    target = Path(path)
    temporary_path = None
    descriptor = None
    try:
        original_stat = target.lstat()
        if not stat.S_ISREG(original_stat.st_mode):
            fail(
                f"expected regular configuration file: {path}",
                scope="configuration._replace_existing_text_atomically",
            )
        if original_stat.st_nlink != 1:
            fail(
                f"refusing to replace hard-linked configuration file: {path}",
                scope="configuration._replace_existing_text_atomically",
            )

        descriptor, temporary_path = tempfile.mkstemp(prefix=f".{target.name}.", dir=target.parent)
        os.fchown(descriptor, original_stat.st_uid, original_stat.st_gid)
        os.fchmod(descriptor, stat.S_IMODE(original_stat.st_mode))
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="") as handle:
            descriptor = None
            handle.write(expected_text)
            handle.flush()
            os.fsync(handle.fileno())
        _copy_extended_attributes(path, temporary_path)

        current_stat = target.lstat()
        if (
            not stat.S_ISREG(current_stat.st_mode)
            or current_stat.st_nlink != 1
            or (current_stat.st_dev, current_stat.st_ino) != (original_stat.st_dev, original_stat.st_ino)
            or read_text(path) != before_text
        ):
            fail(f"unexpected pre-change configuration state: {path}")
        os.replace(temporary_path, target)
        temporary_path = None
    except FileNotFoundError:
        fail(f"unexpected pre-change configuration state: {path}")
    except OSError as exc:
        fail(f"failed to atomically write {path}: {exc}", scope="configuration._replace_existing_text_atomically")
    finally:
        if descriptor is not None:
            os.close(descriptor)
        if temporary_path is not None:
            try:
                os.unlink(temporary_path)
            except OSError:
                pass


def _create_text_file(path, content):
    """Create a UTF-8 text file without replacing a concurrently created file."""

    try:
        with Path(path).open("x", encoding="utf-8", newline="") as handle:
            handle.write(content)
    except FileExistsError:
        fail(f"unexpected pre-change configuration state: {path}")
    except OSError as exc:
        fail(f"failed to write {path}: {exc}", scope="configuration._create_text_file")


def apply_text_patches(path, patch_builder, *, allow_missing=False):
    """Apply caller-planned, non-overlapping text patches in one verified write."""

    if not callable(patch_builder):
        fail(f"invalid text patch builder for {path}")
    before_text = read_text(path, allow_missing=True)
    if before_text is None:
        if not allow_missing:
            fail(f"missing expected configuration file: {path}")
        source_text = ""
    else:
        source_text = before_text

    try:
        patches = tuple(patch_builder(source_text))
    except TypeError:
        fail(f"invalid text patches for {path}")
    for patch in patches:
        if not isinstance(patch, TextPatch):
            fail(f"invalid text patch for {path}")
        if not isinstance(patch.start, int) or not isinstance(patch.end, int):
            fail(f"invalid text patch range for {path}")
        if not isinstance(patch.expected_text, str) or not isinstance(patch.replacement, str):
            fail(f"invalid text patch for {path}")

    ordered_patches = sorted(patches, key=lambda patch: (patch.start, patch.end))
    previous_patch = None
    for patch in ordered_patches:
        if not 0 <= patch.start <= patch.end <= len(source_text):
            fail(f"invalid text patch range for {path}")
        if source_text[patch.start:patch.end] != patch.expected_text:
            fail(f"unexpected pre-change configuration state: {path}")
        if previous_patch is not None and (
            patch.start < previous_patch.end or patch.start == previous_patch.start
        ):
            fail(f"overlapping text patches for {path}")
        previous_patch = patch

    expected_text = source_text
    for patch in reversed(ordered_patches):
        expected_text = expected_text[:patch.start] + patch.replacement + expected_text[patch.end:]

    if (before_text is None and expected_text == "") or before_text == expected_text:
        _debug_log_change("configuration.apply_text_patches", path, before_text, before_text)
        return False
    after_text = _write_and_verify(path, before_text, expected_text)
    _debug_log_change("configuration.apply_text_patches", path, before_text, after_text)
    return True


def write_managed_file(path, content, *, expected_current=None, allow_missing=True):
    """Write an installer-managed file, preserving the original file style when present."""

    before_text = read_text(path, allow_missing=True)
    _validate_expected_current(path, before_text, expected_current, allow_missing)
    expected_text = _apply_existing_style(before_text, content)
    if before_text == expected_text:
        _debug_log_change("configuration.write_managed_file", path, before_text, before_text)
        return False
    after_text = _write_and_verify(path, before_text, expected_text)
    _debug_log_change("configuration.write_managed_file", path, before_text, after_text)
    return True


def ensure_uncommented_or_append(path, wanted_line, *, allow_missing=True):
    """Ensure exactly one target line exists, uncommenting it or appending it if allowed."""

    before_text = read_text(path, allow_missing=True)
    if before_text is None:
        if not allow_missing:
            fail(f"missing expected configuration file: {path}")
        expected_text = wanted_line
        after_text = _write_and_verify(path, before_text, expected_text)
        _debug_log_change("configuration.ensure_uncommented_or_append", path, None, after_text)
        return True

    lines = before_text.splitlines()
    commented_line = f"#{wanted_line}"
    matches = [i for i, current in enumerate(lines) if current == wanted_line or current == commented_line]

    if len(matches) > 1:
        fail(f"unexpected pre-change configuration state: {path}")

    if matches:
        lines[matches[0]] = wanted_line
    else:
        lines.append(wanted_line)

    expected_text = _render_lines(lines, _detect_newline(before_text), _has_trailing_newline(before_text))
    if before_text == expected_text:
        _debug_log_change("configuration.ensure_uncommented_or_append", path, before_text, before_text)
        return False
    after_text = _write_and_verify(path, before_text, expected_text)
    _debug_log_change("configuration.ensure_uncommented_or_append", path, before_text, after_text)
    return True


def ensure_shell_array_item(path, variable, item):
    """Ensure a shell array assignment contains one instance of an item."""

    before_text = read_text(path)
    lines = before_text.splitlines()
    pattern = re.compile(rf"^(\s*{re.escape(variable)}=\()([^)]*)(\)\s*)$")
    match_index = None
    match = None

    for i, current in enumerate(lines):
        current_match = pattern.fullmatch(current)
        if current_match is None:
            continue
        if match_index is not None:
            fail(f"unexpected pre-change configuration state: {path}")
        match_index = i
        match = current_match

    if match_index is None or match is None:
        fail(f"unexpected pre-change configuration state: {path}")

    prefix, body, suffix = match.groups()
    items = body.split()
    if items.count(item) > 1:
        fail(f"unexpected pre-change configuration state: {path}")
    if item in items:
        _debug_log_change("configuration.ensure_shell_array_item", path, before_text, before_text)
        return False

    separator = "" if body == "" or body.endswith((" ", "\t")) else " "
    lines[match_index] = f"{prefix}{body}{separator}{item}{suffix}"
    expected_text = _render_lines(lines, _detect_newline(before_text), _has_trailing_newline(before_text))
    after_text = _write_and_verify(path, before_text, expected_text)
    _debug_log_change("configuration.ensure_shell_array_item", path, before_text, after_text)
    return True


def ensure_line_after_last_prefix(path, prefix, line):
    """Ensure a line exists exactly once, immediately after the last matching prefix line."""

    before_text = read_text(path)
    lines = before_text.splitlines()
    matches = [i for i, current in enumerate(lines) if re.match(rf"^{re.escape(prefix)}\s", current)]
    line_matches = [i for i, current in enumerate(lines) if current == line]

    if not matches:
        fail(f"unexpected pre-change configuration state: {path}")
    if len(line_matches) > 1:
        fail(f"unexpected pre-change configuration state: {path}")

    target_index = matches[-1] + 1
    if line_matches:
        if line_matches[0] != target_index:
            fail(f"unexpected pre-change configuration state: {path}")
        _debug_log_change("configuration.ensure_line_after_last_prefix", path, before_text, before_text)
        return False

    lines.insert(target_index, line)

    expected_text = _render_lines(lines, _detect_newline(before_text), _has_trailing_newline(before_text))
    after_text = _write_and_verify(path, before_text, expected_text)
    _debug_log_change("configuration.ensure_line_after_last_prefix", path, before_text, after_text)
    return True
