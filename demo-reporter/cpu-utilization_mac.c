// Standalone demo reporter for macOS: prints the CPU utilization of the whole system in percent (0-100, two decimals)
// once per interval, so that its output can be piped directly into xgb.py.
// It follows the mach reporter of the Green Metrics Tool (metric_providers/cpu/utilization/mach/system).
#include <stdio.h>
#include <stdlib.h>
#include <ctype.h>
#include <errno.h>
#include <limits.h>
#include <sys/types.h>
#include <sys/sysctl.h>
#include <sys/time.h>
#include <mach/mach.h>
#include <mach/mach_host.h>
#include <unistd.h>
#include <stdbool.h>

static unsigned int parse_int(char *argument) {
    char *endptr;
    const char *first_char = argument;

    while (isspace((unsigned char)*first_char)) first_char++;
    if (*first_char == '-') { // strtoul silently wraps negative numbers around
        fprintf(stderr, "Error: Could not parse argument '%s' - Number must not be negative\n", argument);
        exit(1);
    }

    errno = 0;
    unsigned long number = strtoul(argument, &endptr, 10);
    if (endptr == argument || *endptr != '\0' || errno == ERANGE || number > UINT_MAX) {
        fprintf(stderr, "Error: Could not parse argument '%s' - Not a valid number\n", argument);
        exit(1);
    }
    return (unsigned int) number;
}

static void loop_utilization(unsigned int msleep_time, bool show_time) {
    processor_info_array_t cpuInfo = NULL, prevCpuInfo = NULL;
    mach_msg_type_number_t numCpuInfo, numPrevCpuInfo = 0;

    while (1) {
        natural_t numCPUsU = 0U;
        kern_return_t err = host_processor_info(mach_host_self(), PROCESSOR_CPU_LOAD_INFO, &numCPUsU, &cpuInfo, &numCpuInfo);

        if (err == KERN_SUCCESS) {
            // The first reading only serves as baseline. Its absolute ticks are the average since boot, not the interval
            if (prevCpuInfo) {
                float ut_total = 0.0f;
                unsigned int counted_cpus = 0;
                for (unsigned i = 0; i < numCPUsU; ++i) {
                    float inUse, total;
                    inUse = ((cpuInfo[(CPU_STATE_MAX * i) + CPU_STATE_USER] - prevCpuInfo[(CPU_STATE_MAX * i) + CPU_STATE_USER]) +
                            (cpuInfo[(CPU_STATE_MAX * i) + CPU_STATE_SYSTEM] - prevCpuInfo[(CPU_STATE_MAX * i) + CPU_STATE_SYSTEM]) +
                            (cpuInfo[(CPU_STATE_MAX * i) + CPU_STATE_NICE] - prevCpuInfo[(CPU_STATE_MAX * i) + CPU_STATE_NICE]));
                    total = inUse + (cpuInfo[(CPU_STATE_MAX * i) + CPU_STATE_IDLE] - prevCpuInfo[(CPU_STATE_MAX * i) + CPU_STATE_IDLE]);

                    // A core without any ticks in the interval (e.g. parked or interval shorter than a tick) would yield
                    // 0 / 0 = NaN and poison the whole sample. It is left out of the average instead
                    if (total > 0) {
                        ut_total = ut_total + (inUse / total);
                        counted_cpus++;
                    }
                }

                if (counted_cpus > 0) {
                    struct timeval now;
                    gettimeofday(&now, NULL);
                    double utilization = 100.0 * (double)(ut_total / (float)counted_cpus);
                    if (show_time) {
                        printf("%ld%06ld %.2f\n", (long)now.tv_sec, (long)now.tv_usec, utilization);
                    } else {
                        printf("%.2f\n", utilization);
                    }
                }
            }

            if (prevCpuInfo) {
                size_t prevCpuInfoSize = sizeof(integer_t) * numPrevCpuInfo;
                vm_deallocate(mach_task_self(), (vm_address_t)prevCpuInfo, prevCpuInfoSize);
            }

            prevCpuInfo = cpuInfo;
            numPrevCpuInfo = numCpuInfo;

            cpuInfo = NULL;
            numCpuInfo = 0U;
        } else {
            fprintf(stderr, "Error: %s\n", mach_error_string(err));
        }

        fflush(stdout); // write the complete sample in one write() call, as xgb.py reads line by line
        usleep(msleep_time * 1000);
    }
}


static int check_system(void) {
    processor_info_array_t cpuInfo = NULL;
    mach_msg_type_number_t numCpuInfo;
    natural_t numCPUsU = 0U;

    kern_return_t err = host_processor_info(mach_host_self(), PROCESSOR_CPU_LOAD_INFO, &numCPUsU, &cpuInfo, &numCpuInfo);

    if (err == KERN_SUCCESS) {
        if (numCPUsU > 0) {
            return 0;
        } else {
            fprintf(stderr, "The call was successful but the data is wrong.\n");
            return 1;
        }
    } else {
        fprintf(stderr, "There was an error getting CPU info: %s\n", mach_error_string(err));
        return err;
    }
}

int main(int argc, char **argv) {

    int c;
    unsigned int msleep_time = 1000;
    bool show_time = false;

    while ((c = getopt(argc, argv, "i:hxc")) != -1) {
        switch (c) {
        case 'h':
            printf("Usage: %s [-i msleep_time] [-x] [-c] [-h]\n\n", argv[0]);
            printf("\tPrints the CPU utilization of the system in percent (0-100) once per interval.\n");
            printf("\tThe output can be piped directly into xgb.py.\n\n");
            printf("\t-h      : displays this help\n");
            printf("\t-i      : specifies the milliseconds sleep time that will be slept between measurements\n");
            printf("\t-x      : prepend the timestamp in microseconds. NOT readable by xgb.py\n");
            printf("\t-c      : check system and exit\n");
            exit(0);
        case 'i':
            msleep_time = parse_int(optarg);
            if (msleep_time < 50) {
                fprintf(stderr, "A value of %i is to small. Results will include 0s as the kernel does not update as fast.\n", msleep_time);
            }
            break;
        case 'x':
            show_time = true;
            break;
        case 'c':
            exit(check_system());
        default:
            fprintf(stderr, "Unknown option %c\n", c);
            exit(-1);
        }
    }

    loop_utilization(msleep_time, show_time);

    return 0;
}
