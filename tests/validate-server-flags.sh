#!/bin/bash

params="--cpu-chips=2 --split-chips --cpu-freq=2000 --cpu-threads=224 --cpu-cores=112 --release-year=2023 --tdp=350 --ram=256 --cpu-make=intel --silent --dump"
actual_file="tmp/actual_start.txt"
expected_file="tmp/expected_start.txt"

mkdir -p tmp

# The first 11 lines are the predictions of the model at 0, 10, 20 ... 100
{
    for flag in "--form-factor 2U" "--vendor hpe" "--power-profile power-saver"; do
        echo "$flag"
        python3 ../xgb.py $params $flag 2>/dev/null | head -n 11
    done
} > "$actual_file"

cat > "$expected_file" << 'EOF'
--form-factor 2U
0.0 : 186.7573699951172
10.0 : 287.53417587280273
20.0 : 324.6867980957031
30.0 : 359.179443359375
40.0 : 399.1791076660156
50.0 : 436.55242919921875
60.0 : 478.697265625
70.0 : 536.6951293945312
80.0 : 610.0778198242188
90.0 : 690.9183349609375
100.0 : 758.9636840820312
--vendor hpe
0.0 : 192.68666076660156
10.0 : 284.8660545349121
20.0 : 323.6619567871094
30.0 : 357.5302429199219
40.0 : 391.52069091796875
50.0 : 425.044189453125
60.0 : 462.99237060546875
70.0 : 513.9088745117188
80.0 : 576.0797729492188
90.0 : 649.8096923828125
100.0 : 699.979736328125
--power-profile power-saver
0.0 : 185.48641967773438
10.0 : 283.1267719268799
20.0 : 321.8820495605469
30.0 : 353.3869934082031
40.0 : 389.87847900390625
50.0 : 420.3976135253906
60.0 : 458.2433776855469
70.0 : 502.1999816894531
80.0 : 551.8853759765625
90.0 : 625.8380737304688
100.0 : 682.350830078125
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
