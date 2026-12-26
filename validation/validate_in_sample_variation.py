"""Evaluate how much of the in-sample power variation xgb.py explains for every combination of its switches.

There are 11 machine switches that are on or off, and the chip count, which is off, a feature (--cpu-chips) or a
restriction of the training data (--cpu-chips --split-chips). That makes 3 * 2^11 = 6144 combinations.

For every combination each machine of the training data is estimated as if xgb.py was called with that machine's own
values. xgb.py only trains on the columns it was supplied with: a call with --vendor dell knows the column Vendor_dell,
but no other vendor. So every distinct set of make / form factor / vendor / power profile gets its own model, as in the
CLI. If a value is missing in the training data the switch is left out for that machine.

Metrics over all machines and utilization steps:

    R2        Share of the total variation in power that is explained: 1 - SS_error / SS_total
    RMSE      Root mean squared error [W]
    floor     RMSE of the average of all machines with identical inputs. No model can be better with these switches
    MAE       Mean absolute error [W]
    MAPE      Mean absolute error relative to the measured power
    bias      Mean signed error relative to the measured power
    p95       95th percentile of the absolute relative error

These are in-sample numbers: The model has seen every machine it is evaluated on. More switches nearly always look better
here, even if they only help to memorize single machines. Do not use this to pick switches for unseen machines.

    python3 validation/validate_in_sample_variation.py                                # everything. Trains ~180,000 models
    python3 validation/validate_in_sample_variation.py --switches cpu-chips tdp ram   # only combinations of these

The full matrix is written to in_sample_variation.csv. A run with fewer switches gets its own file with the switches in the
name, so that it does not replace the full matrix. An existing file is only replaced once the new one is complete.
"""
# pylint: disable=invalid-name,wrong-import-position,redefined-outer-name

import os
os.environ['OMP_NUM_THREADS'] = '1' # one process per core is faster than many threads for a small model

import argparse
import itertools
import multiprocessing
import sys
import time

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))

import xgb # pylint: disable=import-error
from validate_reference_machines import run_xgb, lookup

# The order is the column order in xgb.py. Keep it, as XGBoost breaks ties between equally good splits by column order
NUMERIC = {
    'cpu-chips': 'CPUChips',
    'cpu-freq': 'HW_CPUFreq',
    'cpu-threads': 'CPUThreads',
    'cpu-cores': 'CPUCores',
    'tdp': 'TDP',
    'release-year': 'Hardware_Availability_Year',
    'ram': 'HW_MemAmountGB',
    'turbo': 'Turbo',
}
CATEGORICAL = {
    'cpu-make': 'CPUMake',
    'form-factor': 'FormFactor',
    'vendor': 'Vendor',
    'power-profile': 'PowerProfile',
}
SWITCHES = {**NUMERIC, **CATEGORICAL}
SPLIT = 'split-chips'

DATA = pd.read_csv(os.path.join(HERE, '..', 'spec-power-data', 'data', 'spec_data_cleaned.csv'),
                   usecols=['Result_ID', *SWITCHES.values(), 'utilization', 'power'])

def use_cached_training_data():
    # xgb.train_model() reads the CSV on every call, which would take longer than the training itself
    xgb.pd.read_csv = lambda *_args, **_kwargs: DATA
    xgb.set_silent()
    # The --split-chips warning would be printed once per model. The report has it once instead
    xgb.logger.setLevel(xgb.logging.ERROR)

def combinations(switches):
    for amount in range(len(switches) + 1):
        for combo in itertools.combinations(switches, amount):
            yield combo
            if 'cpu-chips' in combo:
                yield combo + (SPLIT,)

def predict(combo):
    """Returns the xgb.py estimate for every row of the training data"""
    split = SPLIT in combo
    numeric = [col for switch, col in NUMERIC.items() if switch in combo]
    categorical = [col for switch, col in CATEGORICAL.items() if switch in combo]

    # Rows with the same key are estimated by the same model
    key = pd.DataFrame(index=DATA.index)
    for col in categorical:
        key[col] = DATA[col]
    for col in numeric:
        if DATA[col].isna().any():
            key[f"{col}_missing"] = DATA[col].isna()
    if split:
        key['chips'] = DATA.CPUChips

    groups = key.groupby(list(key.columns), dropna=False).indices.values() if len(key.columns) else [np.arange(len(DATA))]

    estimate = np.empty(len(DATA))
    for rows in groups:
        machines = DATA.iloc[rows]
        first = machines.iloc[0]
        features = [col for col in numeric if pd.notna(first[col]) and not (split and col == 'CPUChips')]
        Z = machines[features + ['utilization']].copy()
        for col in categorical:
            if pd.notna(first[col]):
                Z[f"{col}_{first[col]}"] = True

        model = xgb.train_model(Z, split, first.CPUChips)
        estimate[rows] = np.maximum(model.predict(Z), xgb.MIN_POWER_WATTS)
    return estimate

def evaluate(combo):
    power = DATA.power.to_numpy()
    error = predict(combo) - power
    relative = error / power * 100

    inputs = [SWITCHES[switch] for switch in combo if switch != SPLIT] + ['utilization']
    floor = power - DATA.groupby(inputs, dropna=False).power.transform('mean').to_numpy()

    return {
        'switches': ' '.join(combo) or '(none)',
        'amount': len([switch for switch in combo if switch != SPLIT]),
        'r2': 1 - (error ** 2).sum() / ((power - power.mean()) ** 2).sum(),
        'rmse': np.sqrt((error ** 2).mean()),
        'floor_rmse': np.sqrt((floor ** 2).mean()),
        'mae': np.abs(error).mean(),
        'mape': np.abs(relative).mean(),
        'bias': relative.mean(),
        'p95': np.percentile(np.abs(relative), 95),
        **{switch: switch in combo for switch in [*SWITCHES, SPLIT]},
    }

def check_against_cli(combos, amount):
    """The models are trained in this process. Make sure that the real CLI gives the same estimates"""
    rng = np.random.default_rng(0)
    worst = 0
    for _ in range(amount):
        combo = combos[rng.integers(len(combos))]
        machine = DATA[DATA.Result_ID == rng.choice(DATA.Result_ID.unique())]
        args = []
        for switch in combo:
            if switch == SPLIT:
                args.append('--split-chips')
                continue
            value = machine.iloc[0][SWITCHES[switch]]
            if pd.isna(value):
                continue
            if switch == 'turbo':
                value = 'yes' if value else 'no'
            elif switch in NUMERIC:
                value = int(value)
            args.append(f"--{switch}={value}")

        table, _ = run_xgb(sys.executable, os.path.join(HERE, '..', 'xgb.py'), args, [])
        estimate = pd.Series(predict(combo), index=DATA.index)[machine.index]
        for utilization, ours in zip(machine.utilization, estimate):
            theirs = lookup(table, utilization)
            worst = max(worst, abs(ours - theirs) / theirs * 100)
            if worst > 0.1:
                raise RuntimeError(f"xgb.py {' '.join(args)} gives {theirs} W at {utilization}%, but this script {ours} W")
    print(f"Check: {amount} random machines and combinations match the xgb.py CLI (largest difference {worst:.4f}%)")

def default_csv(switches):
    if len(switches) == len(SWITCHES):
        return os.path.join(HERE, 'in_sample_variation.csv')
    return os.path.join(HERE, f"in_sample_variation.{'_'.join(switches)}.csv")

def write_csv(results, path):
    """Writes to a temporary file first, so that an interruption never leaves a partial file at path"""
    path = os.path.realpath(path) # keep symlinks and replace their target
    if os.path.exists(path) and not os.path.isfile(path): # e.g. /dev/null, which must not be replaced
        results.to_csv(path, index=False, float_format='%.6g')
        return

    tmp = f"{path}.{os.getpid()}.tmp" # same folder, as os.replace is only atomic within a file system
    try:
        with open(tmp, 'w', encoding='utf-8', newline='') as f:
            results.to_csv(f, index=False, float_format='%.6g')
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)

def print_table(results):
    print(f"   {'R2':>7} {'RMSE W':>7} {'floor W':>7} {'MAE W':>7} {'MAPE':>6} {'bias':>7} {'p95':>6}  switches")
    for row in results.to_dict('records'):
        print(f"   {row['r2']:>7.4f} {row['rmse']:>7.1f} {row['floor_rmse']:>7.1f} {row['mae']:>7.1f} {row['mape']:>5.1f}%"
              f" {row['bias']:>+6.1f}% {row['p95']:>5.1f}%  {row['switches']}")

def print_switch_effects(results, switches):
    """Compares every combination with the one that only differs in this switch"""
    names = [*SWITCHES, SPLIT]
    by_combo = results.set_index(names)
    print(f"   {'switch':>14} {'RMSE W':>8} {'MAPE pp':>8} {'R2':>8} {'improves RMSE in':>17}")
    effects = []
    for switch in switches:
        active = results[results[switch]]
        if switch == 'cpu-chips':
            active = active[~active[SPLIT]] # split-chips can not be compared with a call without cpu-chips
        without = active[names].copy()
        without[switch] = False
        base = by_combo.loc[pd.MultiIndex.from_frame(without)]
        delta = {metric: active[metric].to_numpy() - base[metric].to_numpy() for metric in ('rmse', 'mape', 'r2')}
        effects.append((delta['rmse'].mean(), delta['mape'].mean(), delta['r2'].mean(), (delta['rmse'] < 0).mean() * 100, switch))
    for rmse, mape, r2, share, switch in sorted(effects):
        print(f"   {switch:>14} {rmse:>+8.1f} {mape:>+8.1f} {r2:>+8.4f} {share:>16.0f}%")

def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--switches', nargs='+', choices=list(SWITCHES), default=list(SWITCHES), metavar='SWITCH',
                        help=f"Only combine these switches. --split-chips is added with cpu-chips. Choices: {', '.join(SWITCHES)}")
    parser.add_argument('--csv', help='Where to write the results of all combinations (default: validation/in_sample_variation.csv, '
                                      'or validation/in_sample_variation.<switches>.csv if --switches leaves some out)')
    parser.add_argument('--top', type=int, default=10, help='How many of the best and worst combinations are printed')
    parser.add_argument('--jobs', type=int, default=os.cpu_count(), help='Parallel processes (default: all cores)')
    parser.add_argument('--check', type=int, default=10, help='How many random estimates are compared with the real CLI first')
    args = parser.parse_args()

    use_cached_training_data()
    switches = [switch for switch in SWITCHES if switch in args.switches]
    csv_path = args.csv or default_csv(switches)
    combos = list(combinations(switches))
    check_against_cli(combos, args.check)

    results = []
    start = time.time()
    with multiprocessing.Pool(args.jobs, initializer=use_cached_training_data) as pool:
        for result in pool.imap_unordered(evaluate, combos):
            results.append(result)
            if len(results) % 50 == 0 or len(results) == len(combos):
                print(f"\r{len(results)} / {len(combos)} combinations, {time.time() - start:.0f} s", end='', file=sys.stderr, flush=True)
    print(file=sys.stderr)

    results = pd.DataFrame(results).sort_values(['rmse', 'switches'], ignore_index=True)
    write_csv(results, csv_path)

    print(f"\n## Training data: {DATA.Result_ID.nunique()} machines, {len(DATA)} rows, "
          f"power {DATA.power.mean():.1f} W +/- {DATA.power.std(ddof=0):.1f} W (standard deviation)")
    if results[SPLIT].any():
        # Replaces the warning of xgb.py, which is silenced in use_cached_training_data()
        for chips, machines in DATA.groupby('CPUChips').Result_ID.nunique().items():
            if machines < xgb.MIN_MACHINES:
                print(f"   WARNING: With split-chips the models for {chips} chips are trained on only {machines} machines (recommended: at least "
                      f"{xgb.MIN_MACHINES}). They mostly memorize these machines and are unreliable for any other machine.")

    print(f"\n## Spread over all {len(results)} combinations")
    print(f"   {'':>7} {'min':>8} {'median':>8} {'max':>8}")
    for metric in ('r2', 'rmse', 'mae', 'mape', 'p95'):
        print(f"   {metric:>7} {results[metric].min():>8.4g} {results[metric].median():>8.4g} {results[metric].max():>8.4g}")

    print(f"\n## Best {min(args.top, len(results))} combinations by RMSE")
    print_table(results.head(args.top))
    print(f"\n## Worst {min(args.top, len(results))} combinations by RMSE")
    print_table(results.tail(args.top))
    print('\n## Best combination per amount of switches (split-chips is not counted)')
    print_table(results.drop_duplicates('amount').sort_values('amount'))
    print('\n## No switches and all switches')
    print_table(results[(results.amount == 0) | (results.amount == len(switches))])

    print('\n## Average effect of adding a switch to an otherwise identical combination')
    print_switch_effects(results, switches + ([SPLIT] if 'cpu-chips' in switches else []))

    print(f"\nAll combinations: {os.path.abspath(csv_path)}")

if __name__ == '__main__':
    main()
