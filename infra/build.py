"""Package the three deployable artifacts into build/cdk/ for the CDK stack.

  tools.zip    src/*.py + lambda_tools.py + anthropic, requests          -> tools Lambda
  inbox.zip    src/*.py + infra/lambdas/*.py + bedrock-agentcore          -> inbox API and live-ingest Lambdas
  runtime.zip  main.py + agent_prompt.py + strands, AgentCore SDK, mcp   -> AgentCore Runtime

Dependencies are Linux arm64 wheels for Python 3.13 (Lambda arm64 and AgentCore Runtime). Uses uv when it
is on PATH, else pip. Every run starts from a clean directory so a deleted source file never ships.

  .venv/bin/python infra/build.py
"""
from pathlib import Path
import shutil, subprocess, sys, zipfile

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "build" / "cdk"

ARTIFACTS = {
    "tools": {"files": ["src/*.py", "lambda_tools.py"], "deps": ["anthropic", "requests"]},
    "inbox": {"files": ["src/*.py", "infra/lambdas/*.py"], "deps": ["bedrock-agentcore"]},
    "runtime": {"files": ["main.py", "agent_prompt.py"], "deps": ["bedrock-agentcore", "strands-agents", "mcp", "requests"]},
}


def install(deps, target):
    uv = shutil.which("uv")
    if uv:
        cmd = [uv, "pip", "install", "--python-platform", "aarch64-manylinux2014", "--python-version", "3.13",
               "--target", str(target), "--only-binary=:all:", *deps]
    else:
        cmd = [sys.executable, "-m", "pip", "install", "--quiet", "--platform", "manylinux2014_aarch64",
               "--implementation", "cp", "--python-version", "3.13", "--only-binary=:all:",
               "--target", str(target), *deps]
    subprocess.run(cmd, check=True)


def build(name, spec):
    stage = OUT / name
    shutil.rmtree(stage, ignore_errors=True)
    stage.mkdir(parents=True)
    if spec["deps"]:
        install(spec["deps"], stage)
    for pattern in spec["files"]:
        matches = sorted(ROOT.glob(pattern))
        if not matches:
            raise FileNotFoundError(f"no files match {pattern}")
        for f in matches:
            shutil.copy2(f, stage / f.name)
    zip_path = OUT / f"{name}.zip"
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(stage.rglob("*")):
            if f.is_file() and "__pycache__" not in f.parts:
                z.write(f, f.relative_to(stage))
    print(f"{zip_path.relative_to(ROOT)}  {zip_path.stat().st_size / 1e6:.1f} MB")
    return zip_path


def main(names=None):
    OUT.mkdir(parents=True, exist_ok=True)
    for name in names or ARTIFACTS:
        build(name, ARTIFACTS[name])


if __name__ == "__main__":
    main(sys.argv[1:] or None)
