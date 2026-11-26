#!/bin/sh
# Can PostgreSQL 19 run a plan we name, and give the same numbers every
# time? Builds the dataset in two separate clusters, runs every line of
# advice.txt three times in each (the first run warms the cache and is
# thrown away), and compares the outputs.
#
# usage: run.sh PG_BIN_DIR WORK_DIR
set -eu
bin=$1
work=$2
here=$(cd "$(dirname "$0")" && pwd)
port=54319
mkdir -p "$work/sock" "$work/out"

run_cluster() {
	name=$1
	data=$work/$name
	out=$work/out/$name
	mkdir -p "$out"
	"$bin/initdb" -D "$data" -U spike --locale=C.UTF-8 -E UTF8 >/dev/null
	cat >>"$data/postgresql.conf" <<-EOF
		listen_addresses = ''
		port = $port
		unix_socket_directories = '$work/sock'
		shared_buffers = 1GB
		work_mem = 64MB
		autovacuum = off
	EOF
	"$bin/pg_ctl" -D "$data" -l "$work/$name.log" -w start >/dev/null
	psql="$bin/psql -X -h $work/sock -p $port -U spike -d postgres"
	$psql -q -f "$here/setup.sql" >"$out/setup.txt"
	n=0
	while IFS= read -r advice; do
		n=$((n + 1))
		for run in warm 1 2; do
			$psql -v advice="$advice" -f "$here/one.sql" \
				>"$out/$n.$run.txt" 2>&1 || true
		done
		rm "$out/$n.warm.txt"
	done <"$here/advice.txt"
	"$bin/pg_ctl" -D "$data" -w stop >/dev/null
}

run_cluster a
run_cluster b

echo "== machine"
nproc
free -h | sed -n 1,2p
"$bin/postgres" --version
cat "$work/out/a/setup.txt"

n=0
while IFS= read -r advice; do
	n=$((n + 1))
	echo
	[ -n "$advice" ] || advice="(no advice: the planner chooses)"
	echo "== $n: $advice"
	cat "$work/out/a/$n.1.txt"
done <"$here/advice.txt"

echo
echo "== same bytes, run 1 against run 2, in one cluster"
same=0
total=0
for first in "$work"/out/a/*.1.txt; do
	total=$((total + 1))
	second=${first%.1.txt}.2.txt
	if cmp -s "$first" "$second"; then
		same=$((same + 1))
	else
		echo "differs: $(basename "$first")"
		diff "$first" "$second" || true
	fi
done
echo "$same of $total identical"

echo
echo "== same bytes, cluster a against cluster b"
same=0
for first in "$work"/out/a/*.1.txt; do
	other=$work/out/b/$(basename "$first")
	if cmp -s "$first" "$other"; then
		same=$((same + 1))
	else
		echo "differs: $(basename "$first")"
		diff "$first" "$other" || true
	fi
done
echo "$same of $total identical"
