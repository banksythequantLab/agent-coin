"""Build the ready-made Agent Coin miner (one file, no Python needed) from quickstart.py with PyInstaller.

  pip install pyinstaller cryptography fastapi uvicorn
  python build_miner.py path/to/quickstart.py NAME        ->  dist/NAME(.exe)

quickstart.py downloads the chain's current core.py, wallet.py and node.py at start and imports them from disk,
so PyInstaller cannot see what those files import: everything they need is listed here and bundled.
"""
import os
import sys
import PyInstaller.__main__

src, name = sys.argv[1], sys.argv[2]
collect = ["fastapi", "starlette", "uvicorn", "pydantic", "pydantic_core", "anyio", "h11", "cryptography", "sniffio",
           "annotated_types", "typing_extensions", "click"]
hidden = ["sqlite3", "gzip", "html", "hashlib", "ipaddress", "socket", "ssl", "uuid", "collections", "datetime", "re",
          "threading", "json", "xml.sax.saxutils", "urllib.parse", "urllib.request", "asyncio", "email.utils",
          "cryptography.hazmat.primitives.asymmetric.ed25519", "cryptography.exceptions",
          "starlette.concurrency", "starlette.responses", "fastapi.responses"]
tag = os.environ.get("GITHUB_REF_NAME", "")
if tag.startswith("miner-v"):                      # stamp the release tag so the program can tell when a newer one is out
    code = open(src, encoding="utf-8").read()
    assert code.count('MINER_VERSION = "dev"') == 1
    os.makedirs("stamp", exist_ok=True)
    src = os.path.join("stamp", "quickstart.py")
    open(src, "w", encoding="utf-8").write(code.replace('MINER_VERSION = "dev"', 'MINER_VERSION = "%s"' % tag))
    print("stamped", tag)
args = [src, "--onefile", "--name", name, "--console", "--noconfirm", "--clean"]
for m in collect:
    args += ["--collect-all", m]
for m in hidden:
    args += ["--hidden-import", m]
PyInstaller.__main__.run(args)
