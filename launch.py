"""Install the local research environment if needed, then start Q-Meter."""
from pathlib import Path
import os
import subprocess
import sys
import venv

ROOT = Path(__file__).resolve().parent
LOG = ROOT / "Q-Meter-startup.log"
ENV = {**os.environ, "PYTHONUTF8": "1", "PYTHONUNBUFFERED": "1"}


def main():
    with LOG.open("w", encoding="utf-8") as log:
        def write(text):
            print(text, flush=True)
            log.write(text + "\n")
            log.flush()

        def run(*command):
            with subprocess.Popen(command, cwd=ROOT, env=ENV, stdout=subprocess.PIPE,
                                  stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                                  errors="replace") as process:
                for line in process.stdout:
                    write(line.rstrip("\n"))
                return process.wait()

        try:
            write("Q-Meter 2.0 | Python " + sys.version.split()[0])
            if not (3, 11) <= sys.version_info[:2] <= (3, 14):
                raise RuntimeError("Install Python 3.11–3.14 and try again.")
            folder = ROOT / ".venv"
            interpreter = folder / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
            if not interpreter.exists():
                write("Creating the Q-Meter Python environment…")
                venv.EnvBuilder(with_pip=True).create(folder)

            probe = ("import engine; assert engine.run_case(4)['bytes'] == 9152")
            if run(str(interpreter), "-c", probe):
                write("Installing requirements into the application environment…")
                if run(str(interpreter), "-m", "pip", "install", "-r", str(ROOT / "requirements.txt")):
                    raise RuntimeError("Dependency installation failed. The error is recorded above.")
                if run(str(interpreter), "-c", probe):
                    raise RuntimeError("The ML-KEM/ML-DSA startup check failed after installation.")
            return run(str(interpreter), "app.py", "--open", "--fallback-port")
        except (OSError, RuntimeError, subprocess.SubprocessError) as error:
            write(f"Startup error: {error}")
            return 1


if __name__ == "__main__":
    raise SystemExit(main())
