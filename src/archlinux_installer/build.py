import argparse
import sys
import zipapp
from pathlib import Path

from archlinux_installer.common import fail, info


def include(path):
    """Return whether a path should be included in the built zipapp."""

    return "__pycache__" not in path.parts and path.suffix != ".pyc"


def parse_args(argv):
    """Parse command-line arguments for the zipapp builder."""

    parser = argparse.ArgumentParser(description="Build the installer zipapp.")
    parser.add_argument("-o", "--output", default="dist/archlinux-installer.pyz")
    parser.add_argument("--no-compress", action="store_true")
    return parser.parse_args(argv)


def main(argv=None):
    """Build the installer zipapp and print the output path."""

    if argv is None:
        argv = sys.argv[1:]

    args = parse_args(argv)
    project_root = Path(__file__).resolve().parents[2]
    source = project_root / "src"
    if not (source / "__main__.py").is_file() or not (source / "archlinux_installer").is_dir():
        fail("build must be run from a repository checkout with a src/ tree", scope="build.main")
    output = Path(args.output)

    if not output.is_absolute():
        output = project_root / output

    info(f"building zipapp to {output} (compressed={not args.no_compress})", scope="build.main")
    output.parent.mkdir(parents=True, exist_ok=True)
    zipapp.create_archive(source, output, filter=include, compressed=not args.no_compress)
    print(output)


if __name__ == "__main__":
    raise SystemExit(main())
