"""Measure full /environment rechecks against an artificial profile and UI.

A sample includes the loopback request, organizer/model reads, filesystem
checks and response. Compare only runs on the same machine. No timing is
an acceptance threshold or a prediction of the duration inside MO2.
"""
from pathlib import Path
from statistics import median
import sys
from time import perf_counter_ns

sys.path.insert(0, str(Path(__file__).resolve().parent))
from compare_control import SOURCE, body, running


def measure(exe, count):
    target = 'Autotest-20261231-190409-af15ae'
    with running(exe, 'se') as (api, _, _, first, profiles):
        lines = ''.join(f'+Test {i:05} mixed Тест\n' for i in range(count))
        (profiles/SOURCE/'modlist.txt').write_bytes(('\ufeff# synthetic\n' + lines).encode())
        request = dict(body(first), sourceProfile=SOURCE, testProfile=target, runtime='se')
        row = api('environment/prepare', request)
        assert row['ready'], row.get('error')
        samples = []
        try:
            for _ in range(9):
                start = perf_counter_ns()
                observed = api('environment')
                samples.append((perf_counter_ns() - start) / 1_000_000)
                assert observed['ready'] and observed['evidence'] == row['evidence']
            print(f'{count} mods, median {median(samples):.2f} ms, '
                  f'range {min(samples):.2f} to {max(samples):.2f} ms', flush=True)
        finally:
            restored = api('environment/restore', body(first, target, row['leaseId']))
            assert restored['ready'] and not (profiles/target).exists()


if __name__ == '__main__':
    for size in (500, 2000, 5000):
        measure(Path(sys.argv[1]).resolve(strict=True), size)
