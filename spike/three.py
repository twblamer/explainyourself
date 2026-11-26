"""Every left-deep plan of a three-way join, forced and executed.

Six join orders, three join methods at each of the two joins, and a
sequential or an index scan of each table: 432 advice strings. Each is
run twice in one cluster and once in a second, freshly built one, to
see how many Postgres honours, how many finish, how many distinct plans
come out, and whether the outputs are the same bytes every time.

usage: three.py PG_BIN_DIR WORK_DIR
"""

import gzip
import itertools
import re
import statistics
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

HERE = Path(__file__).parent
PORT = "54320"
TOTAL_COST = r"cost=[\d.]+\.\.([\d.]+)"
METHODS = ("HASH_JOIN", "NESTED_LOOP_PLAIN", "MERGE_JOIN_PLAIN")
INDEXES = {
    "o": "public.orders_status_idx",
    "c": "public.customers_pkey",
    "i": "public.order_items_pkey",
}


def advice_strings():
    for order in itertools.permutations("oci"):
        for first, second in itertools.product(METHODS, METHODS):
            for scans in itertools.product(("seq", "index"), repeat=3):
                seq = [t for t, s in zip("oci", scans) if s == "seq"]
                idx = [t for t, s in zip("oci", scans) if s == "index"]
                parts = [f"JOIN_ORDER({' '.join(order)})"]
                if first == second:
                    parts.append(f"{first}({order[1]} {order[2]})")
                else:
                    parts.append(f"{first}({order[1]})")
                    parts.append(f"{second}({order[2]})")
                if seq:
                    parts.append(f"SEQ_SCAN({' '.join(seq)})")
                if idx:
                    targets = " ".join(f"{t} {INDEXES[t]}" for t in idx)
                    parts.append(f"INDEX_SCAN({targets})")
                parts.append("NO_GATHER(o c i)")
                yield " ".join(parts)


class Cluster:
    def __init__(self, bin_dir, work, name):
        self.bin = Path(bin_dir)
        self.data = work / name
        self.sock = work / "sock"
        self.sock.mkdir(parents=True, exist_ok=True)
        self.log = work / f"{name}.log"

    def start(self):
        subprocess.run(
            [self.bin / "initdb", "-D", self.data, "-U", "spike",
             "--locale=C.UTF-8", "-E", "UTF8"],
            check=True, stdout=subprocess.DEVNULL,
        )  # fmt: skip
        with (self.data / "postgresql.conf").open("a") as conf:
            conf.write(
                f"listen_addresses = ''\nport = {PORT}\n"
                f"unix_socket_directories = '{self.sock}'\n"
                "shared_buffers = 1GB\nwork_mem = 64MB\nautovacuum = off\n"
            )
        self.ctl("start", "-l", self.log)
        self.psql("-f", HERE / "setup.sql", check=True)

    def stop(self):
        self.ctl("stop")

    def ctl(self, *args):
        subprocess.run(
            [self.bin / "pg_ctl", "-D", self.data, "-w", *args],
            check=True, stdout=subprocess.DEVNULL,
        )  # fmt: skip

    def psql(self, *args, check=False):
        done = subprocess.run(
            [self.bin / "psql", "-X", "-q", "-h", self.sock, "-p", PORT,
             "-U", "spike", "-d", "postgres", *args],
            check=check, capture_output=True, text=True,
        )  # fmt: skip
        return done.stdout + done.stderr

    def explain(self, advice):
        return self.psql("-v", f"advice={advice}", "-f", HERE / "three.sql")


def number(pattern, text):
    found = re.search(pattern, text)
    return float(found.group(1)) if found else None


def buffers(text):
    """Pages the whole plan touched: the top node's hits plus reads."""
    line = re.search(r"Buffers: shared ([^\n]*)", text)
    if not line:
        return None
    return sum(int(n) for n in re.findall(r"(?:hit|read)=(\d+)", line.group(1)))


def generated(text):
    """Postgres's own advice for the plan it built: the plan's identity."""
    tail = text.split("Generated Plan Advice:")
    return " ".join(tail[1].split()[:-2]) if len(tail) > 1 else None


def main():
    bin_dir, work = sys.argv[1], Path(sys.argv[2])
    strings = list(advice_strings())
    began = time.monotonic()

    a = Cluster(bin_dir, work, "three-a")
    a.start()
    planner = a.explain("")
    first = {s: a.explain(s) for s in strings}
    timed_out = {s for s, text in first.items() if "statement timeout" in text}
    finished = [s for s in strings if s not in timed_out]
    second = {s: a.explain(s) for s in finished}
    a.stop()

    b = Cluster(bin_dir, work, "three-b")
    b.start()
    other = {s: b.explain(s) for s in finished}
    b.stop()
    elapsed = time.monotonic() - began

    statuses = Counter()
    for text in first.values():
        for comment in re.findall(r"/\* ([a-z, ]+) \*/", text):
            statuses[comment] += 1
    honoured = [
        s for s in finished
        if "failed" not in first[s] and "not matched" not in first[s]
    ]  # fmt: skip
    plans = Counter(generated(first[s]) for s in finished)
    scored = sorted((buffers(first[s]), s) for s in honoured)
    costs = sorted(
        (number(TOTAL_COST, first[s]), s) for s in honoured
    )
    everything = "".join(first.values()).encode()

    print("== three-way join: every left-deep plan, forced")
    print(f"advice strings               {len(strings)}")
    print(f"hit the 2 s timeout          {len(timed_out)}")
    print(f"finished                     {len(finished)}")
    print(f"finished, all advice honoured {len(honoured)}")
    print(f"distinct plans among finished {len(plans)}")
    print(f"same bytes on a second run   "
          f"{sum(first[s] == second[s] for s in finished)} of {len(finished)}")
    print(f"same bytes in a second build "
          f"{sum(first[s] == other[s] for s in finished)} of {len(finished)}")
    print(f"wall time, both builds       {elapsed:.0f} s")
    print(f"all outputs, raw / gzipped   {len(everything) // 1024} kB / "
          f"{len(gzip.compress(everything)) // 1024} kB")
    print()
    print("feedback comments, per advice item:")
    for comment, count in statuses.most_common():
        print(f"  {count:5d}  {comment}")
    print()
    pages = [n for n, _ in scored]
    print(f"pages touched by honoured plans: min {pages[0]}, "
          f"median {statistics.median(pages):.0f}, max {pages[-1]}")
    print(f"the planner's own plan: {buffers(planner)} pages, "
          f"cost {number(TOTAL_COST, planner)}")
    print(f"fewest pages: {scored[0][0]}  {scored[0][1]}")
    print(f"lowest cost:  {costs[0][0]}  {costs[0][1]}")
    print()
    print("== the planner's own plan")
    print(planner)
    print("== the forced plan touching the fewest pages")
    print(first[scored[0][1]])
    refused = [s for s in finished if s not in honoured]
    if refused:
        print(f"== a refused string: {refused[0]}")
        print(first[refused[0]])
    if timed_out:
        print("== three strings that timed out")
        for s in sorted(timed_out)[:3]:
            print(s)


main()
