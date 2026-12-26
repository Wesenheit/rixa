import pytest


def pytest_addoption(parser):
    parser.addoption(
        "--nprocs",
        action="store",
        default="10",
        help="Number of MPI processes to spawn for isolated tests",
    )
    parser.addoption(
        "--nprocs-gpu",
        action="store",
        default="1",
        help="Number of MPI processes to spawn for isolated tests (GPU)",
    )
    parser.addoption(
        "--launcher",
        action="store",
        default="mpirun",
        choices=["mpirun", "prterun"],
        help="MPI launcher binary to use for spawning worker processes",
    )


@pytest.fixture
def nprocs(request):
    return request.config.getoption("--nprocs")


@pytest.fixture
def nprocs_gpu(request):
    return request.config.getoption("--nprocs-gpu")


@pytest.fixture
def launcher(request):
    return request.config.getoption("--launcher")
