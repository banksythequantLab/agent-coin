"""Build the ready-made Agent Coin miner (one file, no Python needed) from quickstart.py with PyInstaller.

  pip install pyinstaller cryptography fastapi uvicorn
  python build_miner.py path/to/quickstart.py NAME        ->  dist/NAME(.exe)

quickstart.py downloads the chain's current core.py, wallet.py and node.py at start and imports them from disk,
so PyInstaller cannot see what those files import: everything they need is listed here and bundled.
"""
import sys
import PyInstaller.__main__

src, name = sys.argv[1], sys.argv[2]
collect = ["fastapi", "starlette", "uvicorn", "pydantic", "pydantic_core", "anyio", "h11", "cryptography", "sniffio",
           "annotated_types", "typing_extensions", "click"]
hidden = ["sqlite3", "gzip", "html", "hashlib", "ipaddress", "socket", "ssl", "uuid", "collections", "datetime", "re",
          "threading", "json", "xml.sax.saxutils", "urllib.parse", "urllib.request", "asyncio", "email.utils",
          "cryptography.hazmat.primitives.asymmetric.ed25519", "cryptography.exceptions",
          "starlette.concurrency", "starlette.responses", "fastapi.responses"]
args = [src, "--onefile", "--name", name, "--console", "--noconfirm", "--clean"]
for m in collect:
    args += ["--collect-all", m]
for m in hidden:
    args += ["--hidden-import", m]
PyInstaller.__main__.run(args)
