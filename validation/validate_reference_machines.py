"""Compare xgb.py estimates with reference power values of known machines.

The reference values live in reference_machines.json: three machines from the SPECpower training data
(in sample) and three GMT cluster machines measured with the measurement control workload (out of sample).

Every --xgb is run once per machine with --dump, and the estimate is read at the reference utilization.
Pass --xgb several times to compare versions side by side, e.g. a worktree of an older commit:

    git worktree add /tmp/xgb-before <commit>
    git -C /tmp/xgb-before submodule update --init  # the training data is not part of a new worktree
    python3 validation/validate_reference_machines.py --xgb now=xgb.py --xgb before=/tmp/xgb-before/xgb.py --flags basic

--flags basic only passes flags that also older versions of xgb.py know (before --turbo / --vendor / ... existed).

Whatever a successful xgb.py run prints to stderr (e.g. that --split-chips leaves too few machines to train on) is
repeated below the table of that machine with the label of the version. The summary shows how many machines are affected.
"""
# pylint: disable=invalid-name

import argparse
import json
import os
import subprocess
import sys

BASIC_FLAGS = ['cpu_chips', 'cpu_freq', 'cpu_threads', 'cpu_cores', 'tdp', 'ram', 'release_year', 'cpu_make', 'turbo']
FULL_FLAGS = BASIC_FLAGS + ['form_factor', 'vendor', 'power_profile']

def build_args(params, flag_set):
    args = []
    for key in (BASIC_FLAGS if flag_set == 'basic' else FULL_FLAGS):
        if params.get(key) is not None:
            args.append(f"--{key.replace('_', '-')}={params[key]}")
    return args

def run_xgb(python, xgb_path, machine_args, extra_args):
    """Returns the --dump table and the lines that xgb.py printed to stderr. With --silent these are only warnings"""
    xgb_path = os.path.abspath(xgb_path)
    if os.path.dirname(python): # cwd changes below. Bare names like python3 are still looked up in PATH
        python = os.path.abspath(python) # not realpath, as that would leave the venv
    cmd = [python, xgb_path, *machine_args, *extra_args, '--silent', '--dump']
    # cwd is the folder of xgb.py, so that older versions find their training data with relative paths too
    res = subprocess.run(cmd, capture_output=True, text=True, cwd=os.path.dirname(xgb_path), check=False)
    if res.returncode != 0:
        raise RuntimeError(f"{' '.join(cmd)} failed:\n{res.stderr}")

    table = {}
    for line in res.stdout.splitlines():
        key, sep, val = line.partition(':')
        if not sep:
            continue
        try:
            table[round(float(key), 2)] = float(val)
        except ValueError:
            continue
    if not table:
        raise RuntimeError(f"No --dump output from {' '.join(cmd)}:\n{res.stdout}\n{res.stderr}")
    return table, [line.strip() for line in res.stderr.splitlines() if line.strip()]

def lookup(table, utilization):
    key = round(utilization, 2)
    if key in table:
        return table[key]
    return table[min(table, key=lambda k: abs(k - key))]

def parse_versions(specs):
    """Returns (label, path) for every [LABEL=]PATH. Automatic labels that are not unique get their position as prefix"""
    versions = []
    for spec in specs:
        label, sep, path = spec.partition('=')
        versions.append((label, path) if sep else (None, spec))

    names = [label or os.path.basename(os.path.dirname(os.path.abspath(path))) for label, path in versions]
    # prefix and not suffix, as the table header cuts labels off
    labels = [f"{i}:{name}" if label is None and names.count(name) > 1 else name
              for i, ((label, _), name) in enumerate(zip(versions, names), start=1)]
    duplicates = sorted({label for label in labels if labels.count(label) > 1})
    if duplicates:
        raise ValueError(f"--xgb labels must be unique, but these are used more than once: {', '.join(duplicates)}")
    return [(label, path) for label, (_, path) in zip(labels, versions)]

def main():
    here = os.path.dirname(os.path.abspath(__file__))
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--xgb', action='append', metavar='[LABEL=]PATH',
                        help='xgb.py to run. Repeat to compare versions. Default: ../xgb.py')
    parser.add_argument('--reference', default=os.path.join(here, 'reference_machines.json'))
    parser.add_argument('--flags', choices=['basic', 'full'], default='full',
                        help='Which machine parameters are passed to xgb.py (default: full)')
    parser.add_argument('--extra-args', default='', help='Passed to every xgb.py call. Use the = form, e.g. --extra-args=--split-chips')
    parser.add_argument('--python', default=sys.executable, help='Interpreter that runs xgb.py')
    parser.add_argument('--sample', choices=['in', 'out'], help='Only run in or out of sample machines')
    args = parser.parse_args()

    try:
        versions = parse_versions(args.xgb or [os.path.join(here, '..', 'xgb.py')])
    except ValueError as exc:
        parser.error(str(exc))
    if len(versions) > 1:
        print('## Versions')
        for label, path in versions:
            print(f"   {label}: {os.path.abspath(path)}")

    with open(args.reference, encoding='utf-8') as f:
        machines = json.load(f)['machines']
    if args.sample:
        machines = [m for m in machines if m['sample'] == args.sample]

    extra_args = args.extra_args.split()
    # by position in versions, so that versions never share their errors
    errors = {(i, sample): [] for i in range(len(versions)) for sample in ('in', 'out')}
    warned = dict.fromkeys(errors, 0) # amount of machines where xgb.py printed a warning

    for machine in machines:
        machine_args = build_args(machine['params'], args.flags)
        print(f"\n## [{machine['sample']}-sample] {machine['name']}: {machine['source']['model']} / {machine['source']['cpu']}")
        print(f"   {' '.join(machine_args)} {' '.join(extra_args)}")

        header = f"   {'point':>5} {'util %':>7} {'ref W':>8}"
        for label, _ in versions:
            header += f" | {label[:12]:>12} W {'diff W':>8} {'diff %':>7}"
        print(header)

        runs = [run_xgb(args.python, path, machine_args, extra_args) for _, path in versions]
        for point in machine['points']:
            ref = point['power']
            line = f"   {point['label']:>5} {point['utilization']:>7.2f} {ref:>8.2f}"
            for i, (table, _) in enumerate(runs):
                est = lookup(table, point['utilization'])
                diff = est - ref
                errors[(i, machine['sample'])].append((diff, diff / ref * 100))
                line += f" | {est:>14.2f} {diff:>+8.2f} {diff / ref * 100:>+6.1f}%"
            print(line)

        for i, ((label, _), (_, diagnostics)) in enumerate(zip(versions, runs)):
            if diagnostics:
                warned[(i, machine['sample'])] += 1
            for diagnostic in diagnostics:
                print(f"   WARNING from {label} for {machine['name']}: {diagnostic}")

    print('\n## Summary (mean absolute error, mean signed error)')
    for (i, sample), errs in errors.items():
        if not errs:
            continue
        label = versions[i][0]
        mae = sum(abs(d) for d, _ in errs) / len(errs)
        mape = sum(abs(p) for _, p in errs) / len(errs)
        bias = sum(p for _, p in errs) / len(errs)
        line = f"   {label:>12} {sample:>3}-sample: MAE {mae:6.2f} W | MAPE {mape:5.1f}% | bias {bias:+5.1f}% | n={len(errs)}"
        if warned[(i, sample)]:
            line += f" | WARNING: xgb.py warned for {warned[(i, sample)]} machine(s), see above"
        print(line)

if __name__ == '__main__':
    main()
