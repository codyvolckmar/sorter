#!/usr/bin/env python3
"""organise.py — Drop into any directory and run: python3 organise.py
Organises loose files into category folders based on extension.
Interactive menu with directory navigation, duplicate scanning, and directory merging.
Hybrid strategy: Python orchestrates find/xxhsum/mv for maximum speed.
"""

import os
import sys
import shutil
import sqlite3
import hashlib
import argparse
import subprocess
from pathlib import Path
from collections import defaultdict
from datetime import datetime

# ── Safety Boundary ─────────────────────────────────────────────
# Set dynamically in main() based on --dir argument
BASE_DIR = None
JOURNAL_DIR = None
JOURNAL_DB = None

def set_base_dir(target_dir: Path):
    """Set BASE_DIR and derived journal paths. Must be called before any operations."""
    global BASE_DIR, JOURNAL_DIR, JOURNAL_DB
    BASE_DIR = target_dir.resolve()
    JOURNAL_DIR = BASE_DIR / ".organise_journal"
    JOURNAL_DB = JOURNAL_DIR / "undo.db"

# ── Color Palette ───────────────────────────────────────────────
class C:
    RED    = "\033[0;31m"
    GREEN  = "\033[0;32m"
    YELLOW = "\033[1;33m"
    BLUE   = "\033[0;34m"
    CYAN   = "\033[0;36m"
    BOLD   = "\033[1m"
    DIM    = "\033[2m"
    RESET  = "\033[0m"

def log_info(msg):  print(f"{C.GREEN}[organize]{C.RESET} {msg}")
def log_warn(msg):  print(f"{C.YELLOW}[warn]{C.RESET} {msg}")
def log_error(msg): print(f"{C.RED}[error]{C.RESET} {msg}")
def log_dry(msg):   print(f"{C.CYAN}[dry-run]{C.RESET} {msg}")

# ── Extension Map ───────────────────────────────────────────────
EXT_MAP = {
    # Images
    "jpg": "Images", "jpeg": "Images", "png": "Images", "gif": "Images",
    "bmp": "Images", "svg": "Images", "webp": "Images", "tiff": "Images",
    "tif": "Images", "ico": "Images", "heic": "Images", "heif": "Images",
    "raw": "Images", "cr2": "Images", "nef": "Images",
    # Video
    "mp4": "Video", "avi": "Video", "mkv": "Video", "mov": "Video",
    "wmv": "Video", "flv": "Video", "webm": "Video", "m4v": "Video",
    "mpg": "Video", "mpeg": "Video", "3gp": "Video", "ts": "Video",
    "vob": "Video",
    # Audio
    "mp3": "Audio", "wav": "Audio", "flac": "Audio", "aac": "Audio",
    "ogg": "Audio", "wma": "Audio", "m4a": "Audio", "opus": "Audio",
    "aiff": "Audio", "alac": "Audio",
    # Documents
    "pdf": "Documents", "doc": "Documents", "docx": "Documents",
    "xls": "Documents", "xlsx": "Documents", "ppt": "Documents",
    "pptx": "Documents", "odt": "Documents", "ods": "Documents",
    "odp": "Documents", "txt": "Documents", "rtf": "Documents",
    "csv": "Documents", "md": "Documents", "tex": "Documents",
    # Archives
    "zip": "Archives", "tar": "Archives", "gz": "Archives",
    "rar": "Archives", "7z": "Archives", "bz2": "Archives",
    "xz": "Archives", "tgz": "Archives", "zst": "Archives",
    "lz4": "Archives", "iso": "Archives", "cab": "Archives",
    # Installers
    "exe": "Installers", "msi": "Installers", "dmg": "Installers",
    "pkg": "Installers", "deb": "Installers", "rpm": "Installers",
    "appimage": "Installers",
    # Code
    "js": "Code", "ts": "Code", "py": "Code", "java": "Code",
    "c": "Code", "cpp": "Code", "h": "Code", "go": "Code",
    "rs": "Code", "rb": "Code", "php": "Code", "swift": "Code",
    "kt": "Code", "scala": "Code", "html": "Code", "css": "Code",
    "scss": "Code", "json": "Code", "xml": "Code", "yaml": "Code",
    "yml": "Code", "toml": "Code", "sql": "Code", "sh": "Code",
    "bash": "Code", "zsh": "Code", "fish": "Code", "ps1": "Code",
    "bat": "Code", "cmd": "Code", "lua": "Code", "r": "Code",
    # Apps
    "apk": "Apps", "ipa": "Apps", "msix": "Apps", "appx": "Apps",
    # Fonts
    "ttf": "Fonts", "otf": "Fonts", "woff": "Fonts", "woff2": "Fonts",
    "eot": "Fonts",
    # Design
    "psd": "Design", "ai": "Design", "sketch": "Design", "fig": "Design",
    "xcf": "Design", "eps": "Design", "indd": "Design",
    # Temp/Logs
    "log": "Logs", "tmp": "Temp", "bak": "Temp", "swp": "Temp",
    "cache": "Temp",
    # Config
    "conf": "Config", "cfg": "Config", "ini": "Config", "env": "Config",
    # Keys
    "key": "Keys", "pem": "Keys", "crt": "Keys", "cer": "Keys",
    # Torrents
    "torrent": "Torrents", "nzb": "Torrents",
    # Books
    "epub": "Books", "mobi": "Books", "azw": "Books", "azw3": "Books",
    "azw4": "Books", "azw6": "Books", "azw8": "Books",
    "cbr": "Books", "cbz": "Books", "cbt": "Books", "cb7": "Books",
    "djvu": "Books", "fb2": "Books", "lit": "Books", "pdb": "Books",
    "snb": "Books", "rb": "Books",
}

# ── Safety ──────────────────────────────────────────────────────
def is_safe_path(path: Path) -> bool:
    """Ensure a path is within BASE_DIR (never crawl above launch dir)."""
    if BASE_DIR is None:
        return True
    try:
        resolved = path.resolve()
        return str(resolved).startswith(str(BASE_DIR))
    except Exception:
        return False

# ── Journal (Undo Support) ─────────────────────────────────────
def init_journal():
    """Create the undo journal database."""
    JOURNAL_DIR.mkdir(exist_ok=True)
    conn = sqlite3.connect(str(JOURNAL_DB))
    conn.execute("""
        CREATE TABLE IF NOT EXISTS operations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp TEXT NOT NULL,
            op_type TEXT NOT NULL,
            src TEXT NOT NULL,
            dst TEXT,
            status TEXT DEFAULT 'done'
        )
    """)
    conn.commit()
    conn.close()

def journal_record(op_type: str, src: str, dst: str = None):
    """Record an operation to the undo journal."""
    conn = sqlite3.connect(str(JOURNAL_DB))
    conn.execute(
        "INSERT INTO operations (timestamp, op_type, src, dst) VALUES (?, ?, ?, ?)",
        (datetime.now().isoformat(), op_type, str(src), str(dst) if dst else None)
    )
    conn.commit()
    conn.close()

def undo_last():
    """Undo the most recent batch of operations."""
    if JOURNAL_DB is None or not JOURNAL_DB.exists():
        log_warn("No journal found — nothing to undo.")
        return
    conn = sqlite3.connect(str(JOURNAL_DB))
    rows = conn.execute(
        "SELECT id, op_type, src, dst FROM operations WHERE status='done' ORDER BY id DESC LIMIT 100"
    ).fetchall()
    if not rows:
        log_warn("Journal is empty — nothing to undo.")
        conn.close()
        return

    undone = 0
    for row in rows:
        rid, op_type, src, dst = row
        if op_type == "move" and dst:
            if Path(dst).exists() and not Path(src).exists():
                try:
                    shutil.move(str(dst), str(src))
                    conn.execute("UPDATE operations SET status='undone' WHERE id=?", (rid,))
                    undone += 1
                except Exception as e:
                    log_error(f"Undo failed for {dst} → {src}: {e}")
        elif op_type == "delete":
            log_warn(f"Cannot undo deletion of: {src}")
            conn.execute("UPDATE operations SET status='undone' WHERE id=?", (rid,))

    conn.commit()
    conn.close()
    log_info(f"Undone {undone} operations.")

# ── File Discovery (uses find for speed) ───────────────────────
def find_files(directory: Path, max_depth: int = 1) -> list:
    """Use GNU find for fast file discovery. Returns list of regular files."""
    try:
        result = subprocess.run(
            ["find", str(directory), "-maxdepth", str(max_depth), "-type", "f", "-print0"],
            capture_output=True, text=False, timeout=60
        )
        if result.returncode != 0:
            raise RuntimeError(result.stderr.decode())
        files = [Path(f.decode()) for f in result.stdout.split(b"\x00") if f]
        return [f for f in files if is_safe_path(f)]
    except (FileNotFoundError, subprocess.TimeoutExpired):
        files = []
        for entry in directory.iterdir():
            if entry.is_file() and is_safe_path(entry):
                files.append(entry)
        return files

def find_all_files(directory: Path) -> list:
    """Recursive file discovery using find."""
    try:
        result = subprocess.run(
            ["find", str(directory), "-type", "f", "-print0"],
            capture_output=True, text=False, timeout=300
        )
        if result.returncode != 0:
            raise RuntimeError(result.stderr.decode())
        files = [Path(f.decode()) for f in result.stdout.split(b"\x00") if f]
        return [f for f in files if is_safe_path(f)]
    except (FileNotFoundError, subprocess.TimeoutExpired):
        files = []
        for root, _, filenames in os.walk(directory):
            for fn in filenames:
                p = Path(root) / fn
                if is_safe_path(p):
                    files.append(p)
        return files

# ── Hashing (uses xxhsum if available, falls back to Python) ────
def _has_xxhsum() -> bool:
    try:
        subprocess.run(["xxhsum", "--version"], capture_output=True, timeout=5)
        return True
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return False

HAS_XXHSUM = None  # Lazy check

def file_hash(path: Path, full: bool = True) -> str:
    """Hash a file. Uses xxhsum (XXH128) if available, else Python md5.
    If full=False, only hashes first 64KB (partial hash for speed)."""
    global HAS_XXHSUM
    if HAS_XXHSUM is None:
        HAS_XXHSUM = _has_xxhsum()

    if HAS_XXHSUM:
        if full:
            result = subprocess.run(
                ["xxhsum", "-H", "128", str(path)],
                capture_output=True, text=True, timeout=30
            )
        else:
            result = subprocess.run(
                f"head -c 65536 '{path}' | xxhsum -H 128",
                capture_output=True, text=True, shell=True, timeout=10
            )
        if result.returncode == 0:
            return result.stdout.split()[0]

    # Fallback: Python hashlib
    h = hashlib.md5()
    read_total = 0 if full else 65536
    with open(path, "rb") as f:
        while True:
            chunk = f.read(65536)
            if not chunk:
                break
            h.update(chunk)
            if not full:
                read_total -= len(chunk)
                if read_total <= 0:
                    break
    return h.hexdigest()

# ── Organize Files ─────────────────────────────────────────────
def do_organize(target: Path, dry_run: bool = False):
    """Organize files in target directory by extension category."""
    if not target.is_dir():
        log_error(f"Directory does not exist: {target}")
        return

    if not is_safe_path(target):
        log_error(f"SAFETY: Cannot operate outside BASE_DIR ({BASE_DIR})")
        return

    print(f"\n{C.BOLD}{C.BLUE}═══════════════════════════════════════════════════{C.RESET}")
    print(f"{C.BOLD}  Organizing files in: {C.YELLOW}{target}{C.RESET}")
    print(f"{C.BOLD}{C.BLUE}═══════════════════════════════════════════════════{C.RESET}\n")

    files = find_files(target)
    moved = 0
    skipped = 0

    for filepath in files:
        filename = filepath.name
        ext = filepath.suffix.lstrip(".").lower()

        if not ext or ext not in EXT_MAP:
            continue

        category = EXT_MAP[ext]
        dest_dir = target / category
        dest_file = dest_dir / filename

        if dest_file.exists():
            skipped += 1
            continue

        if dry_run:
            log_dry(f"Would move: {filename} → {category}/")
            moved += 1
        else:
            dest_dir.mkdir(exist_ok=True)
            try:
                shutil.move(str(filepath), str(dest_file))
                journal_record("move", str(filepath), str(dest_file))
                moved += 1
            except Exception as e:
                log_error(f"Failed to move {filename}: {e}")

    action = "Would move" if dry_run else "Moved"
    print(f"\n  {C.GREEN}{action} {moved}{C.RESET} file(s), {C.YELLOW}{skipped} skipped{C.RESET} (already exist)\n")

# ── Duplicate Detection (3-phase: size → partial hash → full hash) ──
def do_duplicates(target: Path, dry_run: bool = False, show_paths: bool = True):
    """3-phase duplicate detection for maximum speed.
    Phase 1: Group by file size (instant)
    Phase 2: Partial hash of first 64KB (fast)
    Phase 3: Full hash of candidates (only on potential dupes)
    """
    if not target.is_dir():
        log_error(f"Directory does not exist: {target}")
        return

    if not is_safe_path(target):
        log_error(f"SAFETY: Cannot operate outside BASE_DIR ({BASE_DIR})")
        return

    print(f"\n{C.BOLD}{C.BLUE}═══════════════════════════════════════════════════{C.RESET}")
    print(f"{C.BOLD}  Scanning for duplicates in: {C.YELLOW}{target}{C.RESET}")
    print(f"{C.BOLD}{C.BLUE}═══════════════════════════════════════════════════{C.RESET}\n")

    all_files = find_all_files(target)
    total = len(all_files)
    print(f"  Found {C.BOLD}{total}{C.RESET} files to scan\n")

    if total == 0:
        return

    # Phase 1: Group by size (skip 0-byte files — they can't be meaningful duplicates)
    print(f"  {C.CYAN}Phase 1/3:{C.RESET} Grouping by file size...")
    size_groups = defaultdict(list)
    skipped_empty = 0
    for f in all_files:
        try:
            sz = f.stat().st_size
            if sz == 0:
                skipped_empty += 1
                continue
            size_groups[sz].append(f)
        except OSError:
            continue

    if skipped_empty:
        print(f"  {C.DIM}Skipped {skipped_empty} zero-byte files (not meaningful duplicates){C.RESET}")

    candidates = {sz: paths for sz, paths in size_groups.items() if len(paths) >= 2}
    phase1_count = sum(len(v) for v in candidates.values())
    print(f"  → {len(candidates)} size groups with {phase1_count} candidate files\n")

    if not candidates:
        log_info("No duplicates found!")
        return

    # Phase 2: Partial hash (first 64KB)
    print(f"  {C.CYAN}Phase 2/3:{C.RESET} Partial hashing (first 64KB)...")
    partial_groups = defaultdict(list)
    checked = 0
    for sz, paths in candidates.items():
        for p in paths:
            checked += 1
            if checked % 100 == 0:
                print(f"    {C.DIM}{checked}/{phase1_count}{C.RESET}", end="\r")
            try:
                ph = file_hash(p, full=False)
                partial_groups[(sz, ph)].append(p)
            except Exception:
                continue

    partial_candidates = {k: v for k, v in partial_groups.items() if len(v) >= 2}
    phase2_count = sum(len(v) for v in partial_candidates.values())
    print(f"  → {len(partial_candidates)} partial-hash groups with {phase2_count} candidates\n")

    if not partial_candidates:
        log_info("No duplicates found!")
        return

    # Phase 3: Full hash
    print(f"  {C.CYAN}Phase 3/3:{C.RESET} Full hashing of candidates...")
    full_groups = defaultdict(list)
    checked = 0
    for key, paths in partial_candidates.items():
        for p in paths:
            checked += 1
            if checked % 50 == 0:
                print(f"    {C.DIM}{checked}/{phase2_count}{C.RESET}", end="\r")
            try:
                fh = file_hash(p, full=True)
                full_groups[(key[0], fh)].append(p)
            except Exception:
                continue

    dup_groups = {k: v for k, v in full_groups.items() if len(v) >= 2}
    print(f"  → {len(dup_groups)} duplicate groups found\n")

    if not dup_groups:
        log_info("No duplicates found!")
        return

    # Display and delete
    total_dupes = 0
    total_freed = 0
    for (sz, _), paths in dup_groups.items():
        total_dupes += len(paths) - 1
        total_freed += sz * (len(paths) - 1)

        if show_paths:
            print(f"  {C.RED}✕ Duplicate group ({len(paths)} files, {sz:,} bytes each):{C.RESET}")
            for i, p in enumerate(paths):
                marker = f"{C.GREEN}✓ KEEP{C.RESET}" if i == 0 else f"{C.RED}✕ DUPE{C.RESET}"
                try:
                    rel = p.relative_to(target)
                except ValueError:
                    rel = p
                print(f"    {marker}  {rel}")

    print(f"\n  {C.BOLD}Summary:{C.RESET} {total_dupes} duplicate(s), {C.RED}{total_freed:,} bytes{C.RESET} recoverable\n")

    if total_dupes == 0:
        return

    if dry_run:
        log_dry(f"Would delete {total_dupes} duplicate file(s)")
        return

    try:
        answer = input(f"  {C.YELLOW}Delete all duplicates? [y/N]{C.RESET} ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        print()
        return

    if answer != "y":
        log_info("Skipped deletion.")
        return

    deleted = 0
    total_to_delete = total_dupes
    print(f"  {C.CYAN}Deleting {total_to_delete} duplicates...{C.RESET}")
    for (_, _), paths in dup_groups.items():
        for p in paths[1:]:
            try:
                p.unlink()
                journal_record("delete", str(p))
                deleted += 1
                if deleted % 50 == 0 or deleted == total_to_delete:
                    print(f"    {C.DIM}{deleted}/{total_to_delete}{C.RESET}", end="\r")
            except Exception as e:
                log_error(f"Failed to delete {p}: {e}")

    print()  # newline after progress counter
    log_info(f"Deleted {deleted} duplicate(s), freed {total_freed:,} bytes")

# ── Media Folder Cleanup with Approval ──────────────────────────
MEDIA_CATEGORIES = {"Images", "Video", "Audio"}

def do_media_cleanup(target: Path, dry_run: bool = False):
    """Scan media folders and let user approve deletions one-by-one.
    Finds all media category folders (Images, Video, Audio), shows their
    contents and sizes, and asks for approval before deleting each folder.
    """
    if not target.is_dir():
        log_error(f"Directory does not exist: {target}")
        return

    if not is_safe_path(target):
        log_error(f"SAFETY: Cannot operate outside BASE_DIR ({BASE_DIR})")
        return

    print(f"\n{C.BOLD}{C.BLUE}═══════════════════════════════════════════════════{C.RESET}")
    print(f"{C.BOLD}  🗑  Media Folder Cleanup: {C.YELLOW}{target}{C.RESET}")
    print(f"{C.BOLD}{C.BLUE}═══════════════════════════════════════════════════{C.RESET}\n")

    # Find media folders
    media_folders = []
    for d in sorted(target.iterdir()):
        if d.is_dir() and d.name in MEDIA_CATEGORIES:
            media_folders.append(d)

    if not media_folders:
        log_info("No media category folders found (Images, Video, Audio).")
        return

    # Show overview
    for folder in media_folders:
        files = []
        total_size = 0
        for f in folder.rglob("*"):
            if f.is_file():
                try:
                    total_size += f.stat().st_size
                    files.append(f)
                except OSError:
                    continue
        file_count = len(files)
        if total_size >= 1_073_741_824:
            size_str = f"{total_size / 1_073_741_824:.1f} GB"
        elif total_size >= 1_048_576:
            size_str = f"{total_size / 1_048_576:.1f} MB"
        else:
            size_str = f"{total_size / 1024:.1f} KB"
        print(f"  {C.CYAN}{folder.name}/{C.RESET}  {C.DIM}{file_count} files, {size_str}{C.RESET}")

    print()

    # Approve each folder for deletion
    deleted_folders = 0
    freed_bytes = 0

    for folder in media_folders:
        files = []
        total_size = 0
        for f in folder.rglob("*"):
            if f.is_file():
                try:
                    total_size += f.stat().st_size
                    files.append(f)
                except OSError:
                    continue

        if not files:
            print(f"  {C.DIM}{folder.name}/ — empty folder, skipping{C.RESET}")
            continue

        # Show folder contents (up to 20 files)
        print(f"\n  {C.BOLD}{C.RED}▶ {folder.name}/{C.RESET}  ({len(files)} files)")
        shown = 0
        for f in sorted(files):
            if shown >= 20:
                remaining = len(files) - shown
                print(f"    {C.DIM}... and {remaining} more{C.RESET}")
                break
            try:
                rel = f.relative_to(folder)
            except ValueError:
                rel = f
            try:
                sz = f.stat().st_size
                if sz >= 1_048_576:
                    sz_str = f"{sz / 1_048_576:.1f}MB"
                elif sz >= 1024:
                    sz_str = f"{sz / 1024:.1f}KB"
                else:
                    sz_str = f"{sz}B"
            except OSError:
                sz_str = "?"
            print(f"    {C.DIM}{rel}{C.RESET}  {sz_str}")
            shown += 1

        if dry_run:
            log_dry(f"Would delete {folder.name}/ ({len(files)} files, {total_size:,} bytes)")
            continue

        try:
            answer = input(f"  {C.YELLOW}Delete {folder.name}/? [y/N/s=skip all]{C.RESET} ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            print()
            break

        if answer == "s":
            log_info("Skipping remaining folders.")
            break
        elif answer != "y":
            log_info(f"Kept {folder.name}/")
            continue

        # Delete the folder
        try:
            # Journal each file for undo
            for f in files:
                journal_record("delete", str(f))
            shutil.rmtree(folder)
            deleted_folders += 1
            freed_bytes += total_size
            log_info(f"Deleted {folder.name}/ ({len(files)} files, {total_size:,} bytes)")
        except Exception as e:
            log_error(f"Failed to delete {folder.name}/: {e}")

    # Summary
    print(f"\n  {C.BOLD}Cleanup Summary:{C.RESET}")
    if deleted_folders:
        if freed_bytes >= 1_073_741_824:
            freed_str = f"{freed_bytes / 1_073_741_824:.1f} GB"
        elif freed_bytes >= 1_048_576:
            freed_str = f"{freed_bytes / 1_048_576:.1f} MB"
        else:
            freed_str = f"{freed_bytes / 1024:.1f} KB"
        log_info(f"Deleted {deleted_folders} folder(s), freed {freed_str}")
    else:
        log_info("No folders deleted.")

# ── Directory Merge ─────────────────────────────────────────────
def do_merge(source: Path, dest: Path, dry_run: bool = False):
    """Merge source directory into dest directory."""
    if not source.is_dir():
        log_error(f"Source directory does not exist: {source}")
        return
    if not dest.is_dir():
        log_error(f"Destination directory does not exist: {dest}")
        return
    if not is_safe_path(source) or not is_safe_path(dest):
        log_error(f"SAFETY: Cannot operate outside BASE_DIR ({BASE_DIR})")
        return

    print(f"\n{C.BOLD}{C.BLUE}═══════════════════════════════════════════════════{C.RESET}")
    print(f"{C.BOLD}  Merging: {C.YELLOW}{source}{C.RESET}")
    print(f"{C.BOLD}       →  {C.YELLOW}{dest}{C.RESET}")
    print(f"{C.BOLD}{C.BLUE}═══════════════════════════════════════════════════{C.RESET}\n")

    moved = 0
    skipped = 0

    for item in source.iterdir():
        dest_item = dest / item.name
        if dest_item.exists():
            skipped += 1
            continue

        if dry_run:
            log_dry(f"Would move: {item.name}")
            moved += 1
        else:
            try:
                shutil.move(str(item), str(dest_item))
                journal_record("move", str(item), str(dest_item))
                moved += 1
            except Exception as e:
                log_error(f"Failed to move {item.name}: {e}")

    action = "Would move" if dry_run else "Moved"
    print(f"\n  {C.GREEN}{action} {moved}{C.RESET} item(s), {C.YELLOW}{skipped} skipped{C.RESET}\n")

# ── Interactive Menu ────────────────────────────────────────────
def show_menu(target: Path, dry_run: bool):
    """Interactive menu loop."""
    while True:
        print(f"\n{C.BOLD}{C.BLUE}═══════════════════════════════════════════════════{C.RESET}")
        print(f"{C.BOLD}  📁 organise.py  {C.DIM}({target}){C.RESET}")
        if dry_run:
            print(f"{C.CYAN}  [DRY-RUN MODE]{C.RESET}")
        print(f"{C.BOLD}{C.BLUE}═══════════════════════════════════════════════════{C.RESET}")
        print(f"  {C.GREEN}1{C.RESET}) Organize files by extension")
        print(f"  {C.GREEN}2{C.RESET}) Scan for duplicates")
        print(f"  {C.GREEN}3{C.RESET}) Merge directories")
        print(f"  {C.GREEN}4{C.RESET}) Navigate to subdirectory")
        print(f"  {C.GREEN}5{C.RESET}) Go up one level")
        print(f"  {C.GREEN}6{C.RESET}) Toggle dry-run ({'ON' if dry_run else 'OFF'})")
        print(f"  {C.GREEN}7{C.RESET}) Undo last operation")
        print(f"  {C.GREEN}8{C.RESET}) Media folder cleanup (approve deletions)")
        print(f"  {C.GREEN}q{C.RESET}) Quit")
        print()

        try:
            choice = input(f"  {C.YELLOW}Choice:{C.RESET} ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            print("\n")
            break

        if choice == "1":
            do_organize(target, dry_run)
        elif choice == "2":
            do_duplicates(target, dry_run)
        elif choice == "3":
            _interactive_merge(target, dry_run)
        elif choice == "4":
            target = _navigate_into(target)
        elif choice == "5":
            parent = target.parent
            if is_safe_path(parent) and parent != target:
                target = parent
                log_info(f"Navigated to: {target}")
            else:
                log_warn("Cannot navigate above BASE_DIR")
        elif choice == "6":
            dry_run = not dry_run
            log_info(f"Dry-run: {'ON' if dry_run else 'OFF'}")
        elif choice == "7":
            undo_last()
        elif choice == "8":
            do_media_cleanup(target, dry_run)
        elif choice == "q":
            break
        else:
            log_warn(f"Unknown option: {choice}")

def _navigate_into(target: Path) -> Path:
    """Navigate into a subdirectory."""
    dirs = sorted([d for d in target.iterdir() if d.is_dir() and is_safe_path(d)])
    if not dirs:
        log_warn("No subdirectories found.")
        return target

    print(f"\n  {C.BOLD}Subdirectories:{C.RESET}")
    for i, d in enumerate(dirs, 1):
        print(f"    {C.GREEN}{i}{C.RESET}) {d.name}/")

    try:
        choice = input(f"\n  {C.YELLOW}Select (or Enter to cancel):{C.RESET} ").strip()
    except (EOFError, KeyboardInterrupt):
        print()
        return target

    if not choice:
        return target

    try:
        idx = int(choice) - 1
        if 0 <= idx < len(dirs):
            log_info(f"Navigated to: {dirs[idx]}")
            return dirs[idx]
    except ValueError:
        pass

    log_warn("Invalid selection.")
    return target

def _interactive_merge(target: Path, dry_run: bool):
    """Interactive directory merge."""
    dirs = sorted([d for d in target.iterdir() if d.is_dir() and is_safe_path(d)])
    if len(dirs) < 2:
        log_warn("Need at least 2 directories to merge.")
        return

    print(f"\n  {C.BOLD}Directories:{C.RESET}")
    for i, d in enumerate(dirs, 1):
        print(f"    {C.GREEN}{i}{C.RESET}) {d.name}/")

    try:
        src_choice = input(f"\n  {C.YELLOW}Source directory #:{C.RESET} ").strip()
        dst_choice = input(f"  {C.YELLOW}Destination directory #:{C.RESET} ").strip()
    except (EOFError, KeyboardInterrupt):
        print()
        return

    try:
        src_idx = int(src_choice) - 1
        dst_idx = int(dst_choice) - 1
        if 0 <= src_idx < len(dirs) and 0 <= dst_idx < len(dirs) and src_idx != dst_idx:
            do_merge(dirs[src_idx], dirs[dst_idx], dry_run)
        else:
            log_warn("Invalid selection or same directory.")
    except ValueError:
        log_warn("Invalid input.")

# ── CLI ─────────────────────────────────────────────────────────
def main():
    parser = argparse.ArgumentParser(
        description="organise.py — Organize files by extension, find duplicates, merge directories"
    )
    parser.add_argument("--organize", action="store_true", help="Organize files by extension")
    parser.add_argument("--duplicates", action="store_true", help="Scan for duplicate files")
    parser.add_argument("--merge", nargs=2, metavar=("SRC", "DST"), help="Merge SRC dir into DST dir")
    parser.add_argument("--dry-run", action="store_true", help="Preview changes without executing")
    parser.add_argument("--undo", action="store_true", help="Undo last operation batch")
    parser.add_argument("--media-cleanup", action="store_true", help="Review and approve media folder deletions")
    parser.add_argument("--dir", type=str, default=".", help="Target directory (default: current)")

    args = parser.parse_args()

    target = Path(args.dir).resolve()

    # Set BASE_DIR to the target directory — this is the safety boundary
    set_base_dir(target)

    if not is_safe_path(target):
        log_error(f"SAFETY: Target directory is outside BASE_DIR ({BASE_DIR})")
        sys.exit(1)

    init_journal()

    # CLI mode if any action flag given
    if args.organize or args.duplicates or args.merge or args.undo or args.media_cleanup:
        if args.undo:
            undo_last()
        if args.organize:
            do_organize(target, args.dry_run)
        if args.duplicates:
            do_duplicates(target, args.dry_run)
        if args.media_cleanup:
            do_media_cleanup(target, args.dry_run)
        if args.merge:
            src = Path(args.merge[0]).resolve()
            dst = Path(args.merge[1]).resolve()
            do_merge(src, dst, args.dry_run)
    else:
        # Interactive mode
        show_menu(target, args.dry_run)

if __name__ == "__main__":
    main()