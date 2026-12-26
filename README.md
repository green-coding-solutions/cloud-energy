Part of the Green Software Landscape

[![Device Measurement](https://raw.githubusercontent.com/bundesverband-green-software/landscape/refs/heads/main/badges/device-measurement.svg)](https://landscape.bundesverband-green-software.de)

Cloud Energy is a locally trainable and runnable ML Model (based on XGBoost) to estimate
power consumption [W] from CPU Utilization.

The model works everywhere where Python runs but can ingest live data best on *NIX Systems. 

# Table of Contents

- [Installation](#installation)
  + [Rebuild Training Data](#re-build-training-data)
- [Use](#use)
  + [Recommended flags](#recommended-flags)
  + [Optional flags](#optional-flags)
  + [Demo Reporter](#demo-reporter)
- [Overview](#overview)
- [Background](#background)
- [Discovery of the parameters](#discovery-of-the-parameters)
- [Model Details / EDA](#model-details-eda)
- [Interpolation for output](#interpolation-for-output)
- [Results](#results)
- [Assumptions & Limitations](#assumptions-limitations)
- [TODO](#todo)
- [Credits](#credits)
- [License](#license)

## Installation

Needs at least python 3.11

```
python3 -m venv .venv
source .venv/bin/activate
pip3 install -r requirements.txt
```

The training data is not part of this repository. It lives in the
[spec-power-data](https://github.com/green-coding-solutions/spec-power-data) repository, which is included as a
git submodule in `./spec-power-data`. The model needs it, so you must fetch it:

```bash
git submodule update --init
```

Or clone with `git clone --recurse-submodules` in the first place.

The only file the model needs is `./spec-power-data/data/spec_data_cleaned.csv`.

### Re-build training data
If you want to rebuild the training data please follow the README in the `spec-power-data` repository. Commit the
result there, then update the submodule pointer and the expected values in `tests/validate-*.sh` in this repository.

## Use
You must call the python file `ols.py` or `xgb.py`. 
This file is designed to accept streaming inputs.

A typical call with a streaming binary that reports CPU Utilization could look like
so: 
```
$ ./static-binary | python3 xgb.py --tdp 240 
191.939294374113
169.99632303510703
191.939294374113
191.939294374113
191.939294374113
191.939294374113
194.37740205685841
191.939294374113
169.99632303510703
191.939294374113
....
```

Since all possible outputs are infered directly into a dict the model is highly
performant to use in inline reporting scenarios.

To get the Wattage for a single utilization supply it as an argument without `--`. `xgb.py` then prints only that value and exits:
```
$ python3 xgb.py --tdp 240 50
```
The utilization must be between 0 and 100 and is rounded to two decimals. This can not be combined with `--energy`,
`--autoinput`, `--dump` or `--dump-hashmap`.

### Recommended flags

We recommend to call `xgb.py` with these flags and to add `--split-chips`:

| Flag | Value |
|------|-------|
| `--cpu-chips` | Number of installed CPU chips |
| `--cpu-freq` | Base frequency in MHz |
| `--cpu-threads` | CPU threads over all chips |
| `--cpu-cores` | Physical CPU cores over all chips |
| `--tdp` | TDP of the CPU in Watts |
| `--ram` | Memory in GB |
| `--release-year` | Release year of the CPU |
| `--cpu-make` | `intel`, `amd`, `ampere` or `nvidia` |
| `--turbo` | `yes` or `no`: whether Turbo Boost is enabled |
| `--split-chips` | No value. Trains only on machines with the same amount of chips |

```
$ ./static-binary | python3 xgb.py --cpu-chips 1 --cpu-freq 3700 --cpu-threads 6 --cpu-cores 6 --tdp 80 --ram 64 --release-year 2018 --cpu-make intel --turbo no --split-chips
```

- Leave out a flag if you do not know its value. `--split-chips` needs `--cpu-chips` though.
- `--auto` tries to detect all of these values except `--release-year` and `--turbo`. You still have to add `--split-chips`.
- Leave out `--split-chips` if `xgb.py` warns that too few machines are left to train on (currently with 8 chips), unless
  your machine is identical to one in the training data.

On the three machines in `validation/reference_machines.json` that are not in the training data, the mean absolute error
is 27% with these flags and 38% without `--split-chips`. Also adding `--form-factor`,
`--vendor` and `--power-profile` gives 30%. All three have one chip, so this is only an indication. To reproduce the 27%:

```
$ python3 validation/validate_reference_machines.py --flags basic --extra-args=--split-chips
```

### Optional flags

Use `--verbose` to print details of the trained model to STDERR. It can not be combined with `--dump` or
`--dump-hashmap`, and `--silent` suppresses it.

Use `--turbo yes` or `--turbo no` if you know whether Turbo Boost is enabled on the CPU. Without
the flag the model does not use Turbo Boost as a feature.

The training data holds this in the `Turbo` column. It is derived from the BIOS settings and notes of
each result. A result that does not determine the status counts as `yes`, because that is the BIOS default.
The flag improves the estimates only slightly, and on some configurations `--turbo no` gives a higher
estimate than `--turbo yes`, so do not read the difference between the two as the power cost of Turbo Boost.

`--cpu-chips` is a normal model feature. Add `--split-chips` to train the model only on machines with the same amount
of chips instead (the behaviour before this flag existed). `--split-chips` needs `--cpu-chips` or `--auto`.
`ols.py` supports the flag too (needs `--cpu-chips`, as it has no `--auto`).
Both scripts print a warning to stderr if the split leaves too few machines to train on: fewer than 30 in `xgb.py`, and
fewer than 20 or 3 per parameter (whichever is higher) in `ols.py`. XGBoost then mostly memorizes the few machines it has seen. Only use the
estimates if your machine is identical to one in the training data, as they are unreliable for any other machine.
The linear model in `ols.py` does not memorize, so its estimates are only approximate even for identical machines.

Three more optional flags describe the server. Without them the model does not use these features. `--auto` does not
detect them.

- `--form-factor`: `1U`, `2U`, `3U`, `4U`, `5U`, `6U`, `8U`, `10U`, `Tower` or `Blade`
- `--vendor`: `hpe`, `lenovo`, `fujitsu`, `supermicro`, `dell` or `other`
- `--power-profile`: `power-saver`, `balanced` or `performance`

`--power-profile` is a coarse mix of operating system settings and CPU caps:

| Profile | Windows | Linux | Other |
|---------|---------|-------|-------|
| `power-saver` | Power Saver plan | `powersave` and `conservative` governors | Any CPU cap wins over the plan or governor: maximum processor state below 100%, frequency limit or boost limit. Efficiency modes in the BIOS count if the OS settings say nothing |
| `balanced` | Balanced plan | `ondemand` and `schedutil` governors | Results without a clear OS setting are assumed to be balanced |
| `performance` | High Performance plan | `performance` governor | Only without a CPU cap |

Keep these limits in mind:

- `performance` is based on a single machine in the training data. Depending on the other parameters it either changes
  nothing or moves the estimate towards that one result, so it is not a reliable estimate.
- The values of `--power-profile` are not a ranking. On some configurations `balanced` gives a higher estimate than
  `power-saver` and on others a lower one, as many results are tuned far beyond their named profile.
- `3U` and larger, as well as `Blade`, have only a few machines each.
- In a cross-validation with machines held out, `--vendor` improved the estimates the most. `--form-factor` did not improve them.

### Demo Reporter

If you want to use the demo reporter to read the CPU utilization there is a C reporter
in the `demo-reporter` directory (`cpu-utilization.c` for Linux, `cpu-utilization_mac.c` for macOS).
Prebuilt static Linux binaries (`static-binary-linux-amd64` / `-arm64`) are included.

Compile it with `make` in the `demo-reporter` directory. It builds a static binary on Linux (`static-binary-linux-<amd64|arm64>`) and `static-binary-macos-<amd64|arm64>` on macOS (macOS can not link fully static). `make docker-linux` builds both Linux architectures through Docker.

Then run it with the binary, e.g. `./static-binary-linux-amd64`. It prints the system CPU utilization in percent once per interval (`-i` in ms, default 1000).

Or feed it directly to the model with: `./static-binary-linux-amd64 | python3 xgb.py --tdp ....`

The reporters work like the CPU utilization reporters of the Green Metrics Tool, but calculate the utilization
themselves and print only the number. `-x` prepends a timestamp, which `xgb.py` cannot read.


## Overview
This repository contains the code, and through the `spec-power-data` submodule the needed data, to train a
Linear Model (OLS) / XGBoost for the [SPECPower data set](https://www.spec.org/power_ssj2008/).

The models are built with dynamic variables designed to work 
in different cloud environments where some information may not be available.

Its use is the estimation of the current power draw of the whole machine in 
Watts.

Currently the model supports following variables:
- CPU Utilization `[float [0-100]]`
    + The utilization of all your assigned threads cumulative and normalized to 0-100
- CPU Chips `[integer [1,)]`
    + The CPU chips installed on the mainboard. Most machines have either 1 or 2.
    + If you do not know this value rather leave it off.
    + It is a model feature like the other parameters. With `--split-chips` the model is instead trained only
      on the machines with the same amount of chips. The training data has 173 machines with 1 chip, 268 with 2,
      41 with 4 (all Intel) and 7 with 8 (all Intel), so a split model for 4 or 8 chips is trained on very few machines.
- CPU Threads `[integer [1,)]`
    + The total amount of CPU threads over all installed chips.
    + Example: The CPU has 10 physical cores with two threads each and two chips installed you enter 10 * 2 * 2 = 40.
    + Please note that if you are restricted to use only a subset of the threads, like it is typical \
      in virtualized or containerized environments you still enter the full capacity of the CPU. The ratio assigned \
      to you is handled by the parameter `vHost Ratio`
- CPU Cores `[integer [1,)]`
    + Threads and cores do not have to be equal. When Hyperthreading is active the amount of threads
    + is typically greater than the amount of cores.
    + If you do not know how many phyiscal cores you really have rather do not supply this argument
- CPU Frequency `[integer [1,)]`
    + The base frequency of the processor in MHz.
    + This value is only used in the XGBoost variant of the model
- CPU Make `[str]`
    * One of "intel", "amd", "ampere" or "nvidia"
- Release year `[int]`
    + ex. 2021
    + The training data only contains hardware from 2018 on
- RAM `[integer (0,]]`
    * in Gigabytes
- TDP `[integer (0,]]`
    + In Watts
    + The thermal design power of the CPU in your system. This value you typically find only on the data sheet online.
- vHost Ratio `[float (0,1])`
    + The vHost ratio on the system you are on. If you are on a bare metal machine this is 1
    + If you are a guest and have e.g. 24 of the 96 Threads than the ratio would be 0.25
    + Currently the model cannot account for non-balanced CPU and memory ratios.

Only the CPU Utilization parameter is mandatory. All other paramters are optional. \
vHost ratio is assumed to be 1 if not given.

You are free to supply only the utilization or as many additional parameters that
the model supports. The model will then be retrained on the new configuration on the spot.

Typically the model gets more accurate the more parameters you can supply. Please see the *Assumptions & Limitations* part at the end to get an idea how accurate the model will be in different circumstances.

## Background

Typically in the cloud, especially when virtualized, it is not posssible to 
access any energy metrics either from the [ILO](https://en.wikipedia.org/wiki/HP_Integrated_Lights-Out) / [IDRAC](https://en.wikipedia.org/wiki/Dell_DRAC) 
controllers or from [RAPL](https://en.wikipedia.org/wiki/Perf_(Linux)#RAPL).

Therfore power draw must be estimated.

Many approaches like this have been made so far:
- https://www.cloudcarbonfootprint.org/
- https://greenpixie.com/
- https://medium.com/teads-engineering/evaluating-the-carbon-footprint-of-a-software-platform-hosted-in-the-cloud-e716e14e060c#3bf5

Cloud Carbon Footprint and Teads operate on Billing data and are too coarse 
for a fast paced development that pushes changing code on a daily basis.

Teads could theoretically solve this, but is strictily limited to AWS EC2. Also
it provides no interface out of the box to inline monitor the emissions.

Therefore we created a model out of the SPECPower dataset that also can be used
in real-time.

## Discovery of the parameters

At least utilization is needed as an input parameter.

You need some small script that streams the CPU utilization as pure float numbers
line by line.

The solution we are using is a modified version of our [CPU Utilization reporter
from the Green Metrics Tool](https://github.com/green-coding-solutions/green-metrics-tool/tree/main/metric_providers/cpu/utilization/procfs/system).

This one is tailored to read from the procfs. You might need something different in your case ...

### Hyperthreading

HT can be easily checked if the core-id is similar to the processor id.

Last Core-ID should be processor_id+1
If Last core ID is > processor_id+2  then HT is enabled

Alternatively looking at `lscpu` might reveal some infos.

### SVM / VT-X / VT-D / AMD-V ...
The presence of virtualization can be checked by looking at:

`/dev/kvm`

If that directory is present this is a strong indicator, that virtualization is enabled.

One can also install cpu-checker and then run 
`sudo apt install kvm-ok -y && sudo kvm-ok`

This will tell with more checks if virtualization is on. even on AMD machines.

However in a vHost this might not work at all, as the directory is generally hidden.

Here it must be checked if a virtualization is already running through:
`sudo apt install virt-what -y && sudo virt-what`

Also `lscpu` might provide some insights by having these lines:

```
Virtualization features:
  Hypervisor vendor:     KVM
  Virtualization type:   full
```  

### Hardware prefetchers

There are actually many to disable:
The above mentioned processors support 4 types of h/w prefetchers for prefetching data. There are 2 prefetchers associated with L1-data cache (also known as DCU DCU prefetcher, DCU IP prefetcher) and 2 prefetchers associated with L2 cache (L2 hardware prefetcher, L2 adjacent cache line prefetcher).

There is a Model Specific Register (MSR) on every core with address of 0x1A4 that can be used to control these 4 prefetchers. Bits 0-3 in this register can be used to either enable or disable these prefetchers. Other bits of this MSR are reserved.

However it seems that for some processors this setting is only available in the BIOS
as it is not necessary disclosed info by Intel how to disable it.
For servers it seems quite standard to do be an available feature apparently ...

https://stackoverflow.com/questions/54753423/correctly-disable-hardware-prefetching-with-msr-in-skylake
https://stackoverflow.com/questions/55967873/how-can-i-verify-that-my-hardware-prefetcher-is-disabled
https://stackoverflow.com/questions/784041/how-do-i-programmatically-disable-hardware-prefetching
https://stackoverflow.com/questions/19435788/unable-to-disable-hardware-prefetcher-in-core-i7
https://stackoverflow.com/questions/784041/how-do-i-programmatically-disable-hardware-prefetching


### Other variables
Other variables to be discovered like CPU Make etc. can be found in these locations typically:

- `/proc/stat`
- `/proc/memory`
- `/proc/cpuinfo`
- `/sys/devices/virtual/dmi`
- `dmidecode`
- `lspci`
- `lshw`
- `/var/log/dmesg`

Informations like the vHost-Ratio you can sometimes see in `/proc/stat`, but this
info is usually given in the machine selector of your cloud provider.

If you cannot find out specific parameters the best thing is: Write an email to your cloud provider and ask :)

## Model Details / EDA

- Model uses SPECPower raw data
    + It is stored in `./spec-power-data` (git submodule). The model trains on `./spec-power-data/data/spec_data_cleaned.csv`
    + The current training data holds 530 machines: Of the 931 valid Single Node results in the raw data only those with a CPU from Skylake (Intel, 2015) on are used. CPUs before Skylake are too different from today's CPUs. The data pipeline drops all results with hardware available before 2016 and, by name, the Haswell and Broadwell CPUs (Xeon E5 / E7 v3 and v4) that were still sold in 2016 and 2017
    + 332 machines are Intel, 191 AMD and 7 ARM (6 Ampere and 1 NVIDIA)
    + The TDP is not part of SPECPower. It comes from CPU spec sheets and a manually maintained lookup file
    + The training data from 2022 (619 machines) is kept as a backup in `./spec-power-data/data/legacy`. It is the last version with an `Architecture` column
    + See the repo for details and if needed manual data update
    + We update data about once a year

The EDA is currently only on Kaggle, where you can see how we selected the subset of the 
available variables and their interaction in our [Kaggle notebook](https://www.kaggle.com/code/arne3000/spec-power-eda-pass-2)

In order to create some columns we inspected the `SUT_BIOS` and `SUT_Notes` fields
and created some feature columns dervied from them. Here is a quick summary:

- *BIOS_P_States_Enabled*
    + P-states are a power feature. P-State = 1 is the base frequency
    + Setting P-states to off will set P-State to max non-turbo (aka 1) (https://www.thomas-krenn.com/en/wiki/Disable_CPU_Power_Saving_Management_in_BIOS)
    + All P-States greater than 1 are power efficient states: https://www.thomas-krenn.com/en/wiki/Processor_P-states_and_C-states

- *BIOS_Memory_Setting_Changed*
    + When we found infos like "DDR Frequency set to 1066 MHz" we considered this memory tuning

- *BIOS_HT_Enabled*
    + We found Hyperthreading mostly not mentioned, but when than turned on. Which should be the default anyway.
    
- *BIOS_VT_Enabled*
    + Virtualization was sometimes disabled, which is also very often the default
    + However we believe it is almost always on in cloud environments, as it is for instance a prerequiste for KVM (EC2 hypervisor)
    + Includes SVM from AMD
   
- *BIOS_Turbo_Boost_Enabled*
    + Turbo Boost was very often turned off, which is a clear sign of tuning
    + Turbo Boost is almost always on by default
   
- *BIOS_C_States_Enabled*
    + C-States are a power saving feature. If they are fixed to a certain state this could well be considered tuning, as this is non default and very untypical for the cloud
   
- *BIOS_Prefetchers_Enabled*
    + Prefetchers like DCU Prefetcher, Adjacent Cache Line Prefetch, MLC Spatial Prefetcher etc. are almost always on by default
    + Most systems however have these disabled.
    + We do not know the typical state in the cloud here.

### Unclear data in SUT_BIOS / SUT_Notes

Some info we thought might be related to energy, but we could not make sense of them.
If you can, please share and create and create a Pull Request:

- The cores were mostly fixed to a JVM instance: *Each JVM instance was affinitized two logical processors on a single socket.*
    + We do not know if this optimizing for the benchmark or a SPECPower requirement.
    + Therefore not processed further

- We found however settings with TurboBoost on and then the *Maximum Processor State: 100%.* was set. 
    + We are not exactly sure what that means, but it could indicate that TurboBoost although enabled could never be executed ...

- We found settings like *SATA Controller = Disabled*
    + This setting was mostly set cause the machines were running on PCIe / M2 disks

- *Set "Uncore Frequency Override = Power balanced" in BIOS.* or *Power Option: Power Saver* or *"Power Mode: Balanced"*
    + Unsure what does translates to really since "power balanced" has no defined meaning and changes for every vendor.
    + Balanced might for instance include TurboBoost On for one vendor and Off for another

- *DEMT -enabled.*
    + Dynamic energy management
    + Ignored cause we do not know how this really affects energy consumption

- *Memory Data Scrambling: Disable* / *Set "Memory Patrol Scrub = Disabled"*
    + Ignored cause we do not know how this really affects energy consumption

- *EIST* is sometimes enabled and sometimes not. Although it can be a power saving feature it alone says nothing about power itself.
    + We believe this column holds no information on its own

- ASPM Support - Power saving for PCIe
    + Ignored cause we do not know how this really affects energy consumption

-  'USB Front Port Disabled.',
    + Ignored cause we do not know how this really affects energy consumption
    + Also we believe this is cloud standard

- *CPU Power Management set to DAPC*
    + Dell only feature for energy. Did not look into further

- *EfficiencyModeEn = Enabled*
    + Too few entries with feature

- *SGX enabled / disabled* 
    + is also very curious ... unclear what the cloud setting is


## Interpolation for output

Like all tree based models our XGBoost model can only predict what it has seen so 
far.

Since the original data from SPECPower only has information for every 10% of 
utilization the model will by default for instance give the same value for 6%
as well as for 7%.

To combat this behaviour we interpolate between the utilization steps of the training
data: 0, 10, 20 ... 100. The output at these steps is the prediction of the model.

The data is just interpolated linearly. The interpolation is done directly 
when the `xgb.py` script is starting and thus all possible infered values for 
utilization (0.00 - 100.00) are stored in a dict.
This makes the model extremely performant at the cost of a minimal memory cost.

## Results

These results predate the current training data and have not been re-run with it. Also neither of the two machines
is part of the current training data.

We have first compared the model against a machine from SPECPower that we 
did not include in the model training: [Hewlett Packard Enterprise Synergy 480 Gen10 Plus Compute Module](https://www.spec.org/power_ssj2008/results/res2022q1/power_ssj2008-20211207-01142.html)

This machine is comprised of 10 identical nodes, therefore the power values
have to be divided by 10 to get the approximate value that would have resulted 
if only one node was tested individually.

An individual node has the following characteristics as model parameters:
- --cpu-freq 2300
- --tdp 270
- --ram 256
- --cpu-threads 160
- --cpu-chips 2

![hp_synergy_480_Gen10_Plus.png](/img/hp_synergy_480_Gen10_Plus.png)


This is the comparison chart:

Secondly we have bought a machine from the SPECPower dataset: [FUJITSU Server PRIMERGY RX1330 M3](https://www.spec.org/power_ssj2008/results/res2017q2/power_ssj2008-20170315-00744.html)

The machine has the following characteristics as model parameters:
- --cpu-freq 3500
- --tdp 24
- --ram 16
- --cpu-threads 8
- --cpu-chips 1

This is the comparison chart for the SPEC data vs our modelling:
![fujitsu_TX1330_SPEC.png](/img/fujitsu_TX1330_SPEC.png)


This is the comparison chart where we compare the standard BIOS setup against the *tuning* settings from SPECPower:
![fujitsu_TX1330_measured.png](/img/fujitsu_TX1330_measured.png)

### Summary
- We can see that the SDIA model in its current form cannot account for the idle state of the machine and thus always underestimates here
- The SDIA model underestimates 1-chip machines and greatly over-estimates 2-chip machines
    + Taken into account that for 2-chip machines we only have SPECPower data at the moment and no real world data
- The linear model is good for parameter exploration, but delivers badly fitted results
- The XGBoost model is able to estimate a real world 1-chip machine and an out of sample 2-chip machine from SPECPower very nicely.
    + However it tends to under-estimate
- We see suprisingly no efficiency gain from applying the SPECPower BIOS settings but rather a smoothing of the curve. The reason to that is currently unknown.




## Comparison with Interact DC variable selection

Run the `interact_validation.py` to see a K-Folds comparison of our variable 
selection against the one from Interact DC.

Without Hyperparameter Tuning when comparing the available variables in the cloud
they are about the same.

## Assumptions & Limitations
- The model was trained on the SPECpower dataset which almost exclusively includes compute focussed machines. This means it will not be accurate for memory-heavy machines like database servers or ML machines that tend to use GPUs/TPUs or even ASICS
- The training data only contains CPUs from Skylake (2015) on, so the model is likely less accurate for older machines. Only 34 machines have hardware from 2016 and 2017, and only 7 of the 530 machines use ARM CPUs.
- The main input variable for the model is CPU utilization. This metric is only reliable if the system frequencies do not change much. See our in depth article about [usefulness of CPU Utilization as a metric](https://www.green-coding.berlin/case-studies/cpu-utilization-usefulness/)
- SPECPower machines tend to be rather tuned and do not necessarily represent the reality of current datacenter configurations. So you are likely to get a too small value than a too high value. This was also detailed in the analysis earlier in the README, where we talk about the turned off features.
- If you are in a shared resource system like a Virtual Machine the model will assume a linear fraction of the load. This is debateable and might need improvement. See the discussion here: https://github.com/green-coding-solutions/spec-power-model/issues/4


## TODO

- vhost operating point
- ~~validation of EC2 machines and the data from Teads.~~
- ~~Performance optimizations for inline processing to get below 2% of utilization for 100ms intervals~~
- Re-evaluating more machines from the SPECPower database in our lab and better understand what the BIOS settings really impact in regards to the server energy
- Research what values in the cloud are typically set for the BIOS settings that SPECPower lists and if they can be configured in the cloud
- Introspecting our models to understand which parameter in which setting will give the most energy gain when set on the machine so that developers can optimize these parameters

## Credits

A similar model has been developed in academia from [Interact DC](https://interactdc.com/) and the 
paper can be downloaded on [their official resources site](https://interactdc.com/static/images/documents/Elsevier_Journal.pdf).

Our model was initially developed idependently but we have taken some inspiration 
from the paper to tune the model afterwards.

A big thank you to [Rich Kenny](https://twitter.com/bigkatrich) from Interact DC to providing some insights to
parameters and possible pitfalls during our model development.

## License

The model is MIT Licensed. See License file for details.
