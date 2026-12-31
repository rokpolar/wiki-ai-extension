import argparse, subprocess, os, sys, time
from pathlib import Path
import hw_profile as hw


def main():
    parser = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    parser.add_argument("--device", choices=hw.BACKENDS, default="auto")
    parser.add_argument("--print-profile", action="store_true")
    args, rest = parser.parse_known_args()
    profile = hw.detect(args.device)
    print(profile, flush=True)
    if args.print_profile and not rest:
        return
    cmd = (
        hw.blender()
        + [
            "-b",
            "--factory-startup",
            "--python-exit-code",
            "1",
            "-P",
            str(Path(__file__).with_name("cycles_studio_rig_xplat.py").resolve()),
            "--",
        ]
        + rest
    )
    with hw.lock():
        for attempt in range(3):
            env = hw.environment(profile)
            print("Cycles state override:", profile["states"] or "unset", flush=True)
            if attempt:
                env["XPLAT_RETRY"] = "1"
            start = time.monotonic()
            if hw.platform.system() == "Darwin" and os.getenv("XPLAT_TIME"):
                prefix = ["/usr/bin/time", "-l"]
            else:
                prefix = []
            flags = subprocess.BELOW_NORMAL_PRIORITY_CLASS if os.name == "nt" else 0
            with subprocess.Popen(
                prefix + cmd + ["--device", profile["backend"]],
                env=env,
                creationflags=flags,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                errors="replace",
            ) as child:
                if not flags:
                    os.setpriority(os.PRIO_PROCESS, child.pid, 5)
                failed = done = False
                for line in child.stdout:
                    print(line, end="", flush=True)
                    failed |= bool(hw.FAILURE.search(line))
                    done |= line.startswith("RIG_REPORT ")
            print(
                "wall",
                round(time.monotonic() - start, 3),
                "exit",
                child.returncode,
                flush=True,
            )
            if (
                not child.returncode
                and not failed
                and (done or "--regrade" in rest or "--help" in rest)
            ):
                return
            if profile["backend"] == "cpu":
                raise SystemExit(1)
            device = (
                "cpu"
                if attempt
                else ("cuda" if profile["backend"] == "optix" else profile["backend"])
            )
            # Preserve automatic APU exclusions when retrying HIP.
            if device == "hip" and args.device == "auto":
                device = "auto"
            profile = hw.detect(device, retry=True)


if __name__ == "__main__":
    main()
