# AGENTS.md

## Purpose and layout

This is an opinionated, two-stage Arch Linux installer. It builds a self-contained zipapp, runs its `pre-reboot` stage from an Arch live ISO, copies that artifact into the target, and completes configuration with its `post-reboot` stage.

- [`src/archlinux_installer/main.py`](src/archlinux_installer/main.py) dispatches installer stages.
- [`pre_reboot.py`](src/archlinux_installer/pre_reboot.py) provisions the target system; [`post_reboot.py`](src/archlinux_installer/post_reboot.py) configures it after booting the target.
- [`resources/pre_reboot/`](src/archlinux_installer/resources/pre_reboot/) and [`resources/post_reboot/`](src/archlinux_installer/resources/post_reboot/) are packaged runtime inputs, not examples or fixtures.
- [`configuration.py`](src/archlinux_installer/configuration.py) provides guarded, atomic configuration edits. Preserve its narrow-edit and precondition-validation model when changing system files.
- [`dev/vm.py`](dev/vm.py) is a host-side libvirt harness for end-to-end validation only; its test-only guest changes must not become installer defaults.

## Build and checks

- Use Python 3.14 and `uv`.
- Build the required installer artifact with: `uv run --with-editable . python -m archlinux_installer.build`
- Run the configured static check with: `uv run ruff check .`
- There is no tracked CI configuration or unit-test suite. For changes affecting installer behavior or packaged resources, use the disposable VM validation when the required host environment is available: `python3 dev/vm.py install`
- Rebuild [`dist/archlinux-installer.pyz`](dist/archlinux-installer.pyz) after every source or resource change; both stages intentionally reject source-tree execution.

## Safety-critical behavior

- Never run the pre-reboot stage outside a deliberately disposable environment: it repartitions and formats `/dev/nvme0n1` without confirmation.
- Treat boot configuration, package lists, PAM/sudo policy, DNS, services, and firmware updates as security- and availability-sensitive behavior. Keep changes minimal and validate the resulting target behavior.
- `install`, `recreate`, and `remove` in [`dev/vm.py`](dev/vm.py) can destroy the selected libvirt domain, NVRAM, and managed disk. Confirm the VM name is disposable.

## Existing documentation

Do not duplicate policy and operational details here. Consult the authoritative document before work in these areas:

- [CONTRIBUTING.md](CONTRIBUTING.md): branching, dependencies, tests, documentation, naming, commit format, changelog, and supervised AI use.
- [dev/README.md](dev/README.md): VM prerequisites, commands, lifecycle, inspection, logs, and troubleshooting.
- [SECURITY.md](SECURITY.md): private vulnerability reporting.
- [CHANGELOG.md](CHANGELOG.md): notable-change recording policy.
- [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md) and [LICENSE.md](LICENSE.md): community and licensing terms.
