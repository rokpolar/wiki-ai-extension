import os, platform, re, subprocess, shutil, tempfile, time, json
from pathlib import Path
from contextlib import contextmanager

BACKENDS = "auto metal optix cuda hip oneapi cpu".split()


def solve(system, cards, ram, cores, device="auto", hip=True, retry=False):
    """Rank one adapter. Capacities are GiB, unknown dedicated memory is zero."""
    candidates = []
    for name, mem in cards:
        n = re.sub(r"\([rt][m]?\)", "", name.lower())
        shared = False
        rt = False
        if system == "Darwin":
            m = re.search(r"apple m(\d+)", n)
            if not m:
                continue
            backend, shared, rt = "metal", True, int(m[1]) >= 3
        elif re.search(r"\b(?:rtx|gtx|quadro|tesla|mx\s*\d+|l4|l40s?|t4|a10g?|a100|h100)\b", n):
            legacy = re.search(r"\b(?:gtx|mx\s*\d+|p\d{3,4})\b", n)
            rt = device != "cuda" and not legacy and bool(
                re.search(r"\b(?:rtx|l4|l40s?|t4|a10g?|a100|h100|t\d{3,4})\b", n)
            )
            backend = "optix" if rt else "cuda"
        elif re.search(r"\barc\b|meteor lake.*graphics|lunar lake.*graphics|\bintel graphics\b", n):
            backend, rt = "oneapi", True
            shared = not bool(re.search(r"\b[ab](?:\d[1-8]0|\d[05])\b", n))
        elif hip and re.search(r"radeon|phoenix|rembrandt|strix (?:point|halo)", n):
            halo = bool(re.search(r"\b80(?:40|50|60|65)s\b|strix halo", n))
            shared = halo or bool(re.search(r"\b[678]\d0m\b|phoenix|rembrandt|strix point|radeon graphics", n))
            if shared and not halo and device != "hip":
                continue
            if not shared and not re.search(r"rx\s*[5679]\d{3}|pro\s+w[67]\d{3}", n):
                continue
            backend = "hip"
            rt = halo or (not shared and not re.search(r"rx\s*5", n))
        else:
            continue
        if device not in ("auto", backend):
            continue
        budget = ram / 2 if shared else mem or 4
        candidates.append(
            (
                (not shared, backend == "optix", budget),
                backend,
                name,
                shared,
                rt,
                budget,
            )
        )
    threads = max(1, cores - 1)
    if not candidates:
        return dict(
            backend="cpu",
            name="CPU",
            states=0,
            tile=0,
            rt=False,
            threads=threads,
            shared=False,
        )
    _, backend, name, shared, rt, budget = max(candidates)
    # Equal bounds bypass queue growth only when BASELINE is also pinned.
    states = (2 << 20 if ram <= 8 else 4 << 20) if backend == "metal" else 0
    tile = 2048
    if retry:
        states, tile, rt = (524288 if budget <= 4 else 1048576), 256, False
    return dict(
        backend=backend,
        name=name,
        states=states,
        tile=tile,
        rt=rt,
        threads=threads,
        shared=shared,
    )


def output(*cmd):
    try:
        return subprocess.check_output(
            cmd, text=True, timeout=12, stderr=subprocess.DEVNULL
        ).strip()
    except (OSError, subprocess.SubprocessError, UnicodeError):
        return ""


def detect(device="auto", retry=False):
    system = platform.system()
    cards = []
    cores = max(1, (os.cpu_count() or 2) // 2)
    ram = 8
    hip = True
    if system == "Darwin":
        ram = int(output("sysctl", "-n", "hw.memsize") or 0) / 2**30
        cores = int(output("sysctl", "-n", "hw.physicalcpu") or cores)
        chip = output("sysctl", "-n", "machdep.cpu.brand_string")
        cards = (
            [(chip, 0)]
            if "Apple" in chip
            else [
                (x.strip(), 0)
                for x in re.findall(
                    "Chipset Model: (.*)",
                    output("system_profiler", "SPDisplaysDataType"),
                )
            ]
        )
    elif system == "Windows":
        data = output(
            "powershell.exe",
            "-NoProfile",
            "-Command",
            r"""
            # AdapterRAM is a DWORD. Prefer the driver's 64-bit value.
            $video = 'HKLM:\SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}\????'
            $drivers = Get-ItemProperty $video -ErrorAction SilentlyContinue
            $cards = foreach ($gpu in Get-CimInstance Win32_VideoController) {
                $entry = $drivers | Where-Object { $_.DriverDesc -eq $gpu.Name } | Select-Object -First 1
                $bytes = $entry.'HardwareInformation.qwMemorySize'
                if (-not $bytes) { $bytes = $gpu.AdapterRAM }
                @{Name=$gpu.Name; AdapterRAM=$bytes}
            }
            @{
                cores=(Get-CimInstance Win32_Processor | Measure-Object NumberOfCores -Sum).Sum
                ram=(Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory
                cards=@($cards)
            } | ConvertTo-Json -Compress
            """,
        )
        if data:
            d = json.loads(data)
            cores = int(d["cores"] or cores)
            ram = round((d["ram"] or 8 * 2**30) / 2**30)
            cards = [
                (c["Name"], round((c["AdapterRAM"] or 0) / 2**30))
                for c in d["cards"]
                if c and c.get("Name")
            ]
    else:
        ram = os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE") / 2**30
        cores = (
            len(
                {
                    x
                    for x in output("lscpu", "-p=SOCKET,CORE").splitlines()
                    if not x.startswith("#")
                }
            )
            or cores
        )
        ram = round(ram)
        hip = os.access("/dev/kfd", os.R_OK | os.W_OK) and any(
            os.access(p, 6) for p in Path("/dev/dri").glob("renderD*")
        )
        for line in output("lspci", "-D").splitlines():
            if re.search("VGA|3D controller|Display controller", line):
                v = (
                    Path("/sys/bus/pci/devices")
                    / line.split()[0]
                    / "mem_info_vram_total"
                )
                cards.append(
                    (line, round(int(v.read_text()) / 2**30) if v.is_file() else 0)
                )
        # PCI names can be codenames. Prefer ROCm's marketing names if present.
        if hip:
            runtime = output("rocminfo")
            if shutil.which("rocminfo") and not re.search(r"gfx[0-9]+|Radeon", runtime):
                hip = False
            for name in re.findall(r"Marketing Name:\s*([^\n]+)", runtime):
                if "Radeon" in name:
                    cards.append((name.strip(), 0))
    if system != "Darwin":
        for line in output(
            "nvidia-smi",
            "--query-gpu=name,memory.total",
            "--format=csv,noheader,nounits",
        ).splitlines():
            name, _, mb = line.rpartition(",")
            if mb.strip().isdigit():
                cards.append((name, round(int(mb) / 1024)))
    return solve(system, cards, ram, cores, device, hip, retry)


@contextmanager
def lock():
    with open(Path(tempfile.gettempdir()) / "sffwiki-cycles-gpu.lock", "a+b") as f:
        if os.name == "nt":
            import msvcrt

            f.seek(0)
            while True:
                try:
                    msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError:
                    time.sleep(1)
        else:
            import fcntl

            fcntl.flock(f, fcntl.LOCK_EX)
        yield


FAILURE = re.compile(
    r"insufficient memory|out of memory|command buffer exited|failed to (allocate|denoise)|device (lost|removed|hung)|launch timeout|timed out|\bTDR\b|CUDA_ERROR|hipError|DXGI_ERROR|GPU reset|device[_ ](?:removed|hung|lost)|launch[_ ]timeout|out_of_memory|illegal memory access|XPLAT unavailable",
    re.I,
)


def blender():
    if os.getenv("BLENDER"):
        return [os.environ["BLENDER"]]
    if shutil.which("blender"):
        return [shutil.which("blender")]
    for root, pattern in [
        ("/Applications", "Blender*.app/Contents/MacOS/Blender"),
        (
            os.getenv("ProgramFiles", r"C:\Program Files"),
            "Blender Foundation/Blender */blender.exe",
        ),
        ("/snap/bin", "blender"),
    ]:
        paths = sorted(Path(root).glob(pattern))
        if paths:
            return [str(paths[-1])]
    if shutil.which("flatpak"):
        return ["flatpak", "run", "org.blender.Blender"]
    raise FileNotFoundError("Set BLENDER to Blender executable")


def environment(p):
    env = os.environ.copy()
    root = (
        Path(
            env.get("LOCALAPPDATA")
            or env.get("XDG_CACHE_HOME")
            or Path.home()
            / ("Library/Caches" if platform.system() == "Darwin" else ".cache")
        )
        / "cycles-xplat"
    )
    for k in ["OPTIX_CACHE_PATH", "SYCL_CACHE_DIR"]:
        path = Path(env.setdefault(k, str(root / k)))
        path.mkdir(parents=True, exist_ok=True)
    env["SYCL_CACHE_PERSISTENT"] = "1"
    env.pop("XPLAT_RETRY", None)
    env["XPLAT_PROFILE"] = json.dumps(p)
    for suffix in ("BASELINE", "MIN", "MAX"):
        key = "CYCLES_CONCURRENT_STATES_" + suffix
        if p["states"]:
            env[key] = str(p["states"])
        else:
            env.pop(key, None)
    return env


def rss(pid):
    """Resident bytes or None if process exited or access denied."""
    if os.name != "nt":
        kb = output("ps", "-o", "rss=", "-p", str(pid))
        return int(kb) * 1024 if kb.isdigit() else None
    import ctypes as c

    kernel = c.WinDLL("kernel32")
    kernel.OpenProcess.restype = c.c_void_p
    handle = c.c_void_p(kernel.OpenProcess(0x410, False, pid))
    if handle.value:
        try:

            class Counters(c.Structure):
                _fields_ = [
                    ("cb", c.c_uint32),
                    ("faults", c.c_uint32),
                    ("peak", c.c_size_t),
                    ("working", c.c_size_t),
                    ("rest", c.c_size_t * 6),
                ]

            data = Counters()
            if c.WinDLL("psapi").GetProcessMemoryInfo(
                handle, c.byref(data), c.sizeof(data)
            ):
                return data.working
        finally:
            kernel.CloseHandle(handle)
    return None


def guiding_enabled(backend, available, mode, samples):
    """Guiding is opt-in after the matched-sample CPU comparison."""
    return backend == "CPU" and available and mode == "on"


def usable_devices(entries, backend):
    """Filter before selecting an ID. Older tuples may lack the driver flag."""
    return {d[2]: d for d in entries if d[1] == backend and (len(d) <= 8 or d[8])}
