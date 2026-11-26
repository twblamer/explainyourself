"""Experiments on forced plans, the same on a laptop and on a runner.

usage: lab.py PG_BIN_DIR WORK_DIR [repeat] [builds] [costs]

repeat  Does one plan give the same output every time it runs? Serial
        and parallel plans, six runs each.
builds  Does a second, freshly built cluster give the same output?
        Every serial left-deep plan of the three-way join, differences
        printed.
costs   Does the planner's cost agree with what is fast? Every plan's
        cost under random_page_cost 4 and 1.1, against its pages and
        its median time.
"""

import difflib
import itertools
import os
import re
import statistics
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).parent
METHODS = ("HASH_JOIN", "NESTED_LOOP_PLAIN", "MERGE_JOIN_PLAIN")
TOTAL_COST = r"cost=[\d.]+\.\.([\d.]+)"
# Homebrew's postmaster refuses to start on macOS without a UTF-8 LC_ALL.
ENV = os.environ | ({"LC_ALL": "en_US.UTF-8"} if sys.platform == "darwin" else {})

QUERIES = {
    "two": {
        "sql": """SELECT o.id, c.name
            FROM orders o JOIN customers c ON c.id = o.customer_id
            WHERE o.status = 'returned'""",
        "scans": {
            "o": ("seq", "bitmap", "index public.orders_status_idx"),
            "c": ("seq", "index public.customers_pkey"),
        },
    },
    "narrow": {
        "sql": """SELECT o.id, c.name
            FROM customers c JOIN orders o ON o.customer_id = c.id
            WHERE c.id BETWEEN 15000 AND 15400""",
        "scans": {
            "c": ("seq", "bitmap", "index public.customers_pkey"),
            "o": ("seq", "bitmap", "index public.orders_customer_id_idx"),
        },
    },
    "three": {
        "sql": """SELECT o.id, c.name, i.quantity
            FROM orders o
            JOIN customers c ON c.id = o.customer_id
            JOIN order_items i ON i.order_id = o.id
            WHERE o.status = 'returned' AND c.country = 'TH'""",
        "scans": {
            "o": ("seq", "bitmap", "index public.orders_status_idx"),
            "c": ("seq", "index public.customers_pkey"),
            "i": ("seq", "index public.order_items_pkey"),
        },
    },
}


def advice_for(order, methods, scans, gather=None):
    """One advice string in the shape Postgres itself generates."""
    parts = [f"JOIN_ORDER({' '.join(order)})"]
    for method in dict.fromkeys(methods):
        inner = [t for t, m in zip(order[1:], methods, strict=True) if m == method]
        parts.append(f"{method}({' '.join(inner)})")
    seq = [t for t, s in scans.items() if s == "seq"]
    bitmap = [t for t, s in scans.items() if s == "bitmap"]
    index = [f"{t} {s[6:]}" for t, s in scans.items() if s.startswith("index ")]
    if seq:
        parts.append(f"SEQ_SCAN({' '.join(seq)})")
    if bitmap:
        parts.append(f"BITMAP_HEAP_SCAN({' '.join(bitmap)})")
    if index:
        parts.append(f"INDEX_SCAN({' '.join(index)})")
    tables = " ".join(scans)
    parts.append(f"{gather}(({tables}))" if gather else f"NO_GATHER({tables})")
    return " ".join(parts)


def every_advice(query):
    tables = list(query["scans"])
    for order in itertools.permutations(tables):
        for methods in itertools.product(METHODS, repeat=len(tables) - 1):
            for picks in itertools.product(*query["scans"].values()):
                yield advice_for(order, methods, dict(zip(tables, picks, strict=True)))


class Cluster:
    def __init__(self, bin_dir, work, name, port):
        self.bin = Path(bin_dir)
        self.data = work / name
        self.port = str(port)

    def start(self):
        subprocess.run(
            [self.bin / "initdb", "-D", self.data, "-U", "spike", "-A", "trust",
             "--locale=C", "-E", "UTF8"],
            check=True, stdout=subprocess.DEVNULL, env=ENV,
        )  # fmt: skip
        with (self.data / "postgresql.conf").open("a") as conf:
            conf.write(
                f"listen_addresses = '127.0.0.1'\nport = {self.port}\n"
                "unix_socket_directories = ''\n"
                "shared_buffers = 1GB\nwork_mem = 64MB\nautovacuum = off\n"
            )
        self.ctl("start", "-l", self.data.with_suffix(".log"))
        self.psql((HERE / "setup.sql").read_text(), check=True)

    def stop(self):
        self.ctl("stop")

    def ctl(self, *args):
        subprocess.run(
            [self.bin / "pg_ctl", "-D", self.data, "-w", *args],
            check=True, stdout=subprocess.DEVNULL, env=ENV,
        )  # fmt: skip

    def psql(self, sql, check=False):
        done = subprocess.run(
            [self.bin / "psql", "-X", "-q", "-h", "127.0.0.1", "-p", self.port,
             "-U", "spike", "-d", "postgres", "-f", "-"],
            input=sql, check=check, capture_output=True, text=True, env=ENV,
        )  # fmt: skip
        return done.stdout + done.stderr

    def explain(self, sql, advice="", run=True, timed=False, **settings):
        """The plan under this advice; executed unless run is false."""
        options = "PLAN_ADVICE"
        if run:
            summary = "ON" if timed else "OFF"
            options = f"ANALYZE, BUFFERS, TIMING OFF, SUMMARY {summary}, PLAN_ADVICE"
        sets = "".join(f"SET {name} = '{value}';\n" for name, value in settings.items())
        return self.psql(
            "LOAD 'pg_plan_advice';\nSET statement_timeout = '2s';\n"
            f"{sets}SET pg_plan_advice.advice = '{advice}';\n"
            f"EXPLAIN ({options}) {sql};\n"
        )


def number(pattern, text):
    found = re.search(pattern, text)
    return float(found.group(1)) if found else None


def pages(text):
    """Pages the whole plan touched: the top node's hits plus reads."""
    line = re.search(r"Buffers: shared ([^\n]*)", text)
    if not line:
        return None
    return sum(int(n) for n in re.findall(r"(?:hit|read)=(\d+)", line.group(1)))


def generated(text):
    """Postgres's own advice for the plan it built: the plan's identity."""
    tail = text.split("Generated Plan Advice:")
    if len(tail) < 2:
        return None
    lines = itertools.takewhile(
        lambda line: not line.startswith("(") and "Time:" not in line,
        tail[1].splitlines(),
    )
    return " ".join(" ".join(lines).split())


def honoured(text):
    comments = re.findall(r"/\* ([a-z, ]+) \*/", text)
    return bool(comments) and all(c == "matched" for c in comments)


def settled(text):
    """The output without the parts that vary for no reason of the plan's:
    pages read while planning (catalogue lookups, fewer once cached) and
    how the workers happened to share a parallel scan."""
    text = re.sub(r"\n *Planning:\n *Buffers: [^\n]*", "", text)
    return re.sub(r"\n *(Worker \d+: +)?Heap Blocks: [^\n]*", "", text)


def timed_out(text):
    return "statement timeout" in text


def show_difference(one, other, limit=14):
    diff = difflib.unified_diff(one.splitlines(), other.splitlines(), lineterm="", n=0)
    for line in list(diff)[2 : 2 + limit]:
        print("    " + line)


def ranks(values):
    order = sorted(range(len(values)), key=values.__getitem__)
    result = [0.0] * len(values)
    for rank, position in enumerate(order):
        result[position] = float(rank)
    return result


def rank_correlation(xs, ys):
    return statistics.correlation(ranks(xs), ranks(ys))


def repeat(cluster):
    print("== repeat: one plan, six runs, are the outputs the same bytes?")
    sql = QUERIES["three"]["sql"]
    scans = {"o": "seq", "c": "seq", "i": "seq"}
    looked_up = {"o": "bitmap", "c": "seq", "i": "index public.order_items_pkey"}
    hash_hash = ("HASH_JOIN", "HASH_JOIN")
    hash_loop = ("HASH_JOIN", "NESTED_LOOP_PLAIN")
    cases = {
        "planner, serial": ("", {"max_parallel_workers_per_gather": 0}),
        "planner, parallel allowed": ("", {}),
        "serial hash joins": (advice_for("oci", hash_hash, scans), {}),
        "serial nested loop": (advice_for("oci", hash_loop, looked_up), {}),
        "serial merge joins": (
            advice_for("oci", ("MERGE_JOIN_PLAIN", "MERGE_JOIN_PLAIN"), scans), {}),
        "Gather, hash joins": (advice_for("oci", hash_hash, scans, "GATHER"), {}),
        "Gather, nested loop": (advice_for("oci", hash_loop, looked_up, "GATHER"), {}),
        "Gather Merge, hash joins": (
            advice_for("oci", hash_hash, scans, "GATHER_MERGE"), {}),
        "Gather, hash joins, leader does not scan": (
            advice_for("oci", hash_hash, scans, "GATHER"),
            {"parallel_leader_participation": "off"}),
        "Gather, hash joins, one worker": (
            advice_for("oci", hash_hash, scans, "GATHER"),
            {"max_parallel_workers_per_gather": 1}),
    }  # fmt: skip
    for name, (advice, settings) in cases.items():
        runs = [cluster.explain(sql, advice, **settings) for _ in range(6)]
        totals = {pages(text) for text in runs}
        kept = {settled(text) for text in runs}
        print(f"{len(set(runs))} distinct of 6 ({len(kept)} once settled), "
              f"top-node pages {sorted(totals)}: {name}")  # fmt: skip
        if len(set(runs)) > 1:
            show_difference(runs[0], next(r for r in runs if r != runs[0]))
    print()


def builds(first, second):
    print("== builds: every serial plan of the three-way join, in two clusters")
    sql = QUERIES["three"]["sql"]
    strings = list(every_advice(QUERIES["three"]))
    began = time.monotonic()
    one = {s: first.explain(sql, s) for s in strings}
    finished = [s for s in strings if not timed_out(one[s])]
    other = {s: second.explain(sql, s) for s in finished}
    differing = [s for s in finished if one[s] != other[s]]
    unsettled = [s for s in finished if settled(one[s]) != settled(other[s])]
    print(f"{len(strings)} strings, {len(strings) - len(finished)} timed out, "
          f"{len(finished) - len(differing)} of {len(finished)} identical, "
          f"{len(finished) - len(unsettled)} once settled, "
          f"{time.monotonic() - began:.0f} s")  # fmt: skip
    for s in differing[:6]:
        print(f"  differs: {s}")
        show_difference(one[s], other[s])
    print()


def costs(cluster, name):
    query = QUERIES[name]
    sql = query["sql"]
    serial = {"max_parallel_workers_per_gather": 0}
    strings = list(every_advice(query))
    began = time.monotonic()
    ran = {s: cluster.explain(sql, s, timed=True) for s in strings}
    plans = {}
    for s in strings:
        if not timed_out(ran[s]) and honoured(ran[s]):
            plans.setdefault(generated(ran[s]), s)
    measured = {}
    for key, s in plans.items():
        again = [ran[s]] + [cluster.explain(sql, s, timed=True) for _ in range(4)]
        # A plan close to the limit can finish once and time out the next time.
        times = [number(r"Execution Time: ([\d.]+)", text) for text in again]
        times = [ms for ms in times if ms is not None]
        measured[key] = {
            "advice": s,
            "ms": statistics.median(times),
            "spread": max(times) / min(times),
            "pages": pages(ran[s]),
        }
    print(f"== costs: {name}: {len(strings)} strings, "
          f"{sum(timed_out(t) for t in ran.values())} timed out, "
          f"{len(plans)} distinct honoured plans, {time.monotonic() - began:.0f} s")  # fmt: skip
    keys = list(measured)
    by_time = sorted(keys, key=lambda k: measured[k]["ms"])
    by_pages = sorted(keys, key=lambda k: measured[k]["pages"])
    print(f"   worst max/min time of one plan over 5 runs: "
          f"{max(m['spread'] for m in measured.values()):.2f}")  # fmt: skip
    for rpc in ("4", "1.1"):
        for key, plan in measured.items():
            planned = cluster.explain(sql, plan["advice"], run=False, random_page_cost=rpc)
            plan["cost"] = number(TOTAL_COST, planned)
        choice = generated(cluster.explain(sql, run=False, random_page_cost=rpc, **serial))
        by_cost = sorted(keys, key=lambda k: measured[k]["cost"])
        print(f" random_page_cost {rpc}:")
        print(f"   rank correlation with time: cost "
              f"{rank_correlation([measured[k]['cost'] for k in keys], [measured[k]['ms'] for k in keys]):.2f}, "
              f"pages {rank_correlation([measured[k]['pages'] for k in keys], [measured[k]['ms'] for k in keys]):.2f}")  # fmt: skip
        if choice in measured:
            m = measured[choice]
            print(f"   the planner's serial plan: rank {by_time.index(choice) + 1} by time, "
                  f"{by_pages.index(choice) + 1} by pages, {by_cost.index(choice) + 1} by cost "
                  f"of {len(keys)}; {m['ms']:.2f} ms, {m['pages']} pages, cost {m['cost']}")  # fmt: skip
        else:
            print(f"   the planner's serial plan is NOT among the forced plans: {choice}")
        print(f"   lowest-cost forced plan: rank {by_time.index(by_cost[0]) + 1} by time")
    print("   fastest five (ms, pages, cost at 1.1):")
    for key in by_time[:5]:
        m = measured[key]
        print(f"     {m['ms']:8.2f} {m['pages']:8d} {m['cost']:10.2f}  {m['advice']}")
    print()


def main():
    bin_dir, work = sys.argv[1], Path(sys.argv[2])
    wanted = sys.argv[3:] or ["repeat", "builds", "costs"]  # "quick" skips the long one
    work.mkdir(parents=True, exist_ok=True)
    first = Cluster(bin_dir, work, "lab-a", 54421)
    first.start()
    try:
        print(first.psql("SELECT version();").strip().splitlines()[-2].strip())
        print()
        if "repeat" in wanted:
            repeat(first)
        if "costs" in wanted:
            for name in QUERIES:
                if name != "three" or "quick" not in wanted:
                    costs(first, name)
        if "builds" in wanted:
            second = Cluster(bin_dir, work, "lab-b", 54422)
            second.start()
            try:
                builds(first, second)
            finally:
                second.stop()
    finally:
        first.stop()


main()
