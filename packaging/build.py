"""Build the release executable for the current x86-64 operating system."""

import argparse
from hashlib import sha256
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
from urllib.request import urlopen


ROOT = Path(__file__).resolve().parent.parent
DESTINATION = ROOT / "dist" / "release"
APPIMAGE = (
    "https://github.com/AppImage/appimagetool/releases/download/1.9.1/appimagetool-x86_64.AppImage",
    "ed4ce84f0d9caff66f50bcca6ff6f35aae54ce8135408b3fa33abfc3cb384eb0",
)
LIBUSB = (
    "https://github.com/libusb/libusb/releases/download/v1.0.30/libusb-1.0.30.7z",
    "7fb1dfec805b97983763d7d0ae244320da12add1003d4249c96cc4d586398c79",
)
LIBWDI_REVISION = "9b23b82a2dd1cbffc16d46c212f92c6bf8c0c602"  # v1.5.1
LIBWDI = (
    f"https://codeload.github.com/pbatard/libwdi/tar.gz/{LIBWDI_REVISION}",
    "a65be68e20f0db155c98fa57f7748088165b2a8d0c19c2968e01c9ea5b2dfe4e",
)
WDK_REDIST = (
    "https://go.microsoft.com/fwlink/p/?LinkID=253170",
    "29314207814ce9d5d73695f7e9239539cf37c79e750b9d5ea5a5ef5487a583d6",
)


def download(url, destination, digest=None):
    if not destination.is_file():
        with urlopen(url, timeout=45) as response:
            data = response.read()
        if digest is not None and sha256(data).hexdigest() != digest:
            raise ValueError(f"Unexpected SHA-256 for {url}")
        destination.write_bytes(data)
    if digest is not None and sha256(destination.read_bytes()).hexdigest() != digest:
        raise ValueError(f"Unexpected SHA-256 for {destination}")


def prepare_libusb(work, override):
    if override:
        return override.resolve(strict=True)
    if sys.platform == "win32":
        archive = work / "libusb.7z"
        download(LIBUSB[0], archive, LIBUSB[1])
        seven_zip = shutil.which("7z") or r"C:\Program Files\7-Zip\7z.exe"
        subprocess.run([seven_zip, "e", "-aoa", f"-o{work}", str(archive),
                        "VS2022/MS64/dll/libusb-1.0.dll"], check=True)
        return work / "libusb-1.0.dll"
    for directory in (Path("/usr/lib/x86_64-linux-gnu"), Path("/usr/lib64")):
        if (library := directory / "libusb-1.0.so.0").is_file():
            return library
    raise ValueError("Install libusb 1.0 or specify --libusb.")


def prepare_winusb(work, notices):
    archive = work / "libwdi.tar.gz"
    download(LIBWDI[0], archive, LIBWDI[1])
    source = work / f"libwdi-{LIBWDI_REVISION}"
    shutil.unpack_archive(archive, work)
    wdk = work / "wdk"
    files = list(wdk.glob("**/redist/wdf/x64/winusbcoinstaller2.dll"))
    if not files:
        msi = work / "wdk-redist.msi"
        download(WDK_REDIST[0], msi, WDK_REDIST[1])
        subprocess.run(["msiexec", "/a", str(msi), "/qn", f"TARGETDIR={wdk}"], check=True)
        files = list(wdk.glob("**/redist/wdf/x64/winusbcoinstaller2.dll"))
    if len(files) != 1:
        raise RuntimeError("Could not locate the extracted WinUSB redistributables.")
    kits = files[0].parents[3]

    # The upstream VS example already builds libwdi and its embedded installers.
    # Only the WinUSB redistributables are needed by this application.
    config = source / "msvc" / "config.h"
    contents = config.read_text(encoding="utf-8")
    contents = re.sub(r'(?m)^#define WDK_DIR .*$', f"#define WDK_DIR {json.dumps(kits.as_posix())}", contents)
    contents = re.sub(r"(?m)^#ifndef LIBUSB[0K]_DIR\n#define [^\n]+\n#endif\n", "", contents)
    config.write_text(contents, encoding="utf-8")
    shutil.copy2(ROOT / "packaging" / "efa_winusb.c", source / "examples" / "wdi-simple.c")
    subprocess.run(["msbuild", "libwdi.sln", r"/t:examples\wdi-simple", "/m", "/p:Configuration=Release",
                    "/p:Platform=x64"], cwd=source, check=True)
    helper = work / "efa-winusb.exe"
    shutil.copy2(source / "x64" / "Release" / "examples" / "wdi-simple.exe", helper)
    subprocess.run([str(helper), "--self-test"], check=True, timeout=30)
    shutil.copy2(source / "COPYING", notices / "libwdi.txt")
    return helper


def prepare_notices(work):
    notices = work / "licenses"
    notices.mkdir(exist_ok=True)
    shutil.copy2(ROOT / "LICENSE", notices / "EFA-Linker-Manager.txt")
    shutil.copy2(ROOT / "packaging" / "THIRD_PARTY.md", notices)
    for license_file in (ROOT / "packaging" / "licenses").glob("*.txt"):
        shutil.copy2(license_file, notices)
    for name in ("PySide6-Essentials", "shiboken6", "altgraph"):
        package = importlib.metadata.distribution(name)
        for file in package.files or ():
            if file.name.upper().startswith(("COPYING", "LICENSE", "NOTICE")):
                origin = package.locate_file(file)
                if origin.is_file():
                    shutil.copy2(origin, notices / f"{name}-{file.name}")
    python_license = Path(sys.base_prefix) / "LICENSE.txt"
    if not python_license.is_file() and sys.platform.startswith("linux"):
        python_license = Path(f"/usr/share/doc/python{sys.version_info.major}.{sys.version_info.minor}/copyright")
    if python_license.is_file():
        shutil.copy2(python_license, notices / "Python.txt")
    else:
        download(
            "https://raw.githubusercontent.com/python/cpython/"
            f"v{platform.python_version()}/LICENSE",
            notices / "Python.txt",
        )
    return notices


def freeze(work, libusb, notices, windows, winusb=None):
    python = sys.executable
    command = [
        python, "-m", "PyInstaller", "--clean", "--noconfirm", "--name", "efa-linker",
        "--workpath", str(work / "pyinstaller"), "--distpath", str(work / "dist"),
        "--specpath", str(work), "--add-binary", f"{libusb}:.",
    ]
    if windows:
        command += ["--onefile", "--windowed", "--icon", str(ROOT / "assets" / "efa-linker.ico")]
        command += ["--add-data", f"{winusb}:."]
    else:
        command += ["--onedir"]
    for path, target in (
        (ROOT / "assets" / "flags", "assets/flags"), (ROOT / "assets" / "efa-linker.png", "assets"),
        (ROOT / "locales", "locales"), (ROOT / "firmware" / "fx1.ihx", "firmware"),
        (ROOT / "firmware" / "menu.rom", "firmware"), (notices, "licenses"),
    ):
        command += ["--add-data", f"{path}:{target}"]
    environment = dict(os.environ, PYINSTALLER_CONFIG_DIR=str(work / "cache"))
    subprocess.run([*command, str(ROOT / "efa_manager.py")], cwd=ROOT, check=True, env=environment)


def make_appimage(work, destination, version):
    appdir = work / "EFA-Linker.AppDir"
    if appdir.exists():
        shutil.rmtree(appdir)
    (appdir / "usr").mkdir(parents=True)
    shutil.copytree(work / "dist" / "efa-linker", appdir / "usr" / "bin", symlinks=True)
    for file in ("AppRun", "efa-linker.desktop"):
        shutil.copy2(ROOT / "packaging" / file, appdir)
    (appdir / "AppRun").chmod(0o755)
    configuration = appdir / "usr" / "share" / "efa-linker"
    configuration.mkdir(parents=True)
    shutil.copy2(ROOT / "packaging" / "fonts.conf", configuration)
    shutil.copy2(ROOT / "assets" / "efa-linker.png", appdir)
    shutil.copy2(ROOT / "70-efa-linker.rules", appdir)
    tool = work / "appimagetool"
    download(APPIMAGE[0], tool, APPIMAGE[1])
    tool.chmod(0o755)
    # Reuse the type 2 runtime in the pinned AppImage tool.
    offset = int(subprocess.check_output([tool, "--appimage-offset"], text=True).strip())
    runtime = work / "runtime-x86_64"
    runtime.write_bytes(tool.read_bytes()[:offset])
    environment = dict(os.environ, ARCH="x86_64", VERSION=version, APPIMAGE_EXTRACT_AND_RUN="1")
    subprocess.run([tool, "--no-appstream", "--runtime-file", runtime, appdir, destination],
                   check=True, env=environment)


def smoke_test(artifact, work):
    result = work / "self-test.txt"
    result.unlink(missing_ok=True)
    environment = dict(os.environ, QT_QPA_PLATFORM="offscreen", APPIMAGE_EXTRACT_AND_RUN="1",
                       XDG_CACHE_HOME=str(work / "smoke-cache"))
    result_code = subprocess.run([artifact, "--self-test", result], timeout=100, env=environment).returncode
    output = result.read_text(encoding="utf-8") if result.is_file() else ""
    print(output, end="", flush=True)
    if result_code or not output.startswith("OK\n"):
        raise RuntimeError(f"Packaged application failed its smoke test (exit {result_code}).")
    expected = [
        f"{sha256((ROOT / 'firmware' / name).read_bytes()).hexdigest()} {name}"
        for name in ("fx1.ihx", "menu.rom")
    ]
    if output.splitlines()[1:] != expected:
        raise RuntimeError("The packaged firmware or menu differs from the source tree.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("version", help="release version, for example v0.1.0")
    parser.add_argument("--libusb", type=Path, help="use a compatible replacement libusb shared library")
    args = parser.parse_args()
    if not re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+", args.version):
        parser.error("version must be in the form v0.1.0")
    if platform.machine().lower() not in {"x86_64", "amd64"} or sys.platform not in {"win32", "linux"}:
        parser.error("build on Linux x86-64 or Windows x64")
    windows = sys.platform == "win32"
    target = "windows" if windows else "linux"
    work = ROOT / "build" / f"release-{target}"
    work.mkdir(parents=True, exist_ok=True)
    DESTINATION.mkdir(parents=True, exist_ok=True)
    libusb = prepare_libusb(work, args.libusb)
    notices = prepare_notices(work)
    winusb = prepare_winusb(work, notices) if windows else None
    freeze(work, libusb, notices, windows, winusb)

    name = f"EFA-Linker-Manager-{args.version}-{target}-x86_64"
    artifact = DESTINATION / (f"{name}.exe" if windows else f"{name}.AppImage")
    if windows:
        shutil.copy2(work / "dist" / "efa-linker.exe", artifact)
    else:
        make_appimage(work, artifact, args.version)
        shutil.make_archive(str(DESTINATION / "Third-Party-Notices"), "zip", notices)
    smoke_test(artifact, work)
    print(artifact)


if __name__ == "__main__":
    main()
