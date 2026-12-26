import os
import shutil
import subprocess
import sys
import tempfile
import uuid

import nox

PMIX_PRTE_IMAGES = {
    "pmix5.0.9+prte3.0.9": "ghcr.io/wesenheit/manylinux-pmix:5.0.9-x86_64",
    "pmix5.0.12+prte3.0.13": "ghcr.io/wesenheit/manylinux-pmix:5.0.12-x86_64",
    "pmix7.0.0rc3+prte5.0.0rc3": "ghcr.io/wesenheit/manylinux-pmix:7.0.0rc3-x86_64",
}

TORCH_VERSIONS = [
    "2.9",
    "2.10",
    "2.11",
    "2.12",
    "2.13",
    "2.14",
    "2.15",
    "2.16",
]
JAX_VERSIONS = ["0.10.2"]
PYTHONS = ["cp311", "cp314t"]


def _cleanup_stale_containers(session):
    """Remove containers left behind by previously interrupted (Ctrl+C) nox runs."""
    result = subprocess.run(
        ["docker", "ps", "-aq", "--filter", "name=rixa-test-"],
        capture_output=True,
        text=True,
    )
    for cid in result.stdout.strip().splitlines():
        if cid:
            session.log(f"Removing stale container {cid[:12]}")
            subprocess.run(["docker", "rm", "-f", cid], capture_output=True)


@nox.parametrize("pmix", sorted(PMIX_PRTE_IMAGES))
@nox.parametrize("torch", TORCH_VERSIONS)
@nox.parametrize("jax", JAX_VERSIONS)
@nox.parametrize("python", PYTHONS)
@nox.session(name="tests", python=False)
def tests(session, pmix, torch, jax, python):
    """Run the test suite inside the PMIx+PRRTE container,
    against the installed wheel."""

    image = PMIX_PRTE_IMAGES[pmix]
    if python.endswith("t"):
        py = f"/opt/python/{python[:-1]}-{python}/bin/python"
    else:
        py = f"/opt/python/{python}-{python}/bin/python"
    session.log(f"Running in {image}")

    silent = os.environ.get("NOX_SILENT", "").lower() in (
        "1",
        "true",
        "yes",
    )
    if silent:
        session.log("Silent mode")

    pip_cache_volume = "rixa-pip-cache"

    src_staging = tempfile.mkdtemp(prefix="rixa-src-")
    shutil.copytree(
        os.getcwd(),
        src_staging,
        dirs_exist_ok=True,
        ignore=shutil.ignore_patterns(
            ".git", ".pixi", ".pip-cache", "__pycache__", "*.sif", ".tox"
        ),
    )
    for root, dirs, files in os.walk(src_staging):
        for d in dirs:
            os.chmod(os.path.join(root, d), 0o755)
        for f in files:
            os.chmod(os.path.join(root, f), 0o644)
    os.chmod(src_staging, 0o755)

    container_name = f"rixa-test-{pmix.replace('+', '-')}-{torch}-jax{jax}-{python}-{uuid.uuid4().hex[:8]}"
    _cleanup_stale_containers(session)

    session.run(
        "docker",
        "run",
        "--rm",
        "--name",
        container_name,
        "--stop-timeout",
        "5",
        "-t",
        "-e",
        f"TORCH_VERSION={torch}",
        "-e",
        f"JAX_VERSION={jax}",
        "-e",
        "PIP_CACHE_DIR=/tmp/pip-cache",
        "-e",
        "LIBRARY_PATH=/opt/pmix/lib",
        "-e",
        "CPATH=/opt/pmix/include",
        "-e",
        "LD_LIBRARY_PATH=/opt/pmix/lib:/opt/prte/lib",
        "-e",
        "PATH=/opt/prte/bin:/opt/pmix/bin:/opt/rh/gcc-toolset-14/root/usr/bin:/usr/local/bin:/usr/bin:/bin",
        "-e",
        "PRTE_ALLOW_RUN_AS_ROOT=1",
        "-e",
        "PRTE_ALLOW_RUN_AS_ROOT_CONFIRM=1",
        "-v",
        f"{src_staging}:/src:z",
        "-v",
        f"{pip_cache_volume}:/tmp/pip-cache:z",
        "-w",
        "/src",
        image,
        "bash",
        "-euc",
        f"""
        {py} -m venv /tmp/venv
        /tmp/venv/bin/pip install -q --upgrade pip
        /tmp/venv/bin/pip install -q --progress-bar on ninja numpy
        /tmp/venv/bin/pip install --progress-bar on 'torch=={torch}.*' --index-url https://download.pytorch.org/whl/cpu
        /tmp/venv/bin/pip install --progress-bar on 'jax=={jax}.*' 'jaxlib=={jax}.*'
        /tmp/venv/bin/pip install --progress-bar on pytest
        /tmp/venv/bin/pip install --progress-bar on --no-build-isolation /src
        /tmp/venv/bin/python -c 'import rixa; print("rixa at:", rixa.__file__)'
        /tmp/venv/bin/pytest -v -s -m cpu /src/tests --launcher prterun
        """,
        external=True,
        silent=silent,
    )

    shutil.rmtree(src_staging, ignore_errors=True)
