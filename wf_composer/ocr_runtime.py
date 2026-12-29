"""Resolve the Python minor version declared by an OCR project's Dockerfile."""

import os
import string
import subprocess
import sys
from pathlib import Path

_VERSION = "import sys; print('%d.%d' % sys.version_info[:2])"


def _minor(version):
    major, _, minor = version.partition(".")
    return major == "3" and 1 <= len(minor) <= 2 and minor.isascii() and minor.isdecimal()


def _name(value):
    return value and all(c.isalnum() or c in "._-" for c in value)


def _python_tag(image):
    image = image.removeprefix("docker.io/").removeprefix("library/")
    if not image.startswith("python:"):
        return None
    tag, at, digest = image[7:].partition("@")
    if at and (not digest.startswith("sha256:") or len(digest) != 71
               or any(c not in string.hexdigits for c in digest[7:])):
        return None
    version, dash, variant = tag.partition("-")
    if dash and not _name(variant):
        return None
    parts = version.split(".")
    if len(parts) == 3 and parts[-1].isascii() and parts[-1].isdecimal():
        parts.pop()
    minor = ".".join(parts)
    return minor if _minor(minor) else None


def docker_python(folder):
    """Read literal base images only. Never expand ARG, shell or Docker expressions."""
    path = folder / "Dockerfile"
    if not path.is_file() or path.resolve() != path or path.stat().st_nlink != 1:
        return None
    versions = set()
    for line in path.read_text("utf-8-sig", errors="replace").splitlines():
        terms = line.lower().split()
        if not terms or terms.pop(0) != "from":
            continue
        if terms and terms[0].startswith("--platform=") and terms[0] != "--platform=":
            terms.pop(0)
        if len(terms) == 3 and terms[1] == "as" and _name(terms[2]):
            terms = terms[:1]
        if len(terms) != 1 or "$" in terms[0]:
            return None
        image = terms[0]
        if image.rpartition("/")[2].partition("@")[0].partition(":")[0] == "python":
            version = _python_tag(image)
            if version is None:
                return None
            versions.add(version)
    return next(iter(versions)) if len(versions) == 1 else None


def _installed(version):
    yield Path(getattr(sys, "_base_executable", None) or sys.executable)
    if os.name != "nt":
        for folder in ("/usr/bin", "/usr/local/bin", "/opt/homebrew/bin"):
            yield Path(folder) / ("python" + version)
        return
    import winreg

    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(hive, rf"Software\Python\PythonCore\{version}\InstallPath") as key:
                yield Path(winreg.QueryValue(key, None)) / "python.exe"
        except OSError:
            continue
    local = os.environ.get("LOCALAPPDATA")
    if local:
        yield Path(local) / "Python" / f"pythoncore-{version}-64" / "python.exe"
        yield Path(local) / "Programs" / "Python" / ("Python" + version.replace(".", "")) / "python.exe"


def installed_python(root, version):
    """Probe only local installations, never PATH, the checkout or a launcher."""
    if not _minor(version):
        raise ValueError("Недопустимая версия Python.")
    root = root.resolve()
    for candidate in _installed(version):
        if not candidate.is_absolute() or candidate.drive.startswith("\\") or candidate.is_relative_to(root):
            continue
        try:
            path = candidate.resolve(strict=True)
            if path.drive.startswith("\\") or path.is_relative_to(root) or not path.is_file():
                continue
            result = subprocess.run([str(path), "-I", "-S", "-c", _VERSION], cwd=path.parent,
                                    capture_output=True, timeout=10, check=False)
        except (OSError, subprocess.TimeoutExpired):
            continue
        if result.returncode == 0 and result.stdout.strip() == version.encode():
            return str(path)
    raise ValueError(f"Dockerfile проекта OCR требует Python {version}. Установите эту версию локально "
                     "и повторите проверку. Автоматическая установка отключена.")
