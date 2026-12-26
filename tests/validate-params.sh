#!/bin/bash

# Run xgb.py with --dump and capture output
output=$(python3 ../xgb.py --cpu-chips=2 --split-chips --cpu-freq=3300 --cpu-threads=48 --cpu-cores=24 --release-year=2019 --tdp=165 --ram=384 --cpu-make="intel" --vhost-ratio=0.04167 --dump-hashmap)
exit_code=$?
output_file="tmp/output.txt"
expected_file="tmp/expected_start.txt"

mkdir -p tmp

# Save output to a file
echo "$output" > "$output_file"
echo "Output saved to $output_file"

# Exit if xgb.py failed
if [ $exit_code -ne 0 ]; then
    echo "Error: xgb.py failed with exit code $exit_code"
    exit $exit_code
fi

# Expected start of the output (save to a file for diff)
cat > "$expected_file" << 'EOF'
#!/usr/bin/env bash
set -eu
declare -A cloud_energy_hashmap
cloud_energy_hashmap[0.00]=3.6098608584594727
cloud_energy_hashmap[10.00]=5.8517935384941095
cloud_energy_hashmap[20.00]=5.837953901824951
cloud_energy_hashmap[30.00]=7.012561361846924
cloud_energy_hashmap[40.00]=9.18427757080078
cloud_energy_hashmap[50.00]=10.846421996154785
cloud_energy_hashmap[60.00]=11.64907434814453
cloud_energy_hashmap[70.00]=14.21359528930664
cloud_energy_hashmap[80.00]=15.720645877075194
cloud_energy_hashmap[90.00]=16.165587068481443
cloud_energy_hashmap[100.00]=17.751596761779783
cloud_energy_hashmap[0.01]=3.612102791139507
cloud_energy_hashmap[0.02]=3.6143447238195416
cloud_energy_hashmap[0.03]=3.6165866564995763
cloud_energy_hashmap[0.04]=3.618828589179611
cloud_energy_hashmap[0.05]=3.6210705218596453
cloud_energy_hashmap[0.06]=3.6233124545396804
cloud_energy_hashmap[0.07]=3.6255543872197147
cloud_energy_hashmap[0.08]=3.62779631989975
cloud_energy_hashmap[0.09]=3.630038252579784
cloud_energy_hashmap[0.10]=3.632280185259819
cloud_energy_hashmap[0.11]=3.6345221179398535
EOF

# Extract the first 30 lines of the actual output for comparison
head -n 25 "$output_file" > tmp/actual_start.txt

# Use diff to compare
if git --no-pager diff --no-index --word-diff tmp/actual_start.txt "$expected_file"; then
    echo "Validation passed: Output matches expected start."
    exit 0
else
    echo "Validation failed: Output does not match expected start."
    echo "Diff:"
    git --no-pager diff --no-index --word-diff tmp/actual_start.txt "$expected_file"
    exit 1
fi
