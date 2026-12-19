"""
Download, verify, and extract InsightFace model packs (e.g. buffalo_l or buffalo_s) for SmartHome AI.

Features:
- Downloads to a temporary `.zip.part` file so interrupted transfers never leave a corrupt `.zip`
- Supports HTTP Range resume, explicit network timeouts, and automatic retries
- Verifies Content-Length (when provided) and full ZIP CRC integrity (`testzip()`) before finalizing
- Extracts `.onnx` files cleanly and verifies `insightface.app.FaceAnalysis.prepare()` succeeds

Usage:
  cd backend
  .venv\\Scripts\\python.exe scripts\\download_models.py
  .venv\\Scripts\\python.exe scripts\\download_models.py --verify
  .venv\\Scripts\\python.exe scripts\\download_models.py --force
"""
import argparse
import sys
import time
import zipfile
from pathlib import Path
from typing import Optional

import httpx

BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import get_settings  # noqa: E402

MODEL_ZOO_BASE_URL = "https://github.com/deepinsight/insightface/releases/download/model-zoo/"


def _verify_zip_integrity(zip_path: Path) -> bool:
    if not zip_path.exists() or zip_path.stat().st_size == 0:
        return False
    try:
        with zipfile.ZipFile(zip_path, "r") as zf:
            bad_entry = zf.testzip()
            if bad_entry is not None:
                print(f"[WARN] Corrupted entry inside {zip_path.name}: {bad_entry}")
                return False
            onnx_names = [n for n in zf.namelist() if n.lower().endswith(".onnx")]
            if not onnx_names:
                print(f"[WARN] No .onnx files found inside {zip_path.name}.")
                return False
        return True
    except (zipfile.BadZipFile, OSError) as exc:
        print(f"[WARN] Invalid zip archive {zip_path.name}: {exc}")
        return False


def _extracted_onnx_valid(extracted_dir: Path) -> list[Path]:
    if not extracted_dir.exists() or not extracted_dir.is_dir():
        return []
    onnx_files = sorted(extracted_dir.glob("*.onnx"))
    if len(onnx_files) < 2:
        return []
    if any(p.stat().st_size < 100 * 1024 for p in onnx_files):
        return []
    return onnx_files


def _download_with_resume(url: str, dest_zip: Path, retries: int = 3) -> None:
    part_path = dest_zip.with_suffix(".zip.part")
    dest_zip.parent.mkdir(parents=True, exist_ok=True)
    timeout = httpx.Timeout(connect=20.0, read=60.0, write=30.0, pool=20.0)

    for attempt in range(1, retries + 1):
        existing_bytes = part_path.stat().st_size if part_path.exists() else 0
        headers = {}
        if existing_bytes > 0:
            headers["Range"] = f"bytes={existing_bytes}-"
            print(f"Resuming download at {existing_bytes / (1024 * 1024):.1f} MB (attempt {attempt}/{retries})...")
        else:
            print(f"Downloading from {url} (attempt {attempt}/{retries})...")

        try:
            with httpx.Client(follow_redirects=True, timeout=timeout) as client:
                with client.stream("GET", url, headers=headers) as resp:
                    if resp.status_code == 416 and existing_bytes > 0:
                        # Range unsatisfiable: file may already be complete or upstream changed
                        break
                    if resp.status_code == 200 and existing_bytes > 0:
                        # Server ignored Range header; start fresh
                        existing_bytes = 0
                    elif resp.status_code not in (200, 206):
                        resp.raise_for_status()

                    content_len_hdr = resp.headers.get("content-length")
                    remaining_len: Optional[int] = int(content_len_hdr) if content_len_hdr else None
                    total_bytes: Optional[int] = (
                        existing_bytes + remaining_len if remaining_len is not None else None
                    )

                    mode = "ab" if resp.status_code == 206 and existing_bytes > 0 else "wb"
                    downloaded = existing_bytes if mode == "ab" else 0
                    last_report = time.monotonic()

                    with open(part_path, mode) as fh:
                        for chunk in resp.iter_bytes(chunk_size=128 * 1024):
                            if not chunk:
                                continue
                            fh.write(chunk)
                            downloaded += len(chunk)
                            now = time.monotonic()
                            if (now - last_report) >= 2.0:
                                mb = downloaded / (1024 * 1024)
                                if total_bytes:
                                    pct = (downloaded / total_bytes) * 100.0
                                    tot_mb = total_bytes / (1024 * 1024)
                                    print(f"  Progress: {mb:.1f} / {tot_mb:.1f} MB ({pct:.1f}%)", flush=True)
                                else:
                                    print(f"  Downloaded: {mb:.1f} MB", flush=True)
                                last_report = now

                    if total_bytes is not None and downloaded != total_bytes:
                        raise IOError(
                            f"Incomplete download: received {downloaded} bytes, expected {total_bytes}."
                        )
            break
        except (httpx.HTTPError, IOError) as exc:
            print(f"[WARN] Download attempt {attempt} interrupted: {exc}")
            if attempt >= retries:
                raise
            time.sleep(2 * attempt)

    if not _verify_zip_integrity(part_path):
        part_path.unlink(missing_ok=True)
        raise RuntimeError(
            "Downloaded archive failed ZIP CRC verification and was discarded. Please retry."
        )

    part_path.replace(dest_zip)


def _extract_archive(zip_path: Path, extracted_dir: Path) -> None:
    extracted_dir.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path, "r") as zf:
        zf.extractall(extracted_dir)


def main() -> int:
    settings = get_settings()
    parser = argparse.ArgumentParser(description="Download and verify InsightFace models.")
    parser.add_argument(
        "--model",
        default=settings.INSIGHTFACE_MODEL_NAME,
        help="InsightFace model pack name (default from .env, e.g., buffalo_l or buffalo_s).",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Force clean re-download and re-extraction of the model pack.",
    )
    parser.add_argument(
        "--verify",
        action="store_true",
        help="Verify existing archive/extracted ONNX files and InsightFace initialization without skipping checks.",
    )
    args = parser.parse_args()

    models_root = Path(settings.resolved_insightface_root)
    models_dir = models_root / "models"
    models_dir.mkdir(parents=True, exist_ok=True)
    zip_path = models_dir / f"{args.model}.zip"
    extracted_dir = models_dir / args.model

    if args.force:
        zip_path.unlink(missing_ok=True)
        zip_path.with_suffix(".zip.part").unlink(missing_ok=True)
        if extracted_dir.exists():
            for item in extracted_dir.iterdir():
                if item.is_file():
                    item.unlink()

    if zip_path.exists() and not _verify_zip_integrity(zip_path):
        corrupt_size_mb = zip_path.stat().st_size / (1024 * 1024)
        print(f"[WARN] Existing archive '{zip_path}' is incomplete or corrupted ({corrupt_size_mb:.1f} MB). Removing it...")
        zip_path.unlink()

    onnx_files = _extracted_onnx_valid(extracted_dir)

    if onnx_files and not args.force:
        print(f"[OK] Found {len(onnx_files)} valid ONNX model file(s) in {extracted_dir}:")
        for f in onnx_files:
            print(f"  - {f.name} ({f.stat().st_size / (1024 * 1024):.1f} MB)")
    else:
        if not zip_path.exists():
            url = f"{MODEL_ZOO_BASE_URL}{args.model}.zip"
            print(f"Preparing InsightFace model '{args.model}' into {models_root}...")
            try:
                _download_with_resume(url, zip_path)
            except Exception as exc:
                print(f"[ERROR] Failed to download model '{args.model}': {exc}")
                return 1
        print(f"Extracting {zip_path.name} -> {extracted_dir}...")
        try:
            _extract_archive(zip_path, extracted_dir)
        except Exception as exc:
            print(f"[ERROR] Extraction failed: {exc}")
            return 1

    print(f"Verifying InsightFace FaceAnalysis load for '{args.model}'...")
    try:
        from insightface.app import FaceAnalysis

        face_app = FaceAnalysis(
            name=args.model,
            root=str(models_root),
            providers=[settings.AI_EXECUTION_PROVIDER],
        )
        face_app.prepare(ctx_id=-1, det_size=(640, 640))
    except Exception as exc:
        print(f"[ERROR] InsightFace failed to load model '{args.model}': {exc}")
        return 1

    onnx_files = _extracted_onnx_valid(extracted_dir)
    if not onnx_files:
        print(f"[ERROR] Expected ONNX model files were not found in {extracted_dir}.")
        return 1

    print(f"[OK] Model '{args.model}' verified and ready ({len(onnx_files)} ONNX file(s)).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
