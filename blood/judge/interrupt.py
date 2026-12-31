"""Send Ctrl-C only to a new process group running podio and an inert capture double."""

import os
import select
import signal
import subprocess
import sys
import tempfile
from pathlib import Path

# No audio devices or ffmpeg binaries are available to the commands under test.
PROGRAM = '''import signal
import sys
from pathlib import Path

if "-devices" in sys.argv:
    print(" D  openal    capture")
elif "-list_devices" in sys.argv:
    print("List of OpenAL capture devices:\\n[AL]    Simulated device")
else:
    def stopped(signum, frame):
        Path(sys.argv[-1]).write_bytes(b"mock finished")
        sys.exit(255)
    signal.signal(signal.SIGINT, stopped)
    print("ready", flush=True)
    signal.alarm(10)
    signal.pause()
'''


def run(cmd, root, fake):
    env = dict(os.environ, PATH=str(fake.parent), PODIO_FFMPEG=str(fake))
    root.mkdir()
    with subprocess.Popen([*cmd, "bumper"], cwd=root, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          start_new_session=True) as proc:
        ready, _, _ = select.select([proc.stdout], [], [], 5)
        assert ready and proc.stdout.readline() == b"ready\n"
        os.killpg(proc.pid, signal.SIGINT)
        out, err = proc.communicate(timeout=10)
        return proc.returncode, out, err, (root / "bumper.wav").read_bytes()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(dir="out") as tmp:
        work = Path(tmp).resolve()
        stub = work / "fake-ffmpeg"
        stub.write_text(f"#!{sys.executable}\n" + PROGRAM)
        stub.chmod(0o700)
        old = run([sys.executable, "-m", "podio"], work / "old", stub)
        new = run([Path("out/podio").resolve()], work / "new", stub)
        assert old == new and old[0] == 0, (old, new)
        print("interrupt: exit code, stdout, stderr and finished mock file matched")
