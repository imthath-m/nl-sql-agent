"""Download what the SQLite slice of Spider 2.0-Lite needs into config.SPIDER2_DIR (idempotent).

    python -m nlsql.fetch_spider2

Two sources: questions, gold answers and documents from the xlang-ai/Spider2 repo (a sparse
checkout at a fixed commit), and the SQLite databases from the Google Drive file its README links.
Exits non-zero unless every SQLite question has its database, so a run that costs money never
starts on partial data. Makes no model calls and reads no API key.
"""
import hashlib
import html
import re
import subprocess
import sys
import time
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

from . import config, spider2

REPO = "https://github.com/xlang-ai/Spider2.git"
COMMIT = "cafb867313aab4e674652054198f383cf4018943"
PATHS = ["/spider2-lite/spider2-lite.jsonl", "/spider2-lite/evaluation_suite/evaluate.py",
         "/spider2-lite/evaluation_suite/gold/", "/spider2-lite/resource/documents/"]

DRIVE_URL = "https://drive.usercontent.google.com/download"
DRIVE_ID = "1coEVsCZq-Xvj9p2TnhBFoFTsY-UoYGmG"  # local_sqlite.zip, linked in spider2-lite/README.md
ZIP_BYTES = 456_643_204
ZIP_SHA256 = "d56acf7c9d89be4bdf1f4f1281f4a03d91735f1858f6d6d0cfe0f9d562e3a94f"


def _clone() -> None:
    root = Path(config.SPIDER2_DIR)
    if (root / "spider2-lite.jsonl").is_file():
        print(f"Spider2 questions present at {root}")
        return
    if root.name != "spider2-lite":
        sys.exit(f"fetch_spider2: SPIDER2_DIR must end in spider2-lite, got {root}")
    clone = root.parent
    if clone.exists() and any(clone.iterdir()):
        sys.exit(f"fetch_spider2: {clone} exists but has no spider2-lite.jsonl; move it away first")
    clone.mkdir(parents=True, exist_ok=True)

    def git(*args):
        subprocess.run(["git", "-C", str(clone), *args], check=True)

    git("init", "-q")
    git("remote", "add", "origin", REPO)
    git("sparse-checkout", "set", "--no-cone", *PATHS)
    git("fetch", "-q", "--depth", "1", "--filter=blob:none", "origin", COMMIT)
    git("checkout", "-q", "FETCH_HEAD")


def _confirm_url(page: str) -> str | None:
    """The real download link inside Google's "can't scan this file for viruses" page, or None."""
    form = re.search(r'<form[^>]*id="download-form"[^>]*>.*?</form>', page, re.S)
    action = form and re.search(r'action="([^"]+)"', form[0])
    if not action or not html.unescape(action[1]).startswith(DRIVE_URL):
        return None
    fields = {}
    for tag in re.findall(r"<input[^>]*>", form[0]):
        name, value = re.search(r'name="([^"]*)"', tag), re.search(r'value="([^"]*)"', tag)
        if name and value:
            fields[html.unescape(name[1])] = html.unescape(value[1])
    return f"{DRIVE_URL}?{urllib.parse.urlencode(fields)}"


def _open_drive():
    """Response streaming the zip. Google answers big files with a confirmation page first."""
    url = f"{DRIVE_URL}?" + urllib.parse.urlencode(
        {"id": DRIVE_ID, "export": "download", "confirm": "t"})
    for _ in range(2):
        r = urllib.request.urlopen(url, timeout=60)
        if "text/html" not in r.headers.get("Content-Type", ""):
            return r
        with r:
            page = r.read(1 << 20).decode("utf-8", "replace")
        url = _confirm_url(page)
        if url is None:
            title = re.search(r"<title>(.*?)</title>", page, re.S)
            raise RuntimeError("Google Drive sent a web page, not the file: "
                               + (html.unescape(title[1]).strip() if title else "no title"))
    raise RuntimeError("Google Drive kept asking for confirmation")


def _check_zip(path: Path) -> None:
    size = path.stat().st_size
    if size != ZIP_BYTES:
        raise RuntimeError(f"wrong size: {size} bytes, expected {ZIP_BYTES}")
    with open(path, "rb") as f:
        digest = hashlib.file_digest(f, "sha256").hexdigest()
    print(f"zip ok: {size} bytes, sha256 {digest}")
    if digest != ZIP_SHA256:
        raise RuntimeError(f"wrong checksum: {digest}, expected {ZIP_SHA256}")


def _download(dest: Path, tries: int = 3, wait: float = 10) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_suffix(".part")
    for attempt in range(1, tries + 1):
        try:
            print(f"Downloading the SQLite databases ({ZIP_BYTES >> 20} MB), try {attempt}", flush=True)
            with _open_drive() as r, open(part, "wb") as f:
                while chunk := r.read(1 << 20):
                    f.write(chunk)
            _check_zip(part)
            part.rename(dest)
            return
        except Exception as e:
            part.unlink(missing_ok=True)
            print(f"  failed: {type(e).__name__}: {e}", flush=True)
            if attempt < tries:
                time.sleep(wait * attempt)
    sys.exit("fetch_spider2: could not download the SQLite databases from Google Drive")


def _unzip(zpath: Path, localdb: Path) -> None:
    """Every .sqlite file in the zip, flat into localdb (whatever folder the zip has it in)."""
    localdb.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zpath) as z:
        for info in z.infolist():
            name = Path(info.filename).name
            if not name.endswith(".sqlite") or name.startswith("._"):
                continue
            with z.open(info) as src, open(localdb / name, "wb") as dst:
                while chunk := src.read(1 << 20):
                    dst.write(chunk)


def _missing() -> list[str]:
    """Databases the SQLite questions need that are absent or unreadable."""
    out = []
    for db in sorted({e["db"] for e in spider2.load_examples() if e["platform"] == "sqlite"}):
        try:
            if not spider2.table_names(db, "sqlite"):
                out.append(f"{db} (no tables)")
        except Exception as e:
            out.append(f"{db} ({type(e).__name__})")
    return out


def main() -> None:
    _clone()
    localdb = Path(config.SPIDER2_DIR) / "resource" / "databases" / "spider2-localdb"
    if _missing():
        # beside the clone, not in it: a saved zip must not make the clone look half done
        zpath = Path(config.SPIDER2_DIR).parents[1] / "spider2_local_sqlite.zip"
        if zpath.is_file():
            _check_zip(zpath)
        else:
            _download(zpath)
        _unzip(zpath, localdb)
        if missing := _missing():
            have = ", ".join(sorted(p.name for p in localdb.glob("*.sqlite"))) or "none"
            sys.exit(f"fetch_spider2: databases missing: {', '.join(missing)}\nfiles found: {have}")
    print(f"Spider2 SQLite data ready at {config.SPIDER2_DIR}")


def _selfcheck():
    # Offline: Google's confirmation page, unzip into place, and the missing-database check.
    import io
    import sqlite3
    import tempfile
    from unittest import mock

    page = ('<title>Google Drive - Virus scan warning</title><form id="download-form" '
            f'action="{DRIVE_URL}" method="get"><input type="submit" value="Download anyway"/>'
            f'<input type="hidden" name="id" value="{DRIVE_ID}"><input type="hidden" name="confirm" '
            'value="t"><input type="hidden" name="uuid" value="a&amp;b"></form>')
    assert _confirm_url(page) == f"{DRIVE_URL}?id={DRIVE_ID}&confirm=t&uuid=a%26b"
    assert _confirm_url("<title>Quota exceeded</title>") is None
    assert _confirm_url(page.replace(DRIVE_URL, "https://example.com/x")) is None

    class Reply(io.BytesIO):
        def __init__(self, body, kind):
            super().__init__(body)
            self.headers = {"Content-Type": kind}

    with tempfile.TemporaryDirectory() as tmp:
        root = spider2._fixture(str(Path(tmp) / "Spider2"))
        db = root / "resource" / "databases" / "spider2-localdb" / "shop.sqlite"
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.write(db, "local_sqlite/shop.sqlite")
            z.writestr("__MACOSX/._shop.sqlite", "junk")
        body = buf.getvalue()
        db.unlink()
        spider2.load_tables.cache_clear()
        replies = [Reply(page.encode(), "text/html; charset=utf-8"), Reply(body, "application/zip")]
        this = __name__
        with mock.patch.object(config, "SPIDER2_DIR", root), \
                mock.patch(f"{this}.ZIP_BYTES", len(body)), \
                mock.patch(f"{this}.ZIP_SHA256", hashlib.sha256(body).hexdigest()), \
                mock.patch("urllib.request.urlopen", lambda *a, **k: replies.pop(0)):
            assert _missing() == ["shop (FileNotFoundError)"], _missing()
            main()
            assert not replies and _missing() == []
            con = sqlite3.connect(db)
            assert con.execute("SELECT COUNT(*) FROM orders").fetchone() == (2,)
            con.close()
            main()  # second run: nothing to download

            # a short or blocked download stops the run
            bad = [Reply(b"<title>Quota exceeded</title>", "text/html"), Reply(body[:9], "application/zip")]
            with mock.patch("urllib.request.urlopen", lambda *a, **k: bad.pop(0)):
                try:
                    _download(Path(tmp) / "x.zip", tries=2, wait=0)
                    raise AssertionError("accepted a bad download")
                except SystemExit as e:
                    assert "could not download" in str(e)
            assert not bad and not (Path(tmp) / "x.zip").exists()
    spider2.load_tables.cache_clear()
    print("fetch_spider2 selfcheck ok")


if __name__ == "__main__":
    if len(sys.argv) == 2 and sys.argv[1] == "_selfcheck":
        _selfcheck()
    else:
        main()
