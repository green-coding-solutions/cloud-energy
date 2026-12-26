# pylint: disable=redefined-outer-name,invalid-name

import sys
import os
import time
import json
import logging
import platform
import pandas as pd
import numpy as np
import warnings
from xgboost import XGBRegressor

logger = logging.getLogger(__name__)
logger.addHandler(logging.StreamHandler())
logger.setLevel(logging.INFO)

# In learning curves on the 1 and 2 chip machines the error rises quickly with fewer training machines than this
MIN_MACHINES = 30

MIN_POWER_WATTS = 0.01

def train_model(Z, split_chips, cpu_chips, verbose=False):

    df = pd.read_csv(f"{os.path.dirname(os.path.abspath(__file__))}/spec-power-data/data/spec_data_cleaned.csv")

    X = df.copy()
    X = pd.get_dummies(X, columns=['CPUMake', 'FormFactor', 'Vendor', 'PowerProfile'])

    if split_chips:
        logger.info('Training data will be restricted to the following amount of chips: %d', cpu_chips)

        X = X[X.CPUChips == cpu_chips] # Fit a model for every amount of CPUChips

    if X.empty:
        raise RuntimeError(f"The training data does not contain any servers with a chips amount ({cpu_chips}). Please select a different amount.")

    machines = X['Result_ID'].nunique()
    if split_chips and machines < MIN_MACHINES:
        logger.warning('--split-chips leaves only %d machines with %d chips to train on (recommended: at least %d). The model mostly memorizes these machines. Only use the estimates if your machine is identical to one in the training data. For any other machine they are unreliable.', machines, cpu_chips, MIN_MACHINES)

    y = X.power

    X = X[Z.columns] # only select the supplied columns from the command line

    logger.info('Model will be trained on the following columns and restrictions: \n%s', Z)

    # Setting an intercept is something that could be helpful in the data theoretically as no machine starts
    # at 0 W. So setting a 10p, 25p or even simply the lowest value could theoretically lead to quicker convergence.
    # However setting this param is generally not recommended anymore if training data is sufficient.
    # With an un-split dataset we have no such problem. But with --split-chips --cpu-chips 8 it might actually be helpful
    # However in training we could not see any benefit neither in accuarcy nor in used boosted rounds
    # 1600 would be the auto determine intercept for --split-chips --cpu-chips 8 in testing on 18. Dec 2026
    # params['base_score'] = 1600

    model = XGBRegressor()
    model.fit(X,y)

    if verbose: # rather costly, thus behind a flag
        df = model.get_booster().trees_to_dataframe()
        logger.info(df[df.Feature != "Leaf"].groupby("Tree").Feature.nunique().max())

        roots = df[df.Node == 0]
        logger.info(roots[["Tree", "Feature", "Split", "Gain"]].head(10))  # root of each tree
        logger.info(roots.Feature.value_counts())

        config = json.loads(model.get_booster().save_config())
        tree_params = config["learner"]["gradient_booster"]["tree_train_param"]

        logger.info('Model intercept: %f', model.intercept_[0])
        logger.info('Used boosting rounds: %d', model.get_booster().num_boosted_rounds())
        logger.info("max_depth: %s", tree_params["max_depth"])
        logger.info("min_child_weight: %s", tree_params["min_child_weight"])
        logger.info("gamma: %s", tree_params["min_split_loss"])

    return model


def infer_predictions(model, Z):

    predictions = {}

    # The training data only has utilization in steps of 10, so the model has no other distinct values
    for i in range(0,110,10):
        Z['utilization'] = i
        # XGBoost can predict below zero for parameters far from the training data.
        # Clamp before interpolating, so that negative anchors do not skew the values between them.
        predictions[float(i)] = max(model.predict(Z)[0], MIN_POWER_WATTS)
    return predictions

def interpolate_helper(predictions, lower, upper, step=501):

    diff = int(upper-lower)
    diff_value = predictions[upper] - predictions[lower]

    for i in np.linspace(0, diff, step):
        # The clamp only catches float rounding, as both anchors are already >= MIN_POWER_WATTS
        predictions[round(lower+i, 2)] = max(predictions[lower]+((diff_value/diff)*i), MIN_POWER_WATTS)

    return predictions

def interpolate_predictions(predictions):
    for lower in range(0, 100, 10):
        predictions = interpolate_helper(predictions, float(lower), float(lower + 10), 1001)

    return predictions

def set_silent():
    # sadly some libs have future warnings we need to suppress for
    # silent mode to work in bash scripts
    warnings.simplefilter(action='ignore', category=FutureWarning)
    logger.setLevel(logging.WARNING)

if __name__ == '__main__':

    import argparse

    parser = argparse.ArgumentParser()

    parser.add_argument('utilization',
        nargs='?',
        type=float,
        help='One-shot mode: CPU utilization (0-100) to print the Wattage for and exit. Reads from STDIN if omitted'
    )
    parser.add_argument('--cpu-chips', type=int, help='Number of CPU chips. Used as a model feature unless --split-chips is set')
    parser.add_argument('--split-chips',
        action='store_true',
        help='Train only on machines with the same amount of chips as --cpu-chips instead of using it as a model feature'
    )
    parser.add_argument('--cpu-freq', type=int, help='CPU frequency')
    parser.add_argument('--cpu-threads', type=int, help='Number of CPU threads')
    parser.add_argument('--cpu-cores', type=int, help='Number of CPU cores')
    parser.add_argument('--release-year', type=int, help='Release year of the CPU')
    parser.add_argument('--tdp', type=int, help='TDP of the CPU')
    parser.add_argument('--ram', type=int, help='Amount of DRAM for the bare metal system')
    parser.add_argument('--cpu-make', type=str, help='The make of the CPU (intel, amd, ampere or nvidia)')
    parser.add_argument('--turbo', type=str, choices=['yes', 'no'], help='Whether Turbo Boost is enabled on the CPU')
    parser.add_argument('--form-factor',
        type=str,
        choices=['1U', '2U', '3U', '4U', '5U', '6U', '8U', '10U', 'Tower', 'Blade'],
        help='The form factor of the server'
    )
    parser.add_argument('--vendor',
        type=str,
        choices=['hpe', 'lenovo', 'fujitsu', 'supermicro', 'dell', 'other'],
        help='The vendor of the server'
    )
    parser.add_argument('--power-profile',
        type=str,
        choices=['power-saver', 'balanced', 'performance'],
        help='Coarse power setting of the system. See the README for how power plans, governors and CPU caps map to it'
    )
    parser.add_argument('--auto', action='store_true', help='Force auto detect. Will not overwrite supplied arguments')

    parser.add_argument('--vhost-ratio',
        type=float,
        help='Virtualization ratio of the system. Input numbers between (0,1].'

    )
    parser.add_argument('--silent',
        action='store_true',
        help='Will suppress all debug output. Typically used in production.'
    )

    parser.add_argument('--energy',
        action='store_true',
        help='Switches to energy mode. The output will be in Joules instead of Watts. \
        This is achieved by multiplying the interval between inputs with the estimated wattage'
    )

    parser.add_argument('--autoinput', action='store_true', help='Will get the CPU utilization through psutil.')
    parser.add_argument('--interval', type=float, help='Interval in seconds if autoinput is used.', default=1.0)
    parser.add_argument('--dump', action='store_true', help='Dump all predicitions to STDOUT.')
    parser.add_argument('--dump-hashmap', action='store_true', help='Dump all predicitions to STDOUT as bash hashmap.')
    parser.add_argument('--verbose', action='store_true', help='Show model training details for debugging and evaluation')

    args = parser.parse_args()

    if args.utilization is not None and not 0 <= args.utilization <= 100:
        parser.error('Utilization must be between 0 and 100')

    if args.utilization is not None and (args.energy or args.autoinput or args.dump or args.dump_hashmap):
        parser.error('A one-shot utilization can not be combined with --energy, --autoinput, --dump or --dump-hashmap')

    if args.verbose and (args.dump or args.dump_hashmap):
        parser.error('--verbose can not be combined with --dump or --dump-hashmap')

    # One-shot mode is silent by default, but must not swallow the output of --verbose
    if args.silent or args.dump or args.dump_hashmap or (args.utilization is not None and not args.verbose):
        set_silent()

    if args.auto:
        logger.info('Auto mode was requested. Running auto detect on the system.')

        import auto_detect

        data = auto_detect.get_cpu_info(logger)

        logger.info('The following data was auto detected: %s', data)

        # only overwrite not already supplied values
        args.cpu_freq = args.cpu_freq or data['freq']
        args.cpu_threads = args.cpu_threads or data['threads']
        args.cpu_cores = args.cpu_cores or data['cores']
        args.tdp = args.tdp or data['tdp']
        args.ram = args.ram or data['mem']
        args.cpu_make = args.cpu_make or data['make']
        args.cpu_chips = args.cpu_chips or data['chips']

    if args.split_chips and not args.cpu_chips:
        parser.error('--split-chips needs --cpu-chips (or --auto to detect it)')

    if not args.vhost_ratio:
        args.vhost_ratio = 1.0

    if platform.system() == 'Darwin' and args.autoinput and args.interval < 0.5:
        print('''
                Under MacOS the internal values are updated every 0.5 seconds by the kernel if you use the host_statistics call.
                There is another way to get the cpu utilization by using the host_processor_info call.
                Psutils uses host_statistics so intervals under 0.5 are not sensible. We have opened a discussion here:
                https://github.com/giampaolo/psutil/issues/2368
                If you want a higher resolution you can use the cpu-utilization_mac.c file in the demo-reporter folder.
              ''')
        sys.exit(1)

    Z = pd.DataFrame.from_dict({
        'CPUChips': [None if args.split_chips else args.cpu_chips],
        'HW_CPUFreq' : [args.cpu_freq],
        'CPUThreads': [args.cpu_threads],
        'CPUCores': [args.cpu_cores],
        'TDP': [args.tdp],
        'Hardware_Availability_Year': [args.release_year],
        'HW_MemAmountGB': [args.ram],
        'CPUMake': [args.cpu_make],
        'FormFactor': [args.form_factor],
        'Vendor': [args.vendor],
        'PowerProfile': [args.power_profile],
        'Turbo': [None if args.turbo is None else args.turbo == 'yes'],
        'utilization': [0.0]
    })

    Z = pd.get_dummies(Z, columns=['CPUMake', 'FormFactor', 'Vendor', 'PowerProfile'])

    Z = Z.dropna(axis=1)

    if list(Z.columns) == ['utilization'] and not args.split_chips:
        logger.warning('No machine parameters were supplied. The output is the average of all machines in the training data and not an estimate for this machine. Use --auto to detect them.')


    logger.info('vHost ratio is set to %s', args.vhost_ratio)

    trained_model = train_model(Z, args.split_chips, args.cpu_chips, args.verbose)

    inferred_predictions = infer_predictions(trained_model, Z)
    interpolated_predictions = interpolate_predictions(inferred_predictions)

    if args.utilization is not None:
        print(interpolated_predictions[round(args.utilization, 2)] * args.vhost_ratio)
        sys.exit(0)

    if args.dump:
        for key, val in interpolated_predictions.items():
            print(key, ':', val*args.vhost_ratio, flush=True)
        sys.exit(0)

    if args.dump_hashmap:
        print('#!/usr/bin/env bash')
        print('set -eu')
        print('declare -A cloud_energy_hashmap')
        for key, val in interpolated_predictions.items():
            print(f'cloud_energy_hashmap[{key:.2f}]={val*args.vhost_ratio}', flush=True)
        sys.exit(0)

    input_source = input
    if args.autoinput:
        import psutil
        def cpu_utilization(_):
            cpu_util = psutil.cpu_percent(args.interval)
            return str(cpu_util)

        input_source = cpu_utilization


    current_time = time.time_ns()
    logger.info('-------------------------------------------------------------')
    logger.info('Model is ready to go. Type in a CPU % value between 0 and 100. The output will be the estimated power in Watts')
    while True:
        line = input_source("> ")

        utilization = float(line.strip())
        if utilization < 0 or utilization > 100:
            raise ValueError("Utilization can not be over 100%. If you have multiple CPU cores please divide by cpu count.")

        if args.energy:
            print(interpolated_predictions[utilization] * args.vhost_ratio * \
                (time.time_ns() - current_time) / 1_000_000_000, flush=True)
            current_time = time.time_ns()
        else:
            print(interpolated_predictions[utilization] * args.vhost_ratio, flush=True)
