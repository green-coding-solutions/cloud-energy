#!/bin/bash

params="--cpu-chips=2 --split-chips --cpu-freq=2000 --cpu-threads=224 --cpu-cores=112 --release-year=2023 --tdp=350 --ram=256 --cpu-make=intel --silent --dump"
actual_file="tmp/actual_start.txt"
expected_file="tmp/expected_start.txt"

mkdir -p tmp

# The first 11 lines are the predictions of the model at 0, 10, 20 ... 100
{
    echo "turbo yes"
    python3 ../xgb.py $params --turbo yes | head -n 11
    echo "turbo no"
    python3 ../xgb.py $params --turbo no | head -n 11
} > "$actual_file"

cat > "$expected_file" << 'EOF'
turbo yes
0.0 : 187.10316467285156
10.0 : 286.348970413208
20.0 : 323.1773681640625
30.0 : 357.9122009277344
40.0 : 393.48199462890625
50.0 : 429.9749450683594
60.0 : 464.3262634277344
70.0 : 520.0044555664062
80.0 : 581.7196655273438
90.0 : 660.9963989257812
100.0 : 713.126953125
turbo no
0.0 : 184.45298767089844
10.0 : 280.01086807250977
20.0 : 315.9581298828125
30.0 : 353.2087707519531
40.0 : 390.8672180175781
50.0 : 427.14788818359375
60.0 : 469.969970703125
70.0 : 516.7454223632812
80.0 : 559.6200561523438
90.0 : 602.15185546875
100.0 : 658.9216918945312
EOF

if git --no-pager diff --no-index --word-diff "$actual_file" "$expected_file"; then
    echo "Validation passed: Output matches expected start."
    exit 0
else
    echo "Validation failed: Output does not match expected start."
    echo "Diff:"
    git --no-pager diff --no-index --word-diff "$actual_file" "$expected_file"
    exit 1
fi
