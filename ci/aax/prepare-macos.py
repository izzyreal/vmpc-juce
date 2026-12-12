#!/usr/bin/env python3
"""Build and check a universal macOS AAX bundle before PACE signing."""

import argparse
import os
import plistlib
import re
import subprocess
import sys
from collections import deque
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
PLUGIN_NAME = "VMPC2000XL"
REQUIRED_TESTS = ("test.describe_validation", "test.data_model")
INFORMATIONAL_TEST = "test.page_table.load"


def run(command, *, cwd=ROOT, log=None):
    print("+", " ".join(map(str, command)), flush=True)
    if log is None:
        subprocess.run(command, cwd=cwd, check=True)
        return
    with log.open("w", encoding="utf-8") as stream:
        result = subprocess.run(command, cwd=cwd, stdout=stream,
                                stderr=subprocess.STDOUT, check=False)
    print(f"Build log: {log}")
    if result.returncode:
        with log.open(encoding="utf-8", errors="replace") as stream:
            print("".join(deque(stream, maxlen=80)), file=sys.stderr)
        raise RuntimeError(f"Build failed with status {result.returncode}")


def check_bundle(bundle):
    plist = bundle / "Contents/Info.plist"
    if not plist.is_file():
        raise RuntimeError(f"Missing AAX Info.plist: {plist}")
    with plist.open("rb") as stream:
        info = plistlib.load(stream)
    if info.get("CFBundlePackageType") != "TDMw":
        raise RuntimeError("Unexpected AAX bundle package type")
    executable_name = info.get("CFBundleExecutable")
    if executable_name != PLUGIN_NAME:
        raise RuntimeError(f"Unexpected AAX executable: {executable_name!r}")
    executable = bundle / "Contents/MacOS" / executable_name
    if not executable.is_file():
        raise RuntimeError(f"Missing AAX executable: {executable}")

    architectures = set(subprocess.check_output(
        ["lipo", "-archs", str(executable)], text=True).split())
    if architectures != {"arm64", "x86_64"}:
        raise RuntimeError(f"Expected arm64 and x86_64; found {sorted(architectures)}")
    print(f"AAX architectures: {', '.join(sorted(architectures))}")
    run(["codesign", "--verify", "--deep", "--strict", "--verbose=2", str(bundle)])
    print(f"AAX bundle and macOS signature verified: {bundle}")


def test_statuses(output, test_id):
    # DigiShell's exit status remains zero when an AAX test fails. Each runtest
    # returns a separate YAML-like cmd_result block with its own status.
    blocks = output.replace("\0", "\n").split("\n---\ncmd_result:\n")
    matches = []
    for block in blocks[1:]:
        body = block.split("\n...", 1)[0]
        if re.search(rf"^  id: {re.escape(test_id)}\s*$", body, re.MULTILINE):
            matches.append(re.findall(r"^\s+result_status: (\S+)\s*$", body, re.MULTILINE))
    if len(matches) != 1 or not matches[0]:
        raise RuntimeError(f"Expected one result for {test_id}, found {len(matches)}")
    return matches[0]


def validate(bundle, dsh, build_dir):
    if not dsh.is_file():
        raise RuntimeError(f"DigiShell executable not found: {dsh}")
    if '"' in str(bundle) or "\n" in str(bundle):
        raise RuntimeError("DigiShell cannot quote this bundle path")
    tests = (*REQUIRED_TESTS, INFORMATIONAL_TEST)
    commands = ["load_dish aaxval"]
    commands.extend(f'runtest [{test_id}, "{bundle}"]' for test_id in tests)
    commands.append("exit")
    print(f"+ {dsh} (running {', '.join(tests)})", flush=True)
    try:
        result = subprocess.run(
            [str(dsh)], input="\n".join(commands) + "\n", text=True,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            cwd=dsh.parent, timeout=15 * 60, check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("AAX Validator timed out after 15 minutes") from exc
    log = build_dir / "aax-validator.log"
    log.write_text(result.stdout, encoding="utf-8")
    print(f"AAX Validator log: {log}")
    failures = []
    for test_id in tests:
        try:
            statuses = test_statuses(result.stdout, test_id)
        except RuntimeError as exc:
            failures.append(str(exc))
            print(f"{test_id}: result missing or unreadable")
            continue
        passed = all(status == "E_COMPLETED_PASS" for status in statuses)
        qualifier = " (informational)" if test_id == INFORMATIONAL_TEST else ""
        print(f"{test_id}: {', '.join(statuses)}{qualifier}")
        if not passed and test_id in REQUIRED_TESTS:
            failures.append(f"{test_id}: {', '.join(statuses)}")
    if result.returncode:
        failures.append(f"DigiShell exited with status {result.returncode}")
    if failures:
        raise RuntimeError("AAX validation failed: " + "; ".join(failures))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build-dir", type=Path, default=ROOT / "build-aax/local-macos")
    parser.add_argument("--validator", type=Path,
                        default=Path(os.environ["AAX_VALIDATOR_DSH"])
                        if os.environ.get("AAX_VALIDATOR_DSH") else None,
                        help="Path to Avid's extracted CommandLineTools/dsh")
    parser.add_argument("--sdk-path", type=Path,
                        help="Existing AAX SDK; otherwise CMake fetches the pinned SDK")
    parser.add_argument("--skip-build", action="store_true",
                        help="Check the existing Release AAX bundle")
    parser.add_argument("--jobs", type=int, default=4)
    args = parser.parse_args()
    if sys.platform != "darwin":
        parser.error("This command requires macOS")
    if args.jobs < 1:
        parser.error("--jobs must be positive")
    build_dir = args.build_dir.expanduser().resolve()
    bundle = build_dir / f"vmpc2000xl_artefacts/Release/AAX/{PLUGIN_NAME}.aaxplugin"
    if not args.skip_build:
        configure = ["cmake", "-S", str(ROOT), "-B", str(build_dir), "-G", "Ninja Multi-Config",
                     "-DCMAKE_OSX_ARCHITECTURES=arm64;x86_64", "-DVMPC_ENABLE_AAX=ON",
                     "-DJUCE_COPY_PLUGIN_AFTER_BUILD=OFF", "-DVMPC_BUILD_TESTS=OFF"]
        if args.sdk_path:
            configure.append(f"-DVMPC_AAX_SDK_PATH={args.sdk_path.expanduser().resolve()}")
        run(configure)
        run(["cmake", "--build", str(build_dir), "--config", "Release",
             "--target", "vmpc2000xl_AAX", "--parallel", str(args.jobs)],
            log=build_dir / "aax-build.log")
    check_bundle(bundle)
    if args.validator:
        validate(bundle, args.validator.expanduser().resolve(), build_dir)
    else:
        print("AAX Validator skipped; pass --validator or set AAX_VALIDATOR_DSH")
    print("Local AAX preparation complete. PACE signing is a separate step.")


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError, subprocess.CalledProcessError) as error:
        print(f"error: {error}", file=sys.stderr)
        sys.exit(1)
