"""Build a self-contained engine archive and verify it with every host runtime."""

from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED
import os, platform, subprocess, shutil, sys, tempfile

from notices import write_notices

root = Path.cwd()
stage = root / "bin" / "stage"
stage.mkdir(exist_ok=True, parents=True)
Path("dist").mkdir(exist_ok=True)
suffix = ".exe" if os.name == "nt" else ""
for name in ["stateright-engine", "stateright-upstream", "stateright-both", "stateright-history"]:
    package = "engine-upstream" if name == "stateright-upstream" else "engine"
    shutil.copy2(root / package / "target" / "release" / (name + suffix), stage)
os.environ["PATH"] = str(stage) + os.pathsep + os.environ["PATH"]
cp = os.pathsep.join(
    [
        "bin",
        str(
            Path.home()
            / ".m2/repository/com/google/code/gson/gson/2.13.2/gson-2.13.2.jar"
        ),
    ]
)
subprocess.run(
    [
        "javac",
        "-encoding",
        "UTF-8",
        "-cp",
        cp,
        "-d",
        "bin",
        "java/src/main/java/org/anrgusc/Stateright.java",
        "java/Lab.java",
    ],
    check=True,
)
# kotlinc is a batch file on Windows, where cmd.exe splits a bare argument at "=" or ";".
# An argument file keeps the release flag and the class path whole.
kotlinc = shutil.which("kotlinc")
Path("bin/kotlinc.args").write_text(
    '-jvm-target 17 -Xjdk-release=17 -cp "%s" -include-runtime -d bin/lab-kotlin.jar '
    "kotlin/src/main/kotlin/org/anrgusc/stateright/Stateright.kt kotlin/Lab.kt\n"
    % cp.replace("\\", "/"),
    encoding="utf-8",
)
subprocess.run([kotlinc, "-version"], check=True)
subprocess.run([kotlinc, "@bin/kotlinc.args"], check=True)
dotnet = ["--artifacts-path", "bin/csharp", "--nologo", "-v", "quiet"]
subprocess.run(["dotnet", "--version"], check=True)
subprocess.run(["dotnet", "build", "csharp/Lab", "-c", "Release", *dotnet], check=True)
hosted = [
    ["dotnet", "bin/csharp/bin/Lab/release/Lab.dll"],
    ["java", "-cp", os.pathsep.join(["bin/lab-kotlin.jar", cp]), "LabKt"],
]
if os.name != "nt":
    # The Swift client supports macOS and Linux.
    swift = ["--package-path", "swift", "--scratch-path", "bin/swift", "-c", "release"]
    subprocess.run(["swift", "--version"], check=True)
    subprocess.run(["swift", "build", *swift, "--product", "Lab"], check=True)
    hosted.append(["bin/swift/release/Lab"])
for cmd in [[str(root / "bin" / (f + suffix))] for f in ["lab", "lab-c", "lab-cpp"]] + [
    ["java", "-cp", cp, "Lab"],
    ["python", "python/lab.py"],
    ["node", "javascript/lab.js"],
    *hosted,
]:
    for bug in ["0", "1"]:
        line = subprocess.check_output(
            [*cmd, "commit", "both", bug], timeout=45, text=True
        )
        print(cmd[-1] if cmd in hosted else cmd[0], line.strip())
        if ("safe=" + ("Verified" if bug == "0" else "Violated")) not in line:
            raise ValueError(line)
arch = {"amd64": "x86_64", "aarch64": "arm64"}.get(
    platform.machine().lower(), platform.machine().lower()
)
system = {"Darwin": "macos"}.get(platform.system(), platform.system().lower())
archive = Path(f"dist/stateright-{system}-{arch}.zip")
with ZipFile(archive, "w", ZIP_DEFLATED) as out:
    for f in sorted(stage.glob("stateright-*")):
        out.write(f, f.name)
    for d in ["engine", "engine-upstream"]:
        out.write(d + "/Cargo.lock", d + "/Cargo.lock")
    out.write("README.md")
    out.write("LICENSE")
    write_notices(out)

# Exercise the same bytes users extract from the ZIP, not a source-tree fallback.
with tempfile.TemporaryDirectory() as directory:
    extracted = Path(directory)
    with ZipFile(archive) as bundle:
        for executable in ("stateright-engine", "stateright-upstream"):
            path = Path(bundle.extract(executable + suffix, extracted))
            if not suffix:
                path.chmod(0o755)
    env = dict(os.environ, PATH=str(extracted) + os.pathsep + os.defpath)
    subprocess.run(
        [sys.executable, str(root / "tests" / "ctlstar.py"), "--smoke"],
        cwd=extracted,
        env=env,
        timeout=90,
        check=True,
    )
