import argparse
import hashlib
import os
import tarfile
import zipfile
from pathlib import Path


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as package_file:
        for chunk in iter(lambda: package_file.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--binary", required=True, type=Path)
    parser.add_argument("--target", required=True)
    parser.add_argument("--version", required=True)
    parser.add_argument("--output-dir", type=Path, default=Path("release-assets"))
    args = parser.parse_args()

    binary = args.binary.resolve()
    if not binary.is_file():
        parser.error(f"binary does not exist: {binary}")

    args.output_dir.mkdir(parents=True, exist_ok=True)
    suffix = ".zip" if os.name == "nt" else ".tar.gz"
    package_path = (
        args.output_dir
        / f"sure-sync-{args.version}-{args.target.lower()}{suffix}"
    )
    executable_name = "sure-sync.exe" if os.name == "nt" else "sure-sync"
    alias_name = "suresync.exe" if os.name == "nt" else "suresync"

    if suffix == ".zip":
        with zipfile.ZipFile(
            package_path,
            "w",
            compression=zipfile.ZIP_DEFLATED,
        ) as package:
            package.write(binary, executable_name)
            package.write(binary, alias_name)
    else:
        with tarfile.open(package_path, "w:gz") as package:
            package.add(binary, arcname=executable_name)
            package.add(binary, arcname=alias_name)

    checksum_path = package_path.with_suffix(package_path.suffix + ".sha256")
    checksum_path.write_text(
        f"{_sha256(package_path)}  {package_path.name}\n",
        encoding="utf-8",
    )
    print(f"Created {package_path}")
    print(f"Created {checksum_path}")


if __name__ == "__main__":
    main()
