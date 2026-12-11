"""A stand-in for an odin4 left from an earlier run: names itself odin4 (PR_SET_NAME, what
/proc/<pid>/comm shows), prints `named` and waits. The tests that start it kill it."""
import ctypes
import time

PR_SET_NAME = 15
assert ctypes.CDLL(None, use_errno=True).prctl(PR_SET_NAME, b"odin4", 0, 0, 0) == 0
print("named", flush=True)
time.sleep(60)
