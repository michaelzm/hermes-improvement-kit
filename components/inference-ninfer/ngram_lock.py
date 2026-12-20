#!/usr/bin/env python3
"""Lock Qwen4's n-gram table in RAM, with a safety valve (sidecar of the ninfer-all Qwen4 server).

Why: ninfer-all reads the table's rows from its file through the page cache (--ngram-residency disk,
buffered reads). On a slow system disk (the reference machine: a DRAM-less SATA SSD) other file reads (nightly backup,
Paperless) would push cold table pages out; uncached, decode drops from ~230 to ~80 tok/s. mlock() keeps the file's pages in the page cache, where the server's
reads find them. (ninfer-all's own --ngram-residency ram --ngram-lock has no safety valve.)

Safety valve: if MemAvailable falls below UNLOCK_BELOW while locked, the table is unlocked (pages stay
cached but become evictable) so other programs are not starved or OOM-killed. It re-locks after a
cooldown once there is room for the table plus RELOCK_HEADROOM.

Runs as a sidecar container (CAP_IPC_LOCK, memlock unlimited); see compose.yaml, service ngram-lock.
"""
import ctypes, ctypes.util, mmap, os, sys, time

TABLE = os.environ["TABLE"]      # path of the table file inside the container
GIB = 1 << 30
UNLOCK_BELOW = float(os.environ.get("UNLOCK_BELOW_GIB", "1.0")) * GIB
RELOCK_HEADROOM = float(os.environ.get("RELOCK_HEADROOM_GIB", "3.0")) * GIB
COOLDOWN = int(os.environ.get("RELOCK_COOLDOWN_S", "600"))
INTERVAL = 5

libc = ctypes.CDLL(ctypes.util.find_library("c"), use_errno=True)
libc.mmap.restype = ctypes.c_void_p
libc.mmap.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_long]
libc.mlock.argtypes = libc.munlock.argtypes = [ctypes.c_void_p, ctypes.c_size_t]


def log(msg):
    print(time.strftime("%Y-%m-%d %H:%M:%S"), msg, flush=True)


def mem_available():
    with open("/proc/meminfo") as f:
        for line in f:
            if line.startswith("MemAvailable:"):
                return int(line.split()[1]) * 1024
    return 0


while not os.path.exists(TABLE):
    log(f"waiting for {TABLE}")
    time.sleep(30)

size = os.path.getsize(TABLE)
fd = os.open(TABLE, os.O_RDONLY)
addr = libc.mmap(None, size, mmap.PROT_READ, mmap.MAP_SHARED, fd, 0)
if addr in (None, ctypes.c_void_p(-1).value):
    sys.exit(f"mmap failed: errno {ctypes.get_errno()}")

locked = False
unlocked_at = 0.0


def lock():
    global locked
    t = time.time()
    if libc.mlock(addr, size) != 0:
        log(f"mlock failed: {os.strerror(ctypes.get_errno())}")
        return
    locked = True
    log(f"locked {size / GIB:.1f} GiB in RAM in {time.time() - t:.0f}s; MemAvailable now {mem_available() / GIB:.1f} GiB")


def unlock(reason):
    global locked, unlocked_at
    libc.munlock(addr, size)
    locked, unlocked_at = False, time.time()
    log(f"UNLOCKED ({reason}); table stays cached but is evictable")


if mem_available() - size < UNLOCK_BELOW:
    log(f"only {mem_available() / GIB:.1f} GiB available, not enough to lock {size / GIB:.1f} GiB; will retry")
    unlocked_at = time.time()
else:
    lock()

while True:
    time.sleep(INTERVAL)
    avail = mem_available()
    if locked and avail < UNLOCK_BELOW:
        unlock(f"MemAvailable {avail / GIB:.2f} GiB < {UNLOCK_BELOW / GIB:.1f} GiB")
    elif not locked and time.time() - unlocked_at > COOLDOWN and avail - size > RELOCK_HEADROOM:
        lock()
