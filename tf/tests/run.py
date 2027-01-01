#!/usr/bin/env python3
"""Run every TF standalone regression program in a bounded worker pool."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
TESTS = Path(__file__).resolve().parent


def run(path):
	start = time.monotonic()
	try:
		result = subprocess.run([sys.executable, "-B", str(path)], cwd=ROOT,
			capture_output=True, text=True, errors="replace", timeout=60)
		message = (result.stdout + result.stderr).strip()
		status = "PASS" if result.returncode == 0 else "SKIPPED" if result.returncode == 77 else "FAIL"
	except (OSError, subprocess.TimeoutExpired) as error:
		status, message = "FAIL", str(error)
	return status, path.name, time.monotonic()-start, message


def main():
	parser = argparse.ArgumentParser(description="Run the TF regression suite.", add_help=False)
	parser.add_argument("--h", "--help", action="help")
	parser.add_argument("--jobs", type=int, default=min(32, os.cpu_count() or 1))
	args = parser.parse_args()
	if args.jobs < 1:
		parser.error("--jobs must be positive")
	programs = sorted(path for path in TESTS.glob("*.py")
		if path.name != "run.py" and not path.name.startswith("_"))
	if not programs:
		print("[FAIL] No regression programs found.")
		return 1
	workers = min(args.jobs, len(programs))
	print(f"TF regression suite: {len(programs)} programs, {workers} workers.", flush=True)
	start = time.monotonic()
	counts = {"PASS": 0, "FAIL": 0, "SKIPPED": 0}
	failed = []
	with ThreadPoolExecutor(max_workers=workers) as pool:
		for future in as_completed([pool.submit(run, path) for path in programs]):
			status, name, elapsed, message = future.result()
			counts[status] += 1
			reason = f": {message.splitlines()[0]}" if status == "SKIPPED" and message else ""
			print(f"[{status}] {name} ({elapsed:.2f}s){reason}", flush=True)
			if status == "FAIL":
				if message:
					print(message, flush=True)
				failed.append(name)
	print(f"\n{counts['PASS']}/{len(programs)} regression programs passed; "
		f"{counts['FAIL']} failed; {counts['SKIPPED']} optional native programs skipped.")
	print(f"Total time: {time.monotonic()-start:.2f}s.")
	if failed:
		print("Failed: " + ", ".join(sorted(failed)))
	return int(bool(failed))


if __name__ == "__main__":
	sys.exit(main())
