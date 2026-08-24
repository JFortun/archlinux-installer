import os

from archlinux_installer.common import (
    chroot,
    info,
    read_resource_lines,
    read_resource_text,
    require_zipapp,
    run,
)
from archlinux_installer.configuration import (
    ensure_shell_array_item,
    ensure_uncommented_or_append,
    write_managed_file,
)


def pre_reboot(script_name, script_dir):
    """Run the pre-reboot installation stage from the live environment."""

    script_path = os.path.join(script_dir, script_name)
    info("loading pre-reboot resources", scope="pre_reboot.pre_reboot")
    sfdisk = read_resource_text("pre_reboot/sfdisk")
    hosts = read_resource_text("pre_reboot/hosts")
    loader = read_resource_text("pre_reboot/loader.conf")
    entry = read_resource_text("pre_reboot/arch.conf")
    packages = read_resource_lines("pre_reboot/packages")

    info("validating zipapp execution", scope="pre_reboot.pre_reboot")
    require_zipapp(script_path)
    info("syncing clock", scope="pre_reboot.pre_reboot")
    run("timedatectl")

    info("partitioning target disk (/dev/nvme0n1)", scope="pre_reboot.pre_reboot")
    run("sfdisk", "/dev/nvme0n1", input=sfdisk)
    info("creating filesystems", scope="pre_reboot.pre_reboot")
    run("mkfs.fat", "-F", "32", "-n", "BOOT", "/dev/nvme0n1p1")
    run("mkfs.btrfs", "-L", "ROOT", "/dev/nvme0n1p2")

    info("mounting target filesystems at /mnt", scope="pre_reboot.pre_reboot")
    run("mount", "-o", "defaults,noatime,compress=zstd,discard=async", "/dev/nvme0n1p2", "/mnt")
    run("mount", "--mkdir", "/dev/nvme0n1p1", "/mnt/boot")
    run("install", "-d", "/mnt/proc")

    info("bootstrapping base system (pacstrap)", scope="pre_reboot.pre_reboot")
    # pacstrap -K initializes a fresh target keyring and spawns gpg-agent against /mnt/etc/pacman.d/gnupg. Without PID isolation that agent survives on the live host and keeps /mnt busy, causing the final umount to fail. Running pacstrap in its own PID namespace ensures any leaked helper processes die with pacstrap itself. See: https://gitlab.archlinux.org/archlinux/arch-install-scripts/-/issues/56
    run("unshare", "--fork", "--pid", "--kill-child", "--mount-proc=/mnt/proc", "pacstrap", "-K", "/mnt", *packages)

    info("writing fstab and copying installer", scope="pre_reboot.pre_reboot")
    run("genfstab", "-L", "/mnt", append="/mnt/etc/fstab")
    run("install", "-Dm755", script_path, f"/mnt/root/{script_name}")

    info("configuring installed system", scope="pre_reboot.pre_reboot")
    run("ln", "-sf", "/usr/share/zoneinfo/Europe/Madrid", "/mnt/etc/localtime")
    chroot("hwclock", "--systohc")
    chroot("systemctl", "enable", "systemd-timesyncd")
    ensure_uncommented_or_append("/mnt/etc/locale.gen", "en_US.UTF-8 UTF-8")
    chroot("locale-gen")
    write_managed_file("/mnt/etc/locale.conf", "LANG=en_US.UTF-8\n")
    write_managed_file("/mnt/etc/hostname", "arch\n")
    write_managed_file("/mnt/etc/hosts", hosts)
    ensure_shell_array_item("/mnt/etc/mkinitcpio.conf", "MODULES", "amdgpu")
    chroot("mkinitcpio", "-P")

    info("setting passwords and bootloader", scope="pre_reboot.pre_reboot")
    chroot("passwd")
    chroot("bootctl", "install")
    run("install", "-d", "/mnt/boot/loader/entries")
    write_managed_file("/mnt/boot/loader/loader.conf", loader)
    write_managed_file("/mnt/boot/loader/entries/arch.conf", entry)

    info("unmounting and rebooting", scope="pre_reboot.pre_reboot")
    run("umount", "-R", "/mnt")
    run("reboot")
