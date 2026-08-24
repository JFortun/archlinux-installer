# Development VM harness

`vm.py` creates a disposable libvirt VM and drives a complete installer validation from the host. The installer runs only inside the guest, where its target disk is exposed as `/dev/nvme0n1`.

Use this harness only for disposable test machines. `install`, `recreate`, and `remove` can delete the libvirt domain, its NVRAM, and the managed disk for the selected name. Do not use a name that belongs to an unrelated or non-disposable VM.

## Quick start

From the repository root, build the installer zipapp and run the full validation:

```sh
uv run --with-editable . python -m archlinux_installer.build
python3 dev/vm.py install
```

The harness selects an Arch ISO, recreates the default test VM, runs both installer stages, performs final health checks, and leaves the installed VM running for inspection.

The disposable credentials after a successful run are:

| Account | Password |
| ------- | -------- |
| `root`  | `root`   |
| `user`  | `user`   |

These credentials are supplied by the harness for the test guest only. They do not change the installer's packaged resources or production defaults.

## Requirements

Run the harness from a repository checkout on a host that can access the system libvirt connection, `qemu:///system`.

`install`, `create`, and `recreate` require:

- `virsh` with access to `qemu:///system`
- `virt-install`
- `qemu-img`
- `virtiofsd`
- an active libvirt `default` network
- an Arch ISO named `archlinux-*-x86_64.iso` in `~/Downloads`, or an explicit `--iso` path

The harness selects the lexically newest matching ISO in `~/Downloads`. It rejects an explicit ISO path unless it is a regular file.

`install` additionally requires the built artifact at `dist/archlinux-installer.pyz`. Build it with the command in [Quick Start](#quick-start) whenever the installer source or packaged resources change.

## Full validation run

`python3 dev/vm.py install` is the end-to-end workflow. It always recreates the selected VM before running the installer.

The run proceeds as follows:

1. Removes the previous harness VM and managed disk for the selected name, then creates a fresh UEFI VM that boots the Arch ISO.
2. Mounts the repository root inside the live guest at `/run/host-repo` through virtiofs.
3. Runs the pre-reboot installer stage from `/run/host-repo/dist/archlinux-installer.pyz` and captures its debug output.
4. Intercepts the stage reboot, adds serial-console access, and installs and enables `qemu-guest-agent` in the disposable target so the host can continue automation.
5. Boots the installed system, runs the post-reboot stage for the disposable `user` account, and captures its debug output.
6. Waits for the final reboot and verifies the installed system through the guest agent.

The final verification requires the expected hostname, Btrfs root filesystem, VFAT boot filesystem, `user` in the `wheel` group, active `qemu-guest-agent`, NetworkManager, and systemd-resolved, enabled desktop-related services, `/dev/zram0`, and working DNS for `archlinux.org`.

The pre-reboot stage has a 60-minute shutdown timeout; the post-reboot stage has a 65-minute timeout. Guest-agent readiness is allowed up to five minutes at each boot boundary.

### Harness-specific guest changes

The harness deliberately changes only the disposable test guest to make unattended validation possible:

- It supplies the `root` and `user` passwords shown above.
- Before the first reboot, it installs and enables `qemu-guest-agent`.
- It adds `console=tty0 console=ttyS0,115200` to the installed boot entry and enables `serial-getty@ttyS0.service`.
- It temporarily wraps `arch-chroot`, `passwd`, and `reboot` while each installer stage runs so that the host can provide credentials and observe reboot boundaries.

These changes are part of the VM harness, not the installer configuration under test.

## VM configuration

| Setting            | Default behavior                                                                                    |
| ------------------ | --------------------------------------------------------------------------------------------------- |
| Domain             | `arch-installer-test` on `qemu:///system`                                                           |
| Machine            | Q35 with UEFI and fresh per-domain NVRAM                                                            |
| Resources          | 4 vCPUs and 4096 MiB memory                                                                         |
| Target disk        | 10 GiB qcow2 disk at `/tmp/opencode/arch-iso-vm/<name>-nvme.qcow2`                                  |
| Guest disk         | NVMe disk exposed as `/dev/nvme0n1`                                                                 |
| Installation media | Selected Arch ISO attached as a read-only SATA CD-ROM                                               |
| Repository share   | Repository root exported as virtiofs tag `installer-dist`, mounted in the guest at `/run/host-repo` |
| Network            | Virtio interface on libvirt's `default` network                                                     |
| Automation         | QEMU guest-agent channel and serial console                                                         |
| Manual inspection  | SPICE graphics and a virtio video device                                                            |

The managed qcow2 disk is named from the VM name. VM names may contain only letters, numbers, periods, underscores, and hyphens.

## Customize a run

Use a different VM name, disk size, or ISO when starting a fresh VM:

```sh
python3 dev/vm.py install \
  --name arch-installer-lab \
  --size 20G \
  --iso ~/Downloads/archlinux-2026.08.01-x86_64.iso
```

| Option        | Available actions                           | Purpose                                                       |
| ------------- | ------------------------------------------- | ------------------------------------------------------------- |
| `--name NAME` | All actions                                 | Selects the libvirt domain and managed disk name.             |
| `--size SIZE` | `install`, `create`, `recreate`             | Sets the fresh qcow2 virtual size.                            |
| `--iso ISO`   | `install`, `create`, `recreate`             | Uses this Arch ISO instead of automatic selection.            |
| `--force`     | `install`, `shutdown`, `remove`, `recreate` | Allows an emergency power-off if graceful shutdown times out. |

For `install` and `recreate`, `--force` applies while removing the previous VM. It does not make the installer stages themselves forceful. Use it only to recover a VM that cannot shut down normally.

## Manage the VM

These lifecycle actions do not run installer stages unless noted otherwise:

| Command                      | Effect                                                                                                                                    |
| ---------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------- |
| `python3 dev/vm.py install`  | Recreates the VM and runs both installer stages to final verification.                                                                    |
| `python3 dev/vm.py create`   | Creates and validates a fresh VM definition and disk, but does not boot it or run the installer. Refuses to overwrite an existing domain. |
| `python3 dev/vm.py recreate` | Removes and creates a fresh VM definition and disk, but does not boot it or run the installer.                                            |
| `python3 dev/vm.py shutdown` | Requests a graceful shutdown and retains the domain and disk.                                                                             |
| `python3 dev/vm.py remove`   | Shuts down, undefines the domain and NVRAM, and deletes the managed qcow2 disk.                                                           |

For example, remove a stalled default test VM after the graceful timeout:

```sh
python3 dev/vm.py remove --force
```

`remove` and `recreate` operate on the named libvirt domain. Confirm the name before using them; the harness cannot determine whether an existing domain with that name was created for another purpose.

## Logs and inspection

The full validation overwrites and then writes its combined host-visible log to:

```text
dev/logs/install.log
```

The log contains debug output from both installer stages, separated by:

```text
========== PRE-REBOOT STAGE ==========
========== POST-REBOOT STAGE ==========
```

Follow the log while a run is active:

```sh
tail -f dev/logs/install.log
```

Check the domain state or attach to its serial console with `virsh`:

```sh
virsh -c qemu:///system domstate arch-installer-test
virsh -c qemu:///system console arch-installer-test
```

Use `Ctrl+]` to leave the `virsh console`. The VM also has SPICE graphics and a virtio video device for inspection through your usual libvirt graphical tooling.

## Troubleshooting and cleanup

When a run fails, read `dev/logs/install.log` first. The harness reports failures such as a missing build artifact, missing ISO, unavailable host command, inactive `default` network, missing guest agent, an unexpected boot source, or a stage timeout.

| Failure                               | Action                                                                                                     |
| ------------------------------------- | ---------------------------------------------------------------------------------------------------------- |
| Built installer is missing            | Rebuild `dist/archlinux-installer.pyz` before running `install`.                                           |
| No matching ISO is found              | Place a matching ISO in `~/Downloads` or pass `--iso`.                                                     |
| Required host tool is unavailable     | Install or expose `virt-install`, `qemu-img`, or `virtiofsd` on the host.                                  |
| Libvirt `default` network is inactive | Activate the network before creating or recreating the VM.                                                 |
| Guest agent or stage times out        | Review the log, inspect the serial console or graphics, then remove and retry the disposable VM if needed. |

To remove all harness-managed resources for a named VM, run:

```sh
python3 dev/vm.py remove --name arch-installer-test
```

Add `--force` only if its graceful shutdown cannot complete.

For installer behavior and contribution requirements, see the repository [README](../README.md) and [contributing guidelines](../CONTRIBUTING.md).
