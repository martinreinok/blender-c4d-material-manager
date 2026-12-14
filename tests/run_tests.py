"""Run all tests against a Blender executable.

    python tests/run_tests.py "C:/Program Files/Blender Foundation/Blender 5.3/blender.exe"

The UI test opens a Blender window for about a minute (if the C4D Object Manager is checked
out next to this repository, it is loaded too and the integration with it is tested); Blender's real mouse and keyboard
input is blocked while it runs (--enable-event-simulate).  Blender's temp folder is
redirected to tests/out/tmp so your own session-recovery file (quit.blend) is untouched.
"""
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "out")


def run(blender, args, name):
    env = dict(os.environ)
    tmp = os.path.join(OUT, "tmp")
    os.makedirs(tmp, exist_ok=True)
    env["TEMP"] = env["TMP"] = env["TMPDIR"] = tmp
    print("== " + name)
    subprocess.run([blender, *args], env=env, timeout=600,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def report(path):
    if not os.path.exists(path):
        print("   no results written: " + path)
        return False
    results = json.load(open(path))["results"]
    for r in results:
        if not r["ok"]:
            print("   FAIL " + r["test"] + "  " + r["info"])
    passed = sum(r["ok"] for r in results)
    print("   %d / %d passed" % (passed, len(results)))
    return passed == len(results)


def main():
    blender = sys.argv[1] if len(sys.argv) > 1 else "blender"
    os.makedirs(OUT, exist_ok=True)
    path = os.path.join(OUT, "results.json")
    if os.path.exists(path):
        os.remove(path)
    run(blender, ["--factory-startup", "--enable-event-simulate",
                  "--python", os.path.join(HERE, "test_ui.py"), "--", OUT], "user interface")
    sys.exit(0 if report(path) else 1)


if __name__ == "__main__":
    main()
