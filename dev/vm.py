#!/usr/bin/env python3

import argparse
import base64
import copy
import json
import os
import re
import shutil
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path

DEFAULT_VM_NAME = "arch-installer-test"
LIBVIRT_URI = "qemu:///system"
DEFAULT_DISK_SIZE = "10G"
DEFAULT_MEMORY_MIB = "4096"
DEFAULT_VCPUS = "4"
DOWNLOADS_DIR = Path.home() / "Downloads"
STATE_DIR = Path("/tmp/opencode/arch-iso-vm")
REPO_ROOT = Path(__file__).resolve().parent.parent
ISO_PATTERN = "archlinux-*-x86_64.iso"
VM_NAME_PATTERN = re.compile(r"[A-Za-z0-9_.-]+")
VM_NAME_HELP = "libvirt domain name to manage"
ISO_HELP = "Arch ISO to attach instead of selecting the newest matching ISO"
FORCE_HELP = "force-stop the VM after graceful shutdown times out"


def info(message):
    """Print an informational message to stderr."""

    print(f"info: {message}", file=sys.stderr)


def fail(message, code=1):
    """Print an error message to stderr and exit."""

    print(f"error: {message}", file=sys.stderr)
    raise SystemExit(code)


def run(*cmd, input=None, stdout=None, stderr=None, timeout=None):
    """Run a host command and exit on failure."""

    try:
        proc = subprocess.run(cmd, input=input, text=True, stdout=stdout, stderr=stderr,
                              check=False, timeout=timeout)
    except OSError as exc:
        fail(str(exc))
    except subprocess.TimeoutExpired:
        fail(f"command timed out after {timeout}s: {' '.join(map(str, cmd))}")
    if proc.returncode != 0:
        raise SystemExit(proc.returncode)
    return proc


def virsh(*args, **kwargs):
    """Run a command against the system libvirt instance."""

    return run("virsh", "-c", LIBVIRT_URI, *args, **kwargs)


def domain_state(name):
    """Return the current libvirt power state string for a domain."""

    return virsh(
        "domstate", name, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=15
    ).stdout.strip()


def domain_xml(name):
    """Return the parsed domain XML for a libvirt domain."""

    proc = virsh("dumpxml", name, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30)
    return ET.fromstring(proc.stdout)


DEFAULT_ROOT_PASSWORD = "root"
DEFAULT_POST_USERNAME = "user"
DEFAULT_POST_USER_PASSWORD = "user"
SHARE_DIR = "/run/host-repo"
SHARE_TAG = "installer-dist"
CDROM_XPATH = "./devices/disk[@device='cdrom']"
SHARE_SETUP = (
    f"mkdir -p {SHARE_DIR} && "
    f"mount -t virtiofs {SHARE_TAG} {SHARE_DIR} && "
    f"mkdir -p {SHARE_DIR}/dev/logs"
)
INSTALL_LOG = f"{SHARE_DIR}/dev/logs/install.log"
INSTALL_LOG_PATH = REPO_ROOT / "dev/logs/install.log"
PRE_STAGE_LOG_SEPARATOR = "========== PRE-REBOOT STAGE =========="
POST_STAGE_LOG_SEPARATOR = "========== POST-REBOOT STAGE =========="
PRE_STAGE_MARKER = "vm.py: pre-reboot stage reached reboot"
POST_STAGE_MARKER = "vm.py: post-reboot stage reached reboot"
POST_REBOOT_FLAG = "/tmp/dev-bin/post-reboot"
PRE_STAGE_SHUTOFF_TIMEOUT = 3600
POST_STAGE_SHUTOFF_TIMEOUT = 3900
STATE_POLL_SECONDS = 5
GUEST_PRE_STAGE_ARGUMENT = "--guest-pre-stage"
GUEST_VM_PATH = f"{SHARE_DIR}/dev/vm.py"


def guest_run(*command, input=None, check=True):
    """Run a command from one of the guest-side vm.py entrypoints."""

    return subprocess.run(command, input=input, text=input is not None, check=check)


def guest_add_serial_console(path):
    """Add the serial console arguments to an installed systemd-boot entry."""

    content = path.read_text(encoding="utf-8")
    if "console=ttyS0,115200" in content:
        return
    lines = content.splitlines(keepends=True)
    for index, line in enumerate(lines):
        if not line.startswith("options "):
            continue
        newline = "\r\n" if line.endswith("\r\n") else "\n" if line.endswith("\n") else ""
        body = line.removesuffix(newline)
        lines[index] = f"{body} console=tty0 console=ttyS0,115200{newline}"
        path.write_text("".join(lines), encoding="utf-8")
        return


def guest_arch_chroot():
    """Intercept the pre-stage root password call, then delegate to arch-chroot."""

    if sys.argv[1:] == ["/mnt", "passwd"]:
        return guest_run(
            "/usr/bin/arch-chroot",
            "/mnt",
            "/usr/bin/chpasswd",
            input=f"root:{DEFAULT_ROOT_PASSWORD}\n",
            check=False,
        ).returncode
    os.execv("/usr/bin/arch-chroot", ["/usr/bin/arch-chroot", *sys.argv[1:]])


def guest_passwd():
    """Set the disposable user's password without requiring a terminal."""

    if sys.argv[1:] == ["--", DEFAULT_POST_USERNAME]:
        return guest_run(
            "/usr/bin/passwd",
            "--stdin",
            DEFAULT_POST_USERNAME,
            input=f"{DEFAULT_POST_USER_PASSWORD}\n",
            check=False,
        ).returncode
    os.execv("/usr/bin/passwd", ["/usr/bin/passwd", *sys.argv[1:]])


def guest_reboot():
    """Prepare the installed system for guest-agent control before rebooting."""

    if Path(POST_REBOOT_FLAG).exists():
        write_log_separator(INSTALL_LOG, POST_STAGE_MARKER)
        os.execv("/usr/bin/reboot", ["/usr/bin/reboot", *sys.argv[1:]])

    root = Path("/tmp/dev-root")
    boot = root / "boot"
    guest_run("/usr/bin/mount", "/dev/nvme0n1p2", str(root))
    try:
        guest_run("/usr/bin/mount", "/dev/nvme0n1p1", str(boot))
        try:
            guest_add_serial_console(boot / "loader" / "entries" / "arch.conf")
            guest_run(
                "/usr/bin/systemctl",
                "--root=/tmp/dev-root",
                "enable",
                "serial-getty@ttyS0.service",
            )
            for command in (
                ("pacman", "-S", "--noconfirm", "--needed", "--noprogressbar",
                 "qemu-guest-agent"),
                ("systemctl", "enable", "qemu-guest-agent"),
            ):
                guest_run("/usr/bin/arch-chroot", str(root), *command)
        finally:
            guest_run("/usr/bin/umount", str(boot))
    finally:
        guest_run("/usr/bin/umount", str(root))
    write_log_separator(INSTALL_LOG, PRE_STAGE_MARKER)
    os.execv("/usr/bin/reboot", ["/usr/bin/reboot", *sys.argv[1:]])


def guest_pre_stage():
    """Run the pre-reboot stage from the mounted repository share."""

    share_dir = Path(SHARE_DIR)
    dev_bin = Path("/tmp/dev-bin")
    dev_root = Path("/tmp/dev-root")
    dev_bin.mkdir(parents=True, exist_ok=True)
    (dev_bin / "post-reboot").unlink(missing_ok=True)
    (dev_root / "boot").mkdir(parents=True, exist_ok=True)
    for name in ("arch-chroot", "reboot"):
        wrapper = dev_bin / name
        wrapper.unlink(missing_ok=True)
        wrapper.symlink_to(GUEST_VM_PATH)

    environment = os.environ.copy()
    environment["PATH"] = f"{dev_bin}:{environment.get('PATH', '')}"
    log_path = share_dir / "dev" / "logs" / "install.log"
    write_log_separator(log_path, PRE_STAGE_LOG_SEPARATOR, append=False)
    with log_path.open("a", encoding="utf-8") as log:
        subprocess.run(
            [
                "/usr/bin/python", str(share_dir / "dist" / "archlinux-installer.pyz"),
                "--stage", "pre-reboot", "--log-level", "debug",
            ],
            env=environment,
            stdout=log,
            stderr=subprocess.STDOUT,
            check=True,
        )


def validate_vm_name(name):
    """Validate a VM name before using it in a managed artifact path."""

    if not VM_NAME_PATTERN.fullmatch(name):
        fail(f"invalid VM name: {name!r}; use only letters, numbers, '.', '_' or '-'")
    return name


def select_iso(path=None):
    """Return an explicit Arch ISO or the newest matching ISO from Downloads."""

    if path is not None:
        iso_path = path.expanduser().resolve()
    else:
        candidates = sorted(DOWNLOADS_DIR.glob(ISO_PATTERN), key=lambda candidate: candidate.name)
        if not candidates:
            fail(f"no {ISO_PATTERN!r} found in {DOWNLOADS_DIR}")
        iso_path = candidates[-1].resolve()
        info(f"selected Arch ISO: {iso_path}")
    if not iso_path.is_file():
        fail(f"Arch ISO does not exist or is not a regular file: {iso_path}")
    return iso_path


def disk_path(name):
    """Return the managed qcow2 path for a VM name."""

    validate_vm_name(name)
    return STATE_DIR / f"{name}-nvme.qcow2"


def domain_exists(name):
    """Return whether a persistent or transient libvirt domain has the given name."""

    proc = virsh("list", "--all", "--name", stdout=subprocess.PIPE)
    return name in {line.strip() for line in proc.stdout.splitlines() if line.strip()}


def validate_host(iso_path):
    """Validate host dependencies needed to recreate the test VM."""

    for command in ("virt-install", "qemu-img"):
        if shutil.which(command) is None:
            fail(f"required host command is unavailable: {command}")
    if not REPO_ROOT.is_dir():
        fail(f"repository root does not exist: {REPO_ROOT}")
    if shutil.which("virtiofsd") is None and not Path("/usr/lib/virtiofsd").is_file():
        fail("virtiofsd is unavailable; the VM cannot provide the installer-dist share")
    network_info = virsh("net-info", "default", stdout=subprocess.PIPE).stdout
    active_value = next(
        (
            line.split(":", 1)[1].strip()
            for line in network_info.splitlines()
            if line.strip().startswith("Active:")
        ),
        "",
    )
    if active_value != "yes":
        fail("libvirt network 'default' must be active before recreating the test VM")
    info(f"using repository share source: {REPO_ROOT}")
    info(f"using Arch ISO: {iso_path}")


def wait_for_shutdown(name, timeout):
    """Wait for a domain to reach the shut-off state."""

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if domain_state(name) == "shut off":
            return True
        time.sleep(2)
    return domain_state(name) == "shut off"


def shutdown_test_vm(name, *, force=False, timeout=60):
    """Gracefully shut down a running VM, optionally forcing it after a timeout."""

    if not domain_exists(name):
        info(f"domain does not exist: {name}")
        return
    state = domain_state(name)
    if state == "shut off":
        info(f"domain is already shut off: {name}")
        return
    if state != "running":
        fail(f"unsupported domain state for shutdown: {name} ({state})")

    virsh("shutdown", name)
    if wait_for_shutdown(name, timeout):
        info(f"shut down domain: {name}")
        return
    if not force:
        fail(f"domain did not shut down within {timeout}s: {name}; rerun with --force")
    virsh("destroy", name)
    if not wait_for_shutdown(name, 30):
        fail(f"domain remained running after forced shutdown: {name}")
    info(f"force-stopped domain: {name}")


def remove_test_vm(name, *, force=False):
    """Remove a VM definition, its NVRAM, and its managed qcow2 disk."""

    target_disk = disk_path(name)
    shutdown_test_vm(name, force=force)
    if domain_exists(name):
        virsh("undefine", name, "--nvram")
        info(f"removed domain definition: {name}")

    if target_disk.is_symlink():
        fail(f"refusing to remove symlink at managed disk path: {target_disk}")
    if target_disk.exists():
        if not target_disk.is_file():
            fail(f"refusing to remove non-file at managed disk path: {target_disk}")
        target_disk.unlink()
        info(f"removed managed disk: {target_disk}")
    else:
        info(f"managed disk does not exist: {target_disk}")


def create_disk(path, size):
    """Create a new managed qcow2 disk image."""

    STATE_DIR.mkdir(parents=True, exist_ok=True)
    if path.is_symlink():
        fail(f"refusing to use symlink at managed disk path: {path}")
    if path.exists():
        fail(f"managed disk already exists: {path}")
    run("qemu-img", "create", "-f", "qcow2", str(path), size)


def create_domain(name, iso_path, target_disk):
    """Define a fresh persistent libvirt domain for installer testing."""

    run(
        "virt-install", "--connect", LIBVIRT_URI, "--name", name,
        "--memory", DEFAULT_MEMORY_MIB, "--vcpus", DEFAULT_VCPUS, "--cpu", "host-model",
        "--machine", "q35", "--osinfo", "detect=on,name=archlinux",
        "--boot", "uefi,bootmenu.enable=on",
        "--disk", f"path={target_disk},bus=nvme,serial=archtest0,format=qcow2,boot.order=1",
        "--disk", f"path={iso_path},device=cdrom,bus=sata,readonly=on,boot.order=2",
        "--network", "network=default,model=virtio",
        "--filesystem", f"source={REPO_ROOT},target=installer-dist,driver.type=virtiofs,"
        "accessmode=passthrough",
        "--memorybacking", "source.type=memfd,access.mode=shared",
        "--channel", "unix,target.type=virtio,target.name=org.qemu.guest_agent.0",
        "--serial", "pty", "--console", "pty,target.type=serial",
        "--graphics", "spice,listen=127.0.0.1", "--video", "virtio", "--sound", "ich9",
        "--audio", "id=1,type=spice", "--controller", "usb,model=qemu-xhci",
        "--input", "tablet,bus=usb", "--rng", "/dev/urandom",
        "--memballoon", "model=virtio", "--noautoconsole", "--noreboot", "--import",
    )


def has_disk(root, device, expected_path, required_bus=None):
    """Return whether a file-backed disk matches the expected path and bus."""

    expected = str(expected_path.resolve())
    for disk in root.findall("./devices/disk"):
        if disk.get("device") != device:
            continue
        source = disk.find("source")
        target = disk.find("target")
        if source is None or source.get("file") != expected:
            continue
        if required_bus is not None and (target is None or target.get("bus") != required_bus):
            continue
        return True
    return False


def validate_domain(name, iso_path, target_disk):
    """Validate that the recreated domain contains the complete harness contract."""

    root = domain_xml(name)
    os_node = root.find("./os")
    if os_node is None or os_node.find("loader") is None or os_node.find("nvram") is None:
        fail("recreated VM is missing UEFI loader or per-domain NVRAM")
    if not has_disk(root, "disk", target_disk, required_bus="nvme"):
        fail("recreated VM is missing its file-backed NVMe target disk")
    if not has_disk(root, "cdrom", iso_path):
        fail("recreated VM is missing the selected Arch ISO CD-ROM")

    filesystem = root.find("./devices/filesystem")
    filesystem_source = filesystem.find("source") if filesystem is not None else None
    filesystem_target = filesystem.find("target") if filesystem is not None else None
    if (
        filesystem is None
        or filesystem.find("driver") is None
        or filesystem.find("driver").get("type") != "virtiofs"
        or filesystem_source is None
        or filesystem_source.get("dir") != str(REPO_ROOT)
        or filesystem_target is None
        or filesystem_target.get("dir") != "installer-dist"
    ):
        fail("recreated VM is missing the installer-dist virtiofs share")

    agent_channel = root.find("./devices/channel/target[@name='org.qemu.guest_agent.0']")
    if agent_channel is None:
        fail("recreated VM is missing the QEMU guest-agent channel")
    if root.find("./devices/interface/source[@network='default']") is None:
        fail("recreated VM is missing its default libvirt network interface")
    if root.find("./devices/serial") is None or root.find("./devices/console") is None:
        fail("recreated VM is missing serial diagnostics devices")
    if root.find("./devices/graphics[@type='spice']") is None:
        fail("recreated VM is missing SPICE graphics")
    if root.find("./devices/video/model[@type='virtio']") is None:
        fail("recreated VM is missing a virtio video device")
    info(f"validated recreated VM: {name}")


def create_test_vm_from_iso(name, size, selected_iso):
    """Create the complete disposable VM from a validated Arch ISO."""

    target_disk = disk_path(name)
    if domain_exists(name):
        fail(f"domain already exists: {name}; use the recreate action instead")
    create_disk(target_disk, size)
    create_domain(name, selected_iso, target_disk)
    validate_domain(name, selected_iso, target_disk)
    info(f"created disposable VM {name}: disk={target_disk}, size={size}")


def create_test_vm(name, size, iso_path=None):
    """Select an Arch ISO and create the complete disposable VM."""

    selected_iso = select_iso(iso_path)
    validate_host(selected_iso)
    create_test_vm_from_iso(name, size, selected_iso)


def recreate_test_vm(name, size, iso_path=None, *, force=False):
    """Remove and recreate the complete disposable VM."""

    selected_iso = select_iso(iso_path)
    validate_host(selected_iso)
    remove_test_vm(name, force=force)
    create_test_vm_from_iso(name, size, selected_iso)


def parse_args(argv):
    """Parse command-line arguments for the VM harness."""

    parser = argparse.ArgumentParser(description="Manage and drive the Arch Linux installer test VM.")
    parser.add_argument("--name", default=DEFAULT_VM_NAME, help=VM_NAME_HELP)
    subparsers = parser.add_subparsers(dest="action", required=True)

    def add_action(action, help_text, *, size_help=None, iso=False, force=False):
        action_parser = subparsers.add_parser(action, help=help_text)
        action_parser.add_argument("--name", default=argparse.SUPPRESS, help=VM_NAME_HELP)

        if size_help is not None:
            action_parser.add_argument("--size", default=DEFAULT_DISK_SIZE, help=size_help)
        if iso:
            action_parser.add_argument("--iso", type=Path, help=ISO_HELP)
        if force:
            action_parser.add_argument("--force", action="store_true", help=FORCE_HELP)

    for action, help_text, size_help, iso, force in (
        ("install", "recreate the VM and run both installer stages",
         "fresh qcow2 size for the install", True, True),
        ("create", "create a disposable test VM", "new qcow2 virtual size", True, False),
        ("shutdown", "shut down the test VM", None, False, True),
        ("remove", "remove the test VM and managed disk", None, False, True),
        ("recreate", "remove and create the test VM", "new qcow2 virtual size", True, True),
    ):
        add_action(action, help_text, size_help=size_help, iso=iso, force=force)

    return parser.parse_args(argv)


def redefine_domain(root):
    """Redefine a libvirt domain from an XML tree using stdin."""

    ET.indent(root)
    virsh("define", "/dev/stdin", input=ET.tostring(root, encoding="unicode"))


def cdrom_target_dev(root):
    """Return the libvirt target device name for the CD-ROM."""

    for disk in root.findall(CDROM_XPATH):
        if (target := disk.find("target")) is not None and (dev := target.get("dev")):
            return dev
    fail("no CD-ROM target device found in domain XML")


def set_live_boot(root):
    """Configure persistent XML so the next boot uses the live ISO."""

    set_reboot_policy(root, "destroy")
    set_boot_order(root, disk_order="2", cdrom_order="1")


def set_installed_boot(root):
    """Configure persistent XML so the next boot prefers the installed disk."""

    os_node = root.find("./os")
    if os_node is None:
        fail("domain XML missing <os>")
    for tag in ("kernel", "initrd", "cmdline"):
        node = os_node.find(tag)
        if node is not None:
            os_node.remove(node)
    set_reboot_policy(root, "restart")
    set_boot_order(root, disk_order="1", cdrom_order="2")


def set_reboot_policy(root, policy):
    """Set the persistent reboot policy for a domain."""

    on_reboot = root.find("./on_reboot")
    if on_reboot is None:
        on_reboot = ET.SubElement(root, "on_reboot")
    on_reboot.text = policy


def set_boot_order(root, *, disk_order, cdrom_order):
    """Set boot order values for the main disk and ISO device."""

    for disk in root.findall("./devices/disk"):
        boot = disk.find("boot")
        if boot is None:
            boot = ET.SubElement(disk, "boot")
        if disk.get("device") == "disk":
            boot.set("order", disk_order)
        elif disk.get("device") == "cdrom":
            boot.set("order", cdrom_order)


def agent_command(name, payload):
    """Run a QEMU guest agent command and parse its JSON response."""

    proc = virsh(
        "qemu-agent-command", name, json.dumps(payload), stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, timeout=15,
    )
    response = json.loads(proc.stdout)
    if "error" in response:
        raise RuntimeError(response["error"].get("desc", "guest-agent command failed"))
    return response


def guest_capture_shell(name, command, timeout):
    """Run a shell command via guest agent and return captured stdout text."""

    pid = guest_exec(name, command, capture_output=True)
    status = wait_for_guest_exit(name, pid, timeout, interval=0.5)
    if status is None:
        fail(f"timed out waiting for guest command output: {command}")
    if status.get("exitcode") != 0:
        fail(f"guest command failed (exit code {status.get('exitcode', 'unknown')}): {command}")
    out_data = status.get("out-data", "")
    return base64.b64decode(out_data).decode("utf-8", errors="replace") if out_data else ""


def guest_booted_archiso(name):
    """Return whether the currently running guest is booted into Arch ISO live mode."""

    cmdline = guest_capture_shell(name, "cat /proc/cmdline", timeout=30)
    return "archisobasedir=" in cmdline or "archisosearchuuid=" in cmdline


def wait_for_agent(name, timeout):
    """Wait for the QEMU guest agent to become available."""

    started_at = time.monotonic()
    next_report_at = started_at + 30
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            agent_command(name, {"execute": "guest-ping"})
            return
        except (json.JSONDecodeError, RuntimeError, SystemExit):
            now = time.monotonic()
            if now >= next_report_at:
                elapsed = int(now - started_at)
                info(f"still waiting for guest agent ({elapsed}s elapsed)")
                next_report_at = now + 30
            time.sleep(2)
    fail(f"guest agent did not become ready for {name}")


def guest_exec(name, command, *, capture_output=False):
    """Start a shell command inside the guest through the QEMU guest agent."""

    payload_arguments = {
        "path": "/bin/sh",
        "arg": ["-lc", command],
        "capture-output": capture_output,
    }
    response = agent_command(name, {"execute": "guest-exec", "arguments": payload_arguments})
    return response["return"]["pid"]


def guest_exec_status(name, pid):
    """Return the execution status for a guest-exec process id."""

    response = agent_command(name, {"execute": "guest-exec-status", "arguments": {"pid": pid}})
    return response["return"]


def write_log_separator(path, separator, *, append=True):
    """Write a stage separator to a host-visible VM log."""

    mode = "a" if append else "w"
    with Path(path).open(mode, encoding="utf-8") as log:
        log.write(f"{separator}\n")


def log_has_stage_marker(log_path, separator, marker):
    """Return whether a stage completion marker appears after its log separator."""

    if not log_path.is_file():
        return False
    content = log_path.read_text(encoding="utf-8")
    separator_index = content.rfind(separator)
    return separator_index >= 0 and marker in content[separator_index + len(separator) :]


def wait_for_guest_exit(name, pid, timeout, *, interval):
    """Wait for a guest-agent process to exit and return its status if it does."""

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        status = guest_exec_status(name, pid)
        if status.get("exited"):
            return status
        time.sleep(interval)
    return None


def start_pre_via_agent(name):
    """Mount the share and launch the pre stage inside the live ISO via guest agent."""

    command = f"{SHARE_SETUP} && /usr/bin/python {GUEST_VM_PATH} {GUEST_PRE_STAGE_ARGUMENT}"
    return guest_exec(name, command)


def wait_for_stage_shutdown(name, pid, stage, log_path, separator, marker, timeout):
    """Wait for a stage to complete its reboot and power off the VM."""

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        state = domain_state(name)
        if state == "shut off":
            if not log_has_stage_marker(log_path, separator, marker):
                fail(f"{stage} stage stopped without reaching reboot; review {log_path}")
            info(f"{stage} stage completed and shut down the VM")
            return
        if state != "running":
            fail(f"{stage} stage left the VM in unsupported state: {state}")
        try:
            status = guest_exec_status(name, pid)
        except (json.JSONDecodeError, KeyError, RuntimeError, SystemExit):
            status = None
        if status and status.get("exited"):
            code = status.get("exitcode", "unknown")
            if code != 0:
                fail(f"{stage} stage failed with exit code {code}; review {log_path}")
            if not log_has_stage_marker(log_path, separator, marker):
                fail(f"{stage} stage exited before reboot; review {log_path}")
        time.sleep(STATE_POLL_SECONDS)
    fail(f"{stage} stage did not shut down the VM within {timeout}s; review {log_path}")


def run_stage(name, starter, stage, separator, marker, timeout):
    """Launch an installer stage and wait for its intercepted reboot."""

    wait_for_stage_shutdown(
        name, starter(name), stage, INSTALL_LOG_PATH, separator, marker, timeout
    )


def start_installed(name):
    """Start the installed system and stop it after its next reboot."""

    current = domain_xml(name)
    active = copy.deepcopy(current)
    set_installed_boot(active)
    set_reboot_policy(active, "destroy")
    redefine_domain(active)
    virsh("start", name)
    persistent = copy.deepcopy(current)
    set_installed_boot(persistent)
    redefine_domain(persistent)


def wait_for_installed(name):
    """Boot the installed system and return its boot ID."""

    wait_for_agent(name, 300)
    if guest_booted_archiso(name):
        info("guest booted the Arch ISO; ejecting it and restarting the installed system")
        current = domain_xml(name)
        virsh("change-media", name, cdrom_target_dev(current), "--eject", "--config")
        virsh("destroy", name)
        start_installed(name)
        wait_for_agent(name, 300)
    if guest_booted_archiso(name):
        fail("guest still booted the Arch ISO after restart; review the VM definition")
    return guest_capture_shell(name, "cat /proc/sys/kernel/random/boot_id", timeout=30).strip()


def start_post_via_agent(name):
    """Mount the share and launch the post-reboot stage through the guest agent."""

    command = (
        f"{SHARE_SETUP} && mkdir -p /tmp/dev-bin && "
        f"ln -sf {GUEST_VM_PATH} /tmp/dev-bin/reboot && "
        f"ln -sf {GUEST_VM_PATH} /tmp/dev-bin/passwd && "
        f"touch {POST_REBOOT_FLAG} && printf '%s\\n' {POST_STAGE_LOG_SEPARATOR!r} "
        f">> {INSTALL_LOG} && "
        "umask 022 && "
        f"PATH=/tmp/dev-bin:$PATH exec /usr/bin/python /root/archlinux-installer.pyz "
        f"--stage post-reboot --username {DEFAULT_POST_USERNAME} --log-level debug "
        f">> {INSTALL_LOG} 2>&1"
    )
    return guest_exec(name, command)


def verify_installed(name, previous_boot_id):
    """Verify the final boot, guest agent, mounts, services, user, and DNS."""

    boot_id = guest_capture_shell(name, "cat /proc/sys/kernel/random/boot_id", timeout=30).strip()
    if not boot_id or boot_id == previous_boot_id:
        fail("installed system did not complete a new final boot")
    if guest_booted_archiso(name):
        fail("final boot is still the Arch ISO")
    checks = (
        "test \"$(cat /etc/hostname)\" = arch", "test \"$(findmnt -n -o FSTYPE /)\" = btrfs",
        "test \"$(findmnt -n -o FSTYPE /boot)\" = vfat", "id user >/dev/null",
        "id -nG user | tr ' ' '\\n' | grep -qx wheel",
        "systemctl is-active --quiet qemu-guest-agent NetworkManager systemd-resolved",
        "systemctl is-enabled --quiet tuned tuned-ppd bluetooth cosmic-greeter",
        "test -b /dev/zram0",
        "getent hosts archlinux.org >/dev/null",
    )
    guest_capture_shell(name, " && ".join(checks), timeout=60)
    info(f"installed system is healthy; final boot id={boot_id}")


def run_install(name, disk_size, iso_path=None, *, force=False):
    """Recreate the VM and run both installer stages to a healthy final boot."""

    artifact = REPO_ROOT / "dist/archlinux-installer.pyz"
    if not artifact.is_file():
        fail(f"built installer is missing: {artifact}; build it before running install")
    if INSTALL_LOG_PATH.is_symlink():
        fail(f"refusing to overwrite symlinked VM log: {INSTALL_LOG_PATH}")
    INSTALL_LOG_PATH.unlink(missing_ok=True)

    recreate_test_vm(name, disk_size, iso_path, force=force)
    current = domain_xml(name)
    live = copy.deepcopy(current)
    set_live_boot(live)
    redefine_domain(live)
    virsh("start", name)
    installed = copy.deepcopy(current)
    set_installed_boot(installed)
    redefine_domain(installed)

    wait_for_agent(name, 300)
    if not guest_booted_archiso(name):
        fail("VM did not boot the Arch ISO; review the VM definition")
    run_stage(name, start_pre_via_agent, "pre-reboot", PRE_STAGE_LOG_SEPARATOR,
              PRE_STAGE_MARKER, PRE_STAGE_SHUTOFF_TIMEOUT)

    start_installed(name)
    first_boot_id = wait_for_installed(name)
    run_stage(name, start_post_via_agent, "post-reboot", POST_STAGE_LOG_SEPARATOR,
              POST_STAGE_MARKER, POST_STAGE_SHUTOFF_TIMEOUT)
    virsh("start", name)
    wait_for_agent(name, 300)
    verify_installed(name, first_boot_id)
    info(
        f"install completed; credentials root={DEFAULT_ROOT_PASSWORD!r}, "
        f"user={DEFAULT_POST_USERNAME!r}/{DEFAULT_POST_USER_PASSWORD!r}; "
        "log is dev/logs/install.log"
    )


def main(argv=None):
    """Dispatch the host-side VM harness."""

    entrypoint = Path(sys.argv[0]).name
    if entrypoint == "arch-chroot":
        return guest_arch_chroot()
    if entrypoint == "passwd":
        return guest_passwd()
    if entrypoint == "reboot":
        return guest_reboot()

    argv = sys.argv[1:] if argv is None else argv
    if argv == [GUEST_PRE_STAGE_ARGUMENT]:
        return guest_pre_stage()

    args = parse_args(argv)
    if args.action == "install":
        run_install(args.name, args.size, args.iso, force=args.force)
    elif args.action == "create":
        create_test_vm(args.name, args.size, args.iso)
    elif args.action == "shutdown":
        shutdown_test_vm(args.name, force=args.force)
    elif args.action == "remove":
        remove_test_vm(args.name, force=args.force)
    else:
        recreate_test_vm(args.name, args.size, args.iso, force=args.force)


if __name__ == "__main__":
    raise SystemExit(main())
