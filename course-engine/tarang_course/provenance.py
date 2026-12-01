"""데이터 파일이 무엇으로 만들어졌는지 남기는 값(원문 해시, 코드 커밋). 레이어 만들기 스크립트와 data/MANIFEST.json이 함께 쓴다."""

import hashlib
import subprocess
from pathlib import Path


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def files_digest(paths: list[Path]) -> dict:
    """파일 이름순 (이름, sha256)을 이어 붙인 해시와 파일 수·바이트."""
    files = sorted(paths, key=lambda p: p.name)
    h = hashlib.sha256()
    for f in files:
        h.update(f"{f.name}:{sha256_file(f)}\n".encode())
    return {"files": len(files), "bytes": sum(f.stat().st_size for f in files), "sha256": h.hexdigest()}


def git_commit(root: Path) -> str | None:
    """root가 든 저장소의 HEAD 커밋. 커밋하지 않은 변경이 있으면 끝에 "+dirty". git이 없거나 저장소가 아니면 None."""
    try:
        head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True, timeout=10)
        dirty = subprocess.run(["git", "status", "--porcelain", "--", "."], cwd=root, capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if head.returncode != 0:
        return None
    return head.stdout.strip() + ("+dirty" if dirty.stdout.strip() else "")
