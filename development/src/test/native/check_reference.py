"""Test the native implementation without any installed Bridge or user profiles."""
from io import BytesIO
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from zipfile import ZipFile

here = Path(__file__).resolve().parent
root = here.parents[3]
sys.path.insert(0, str(root / "development/tools"))
import pack_research


# Independent of the active installation and of what is checked out for the
# older Python release. This is the version with model provenance, not 2.7.0.
REFERENCE = "44cd2a7dcf9e2b7cfab93cfedc1c55c18efe38f5"


def python_reference(autotest):
    prefix = "development/src/main/"
    folder = prefix + "mo2aibridge_research/"
    contents = subprocess.check_output(
        ["git", "--no-replace-objects", "--no-optional-locks", "-C", str(root),
         "archive", "--format=zip", REFERENCE, folder],
        env=dict(os.environ, GIT_NO_LAZY_FETCH="1"))
    output = pack_research.shared_readers(autotest)
    with ZipFile(BytesIO(contents)) as archive:
        for subdirectory, modules in (("", pack_research.SOURCES), ("compatibility/", pack_research.COMPATIBILITY)):
            for module in modules:
                name = folder + subdirectory + module + ".py"
                output[name.removeprefix(prefix)] = archive.read(name)
    return output


def exercise(autotest):
    native = root / "target/native"
    worker = root / "target/native-research/research_worker.exe"
    reference = python_reference(autotest)
    with tempfile.TemporaryDirectory(dir=root / "target", prefix="native-reference-") as name:
        sample = Path(name)
        for path, raw in reference.items():
            target = sample / "plugins" / pack_research.FOLDER / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(raw)
        # The order oracle is test-only. Bind it to the same upstream Git
        # revision as the readers. Keep it out of the measured worker tree.
        package = sample / 'oracle' / 'skyrim_autotest'
        package.mkdir(parents=True)
        for module in ('__init__', 'mo2_profile'):
            (package / (module + '.py')).write_bytes(reference['mo2_readers/' + module + '.py'])
        pin = pack_research.PIN
        for module in ('copied_profile', 'profile_cache', 'storage'):
            blob = pin['revision'] + ':' + pin['directory'] + '/' + module + '.py'
            raw = subprocess.check_output(
                ['git', '--no-replace-objects', '--no-optional-locks', '-C', str(autotest), 'show', blob],
                env=dict(os.environ, GIT_NO_LAZY_FETCH='1'))
            (package / (module + '.py')).write_bytes(raw)
        env = dict(os.environ, TMP=name, TEMP=name)
        for program, arguments in (
            ("compare_selection", [native / "order_probe.exe", package.parent]),
            ("compare_http", [native / "http.exe"]),
            ("compare_operations", [native / "operation_server.exe"]),
            ("compare_worker", [worker, sample, "--fixtures-only"]),
            ("compare_session", [worker, sample, "--fixtures"]),
        ):
            subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", here / (program + ".py"),
                            *arguments], env=env, check=True, timeout=240)


if __name__ == "__main__":
    exercise(Path(sys.argv[1]).resolve(strict=True))
