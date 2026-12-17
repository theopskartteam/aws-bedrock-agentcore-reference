"""Small zip helper used by build.sh and the pipeline (no extra packages needed).
  pack.py new <zip> <folder>                      zip a whole folder (its contents at the top of the zip)
  pack.py add <zip> <source> <name-in-zip> ...    append files or folders to a zip (pairs of source and name)
  pack.py app <zip> [<repo-root>]                 zip the web app release that goes to the EC2 instance

The zips are reproducible: files go in sorted order with a fixed date, so the same code always
gives the same bytes. That is what lets the pipeline see "nothing changed" and skip an agent.
"""
import os
import sys
import zipfile

FIXED_DATE = (2020, 1, 1, 0, 0, 0)

# What the web app on the EC2 instance needs. No tests, docs, Terraform or build output.
APP_INCLUDE = ["novabank", "data", "wiremock", "ops", "scripts", "requirements-backend.txt"]


def _put(z, path, dest):
    info = zipfile.ZipInfo(dest.replace(os.sep, "/"), date_time=FIXED_DATE)
    info.compress_type = zipfile.ZIP_DEFLATED
    info.create_system = 3  # Unix
    mode = 0o755 if os.access(path, os.X_OK) else 0o644
    info.external_attr = (0o100000 | mode) << 16
    with open(path, "rb") as f:
        z.writestr(info, f.read())


def add(z, src, dest):
    if os.path.isdir(src):
        for root, dirs, files in os.walk(src):
            dirs[:] = sorted(d for d in dirs if d != "__pycache__")
            for name in sorted(files):
                if name.endswith(".pyc"):
                    continue
                path = os.path.join(root, name)
                _put(z, path, os.path.join(dest, os.path.relpath(path, src)))
    else:
        _put(z, src, dest)


def main(argv):
    if len(argv) >= 4 and argv[1] == "new":
        with zipfile.ZipFile(argv[2], "w", zipfile.ZIP_DEFLATED) as z:
            add(z, argv[3], "")
        return 0
    if len(argv) >= 5 and argv[1] == "add" and len(argv[3:]) % 2 == 0:
        with zipfile.ZipFile(argv[2], "a", zipfile.ZIP_DEFLATED) as z:
            for src, dest in zip(argv[3::2], argv[4::2]):
                add(z, src, dest)
        return 0
    if len(argv) >= 3 and argv[1] == "app":
        root = argv[3] if len(argv) > 3 else "."
        os.makedirs(os.path.dirname(os.path.abspath(argv[2])), exist_ok=True)
        with zipfile.ZipFile(argv[2], "w", zipfile.ZIP_DEFLATED) as z:
            for item in APP_INCLUDE:
                add(z, os.path.join(root, item), item)
        return 0
    print(__doc__)
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
