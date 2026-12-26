#!/usr/bin/env python3
"""Build manylinux+PMIx docker images for multiple PMIx versions in parallel.

UI modes:
    grid   ANSI redraw grid, one cell per build (default on a terminal)
    plain  prefixed lines, for CI / non-TTY (default when not a terminal)

Usage:
    python scripts/build_docker.py            # grid on a terminal, 2 builds parallel
    MAX_JOBS=4 python scripts/build_docker.py
    python scripts/build_docker.py --max-jobs 4 --versions 5.0.9 5.0.12
    python scripts/build_docker.py --ui plain   # force plain output
"""

import argparse
import math
import os
import shutil
import subprocess
import sys
import threading
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

PMIX_PRTE_VERSIONS = {
    "5.0.9": "3.0.9",
    "5.0.12": "3.0.13",
    "7.0.0rc3": "5.0.0rc3",
}

REGISTRY = "ghcr.io/wesenheit/manylinux-pmix"
DOCKERFILE = "Dockerfile.pmix"

MAX_LOG_LINES = 1000  # per-job buffer cap; the grid shows the tail


@dataclass(frozen=True)
class Platform:
    platform: str  # e.g. linux/arm64
    base_image: str
    arch: str  # image tag suffix, e.g. aarch64


PLATFORMS = [
    Platform("linux/arm64", "quay.io/pypa/manylinux_2_28_aarch64", "aarch64"),
    Platform("linux/amd64", "quay.io/pypa/manylinux_2_28_x86_64", "x86_64"),
]


class JobLog:
    """Thread-safe output buffer + status for one build job."""

    def __init__(self, title: str):
        self.title = title
        self._lines: deque[str] = deque(maxlen=MAX_LOG_LINES)
        self._lock = threading.Lock()
        self.done = False
        self.ok: bool | None = None

    def add(self, line: str) -> None:
        with self._lock:
            self._lines.append(line)

    def finish(self, ok: bool) -> None:
        with self._lock:
            self.done = True
            self.ok = ok

    def snapshot(self) -> tuple[list[str], bool, bool | None]:
        with self._lock:
            return list(self._lines), self.done, self.ok


def _pad(text: str, width: int) -> str:
    return text[:width].ljust(width)


def render_grid(logs: list[JobLog]) -> str:
    """Render one cell per job in a 2-column grid (1 column for a single job)."""
    n = len(logs)
    cols = 1 if n == 1 else 2
    rows = math.ceil(n / cols)
    width, height = shutil.get_terminal_size((160, 48))
    cw = max(12, (width - (cols - 1)) // cols)  # cell width
    ch = max(4, (height - 2 * rows) // rows)  # cell height incl. header
    body_rows = ch - 2  # header line + separator

    parts = ["\033[H"]  # cursor home
    for r in range(rows):
        cells = logs[r * cols : (r + 1) * cols]
        snaps = [c.snapshot() for c in cells]

        headers = []
        for cell, (_, done, ok) in zip(cells, snaps):
            status = f" [{'OK' if ok else 'FAILED'}]" if done else ""
            headers.append(_pad(f" {cell.title}{status}", cw))
        parts.append("│".join(headers))
        parts.append("┼".join("─" * cw for _ in cells))

        bodies = []
        for lines, _, _ in snaps:
            tail = [_pad(line, cw) for line in lines[-body_rows:]]
            tail += [" " * cw] * (body_rows - len(tail))
            bodies.append(tail)
        for i in range(body_rows):
            parts.append("│".join(body[i] for body in bodies))

        if r < rows - 1:
            parts.append("┼".join("─" * cw for _ in cells))

    parts.append("\033[J")  # clear everything below the grid
    return "\n".join(parts)


def run_build(
    pmix_version: str,
    prte_version: str,
    plat: Platform,
    log: JobLog,
    event: threading.Event,
    emit,
) -> bool:
    """Run one docker buildx build, streaming output via `emit`. Returns success."""
    tag = f"{REGISTRY}:{pmix_version}-{plat.arch}"
    cmd = [
        "docker",
        "buildx",
        "build",
        "--platform",
        plat.platform,
        "--build-arg",
        f"BASE_IMAGE={plat.base_image}",
        "--build-arg",
        f"PMIX_VERSION={pmix_version}",
        "--build-arg",
        f"PRTE_VERSION={prte_version}",
        "--load",
        "-f",
        DOCKERFILE,
        "-t",
        tag,
        ".",
    ]
    emit(
        f">>> Building {tag} (pmix={pmix_version}, prte={prte_version}, {plat.platform})"
    )
    proc = subprocess.Popen(
        cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True
    )
    assert proc.stdout is not None
    for raw in proc.stdout:
        # buildx progress uses \r; split into separate lines for the tail view
        for part in raw.split("\r"):
            if part.strip():
                emit(part.rstrip())
        event.set()
    ok = proc.wait() == 0
    log.finish(ok)
    event.set()
    emit(f">>> {'OK' if ok else 'FAILED'} {tag}")
    return ok


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--versions",
        nargs="+",
        default=list(PMIX_PRTE_VERSIONS),
        help="PMIx versions to build (default: %(default)s)",
    )
    parser.add_argument(
        "--arch",
        choices=[p.arch for p in PLATFORMS],
        action="append",
        help="build only this architecture (repeatable, e.g. --arch x86_64 --arch aarch64); default: all",
    )
    parser.add_argument(
        "--max-jobs",
        type=int,
        default=int(os.environ.get("MAX_JOBS", "2")),
        help="max concurrent docker builds (default: env MAX_JOBS or 2)",
    )
    parser.add_argument(
        "--ui",
        choices=["auto", "grid", "plain"],
        default="auto",
        help="auto = grid on a terminal, plain otherwise (default)",
    )
    args = parser.parse_args()

    archs = args.arch or [p.arch for p in PLATFORMS]
    platforms = [p for p in PLATFORMS if p.arch in archs]
    jobs = [(v, PMIX_PRTE_VERSIONS[v], p) for v in args.versions for p in platforms]
    logs = [JobLog(f"{REGISTRY}:{v}-{p.arch}") for v, _, p in jobs]
    event = threading.Event()

    # grid needs a terminal with a usable type; pixi/CI environments often lack TERM
    use_grid = args.ui == "grid" or (
        args.ui == "auto"
        and sys.stdout.isatty()
        and os.environ.get("TERM", "") not in ("", "dumb")
    )

    if use_grid:
        emits = [log.add for log in logs]  # output goes to the per-job buffer
    else:
        emits = [
            (lambda p: lambda line: print(f"[{p}] {line}", flush=True))(log.title)
            for log in logs
        ]

    if use_grid:
        sys.stdout.write("\033[?25l")  # hide cursor while the grid is live
        sys.stdout.flush()
    try:
        with ThreadPoolExecutor(max_workers=args.max_jobs) as pool:
            futures = [
                pool.submit(run_build, v, prte_v, p, log, event, emit)
                for (v, prte_v, p), log, emit in zip(jobs, logs, emits)
            ]
            if use_grid:
                while any(not f.done() for f in futures):
                    sys.stdout.write(render_grid(logs))
                    sys.stdout.flush()
                    event.wait(0.2)
                    event.clear()
                sys.stdout.write(render_grid(logs))
                sys.stdout.write("\n")
                sys.stdout.flush()
    finally:
        if use_grid:
            sys.stdout.write("\033[?25h")  # show cursor
            sys.stdout.flush()

    failures = sum(1 for f in futures if not f.result())
    print(f">>> Done: {len(jobs)} builds, {failures} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
