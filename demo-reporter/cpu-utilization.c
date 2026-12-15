// Standalone demo reporter: prints the CPU utilization of the whole system in percent (0-100, two decimals)
// once per interval, so that its output can be piped directly into xgb.py.
// It follows the procfs reporter of the Green Metrics Tool (metric_providers/cpu/utilization/procfs/system),
// but calculates the utilization itself instead of printing the raw /proc/stat fields.
#include <stdio.h>
#include <stdlib.h>
#include <errno.h>
#include <ctype.h>
#include <limits.h>
#include <unistd.h>
#include <sys/time.h>
#include <time.h>
#include <stdbool.h>

typedef struct procfs_time_t {
    unsigned long user_time;
    unsigned long nice_time;
    unsigned long system_time;
    unsigned long idle_time;
    unsigned long iowait_time;
    unsigned long irq_time;
    unsigned long softirq_time;
    // steal_time, guest_time and guest_nice are deliberately not captured. They are not compatible with old kernels
    // and are time that was spent outside of the system we look at (same decision as in GMT)
} procfs_time_t;

static unsigned int msleep_time = 1000;
static unsigned int min_msleep_time_ms = 0;

// Delta of a single /proc/stat field. Counters can decrease (e.g. iowait, see the kernel proc docs).
// Negative deltas are set to 0 like top does, so that the utilization always stays in 0-100%.
static unsigned long clamped_delta(unsigned long after, unsigned long before) {
    return after > before ? after - before : 0;
}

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

// /proc/stat is only updated once per kernel tick (USER_HZ, typically 10 ms). Sampling faster than that
// can produce a zero total delta, so the interval is limited to the tick period (rounded up)
static unsigned int get_min_sleep_time_ms(void) {
    long ticks_per_sec = sysconf(_SC_CLK_TCK);
    if (ticks_per_sec <= 0) {
        fprintf(stderr, "Error - could not determine kernel clock tick rate via sysconf(_SC_CLK_TCK)\n");
        exit(1);
    }
    return (unsigned int)((1000 + ticks_per_sec - 1) / ticks_per_sec);
}

// CLOCK_REALTIME is used as the Green Metrics Tool does
static void get_time(struct timeval *now) {
    struct timespec ts;
    if (clock_gettime(CLOCK_REALTIME, &ts) != 0) {
        perror("clock_gettime CLOCK_REALTIME");
        exit(EXIT_FAILURE);
    }
    now->tv_sec = ts.tv_sec;
    now->tv_usec = ts.tv_nsec / 1000;
}

static void read_cpu_proc(procfs_time_t* procfs_time_struct) {

    FILE* fd = fopen("/proc/stat", "r");
    if (fd == NULL) {
        fprintf(stderr, "Error - file %s failed to open: errno: %d\n", "/proc/stat", errno);
        exit(1);
    }

    int match_result = fscanf(fd, "cpu %lu %lu %lu %lu %lu %lu %lu", &procfs_time_struct->user_time, &procfs_time_struct->nice_time, &procfs_time_struct->system_time, &procfs_time_struct->idle_time, &procfs_time_struct->iowait_time, &procfs_time_struct->irq_time, &procfs_time_struct->softirq_time);
    fclose(fd);

    if (match_result != 7) {
        fprintf(stderr, "Could not match cpu usage pattern\n");
        exit(1);
    }
}

// before is the after reading of the previous interval, so no ticks are lost between intervals
static void output_stats(procfs_time_t *before_ptr, bool show_time) {

    procfs_time_t before = *before_ptr;
    procfs_time_t after;
    struct timeval now;

    usleep(msleep_time * 1000);

    read_cpu_proc(&after);
    get_time(&now); // marks the end of the interval

    // in /proc/stat nice time is NOT included in the user time!
    // user, nice, system, irq and softirq are compute time (same as psutil, htop and top).
    // idle and iowait are not: during iowait the CPU does nothing but wait
    unsigned long compute = clamped_delta(after.user_time, before.user_time)
        + clamped_delta(after.nice_time, before.nice_time)
        + clamped_delta(after.system_time, before.system_time)
        + clamped_delta(after.irq_time, before.irq_time)
        + clamped_delta(after.softirq_time, before.softirq_time);
    unsigned long total = compute
        + clamped_delta(after.idle_time, before.idle_time)
        + clamped_delta(after.iowait_time, before.iowait_time);

    double utilization = total > 0 ? 100.0 * (double)compute / (double)total : 0.0;

    if (show_time) {
        printf("%ld%06ld %.2f\n", (long)now.tv_sec, (long)now.tv_usec, utilization);
    } else {
        printf("%.2f\n", utilization);
    }
    fflush(stdout); // write the complete sample in one write() call, as xgb.py reads line by line

    *before_ptr = after;
}

int main(int argc, char **argv) {

    int c;
    bool show_time = false;
    bool check_system_flag = false;

    min_msleep_time_ms = get_min_sleep_time_ms(); // must run before we validate -i

    while ((c = getopt(argc, argv, "i:hxc")) != -1) {
        switch (c) {
        case 'h':
            printf("Usage: %s [-i msleep_time] [-x] [-c] [-h]\n\n", argv[0]);
            printf("\tPrints the CPU utilization of the system in percent (0-100) once per interval.\n");
            printf("\tThe output can be piped directly into xgb.py.\n\n");
            printf("\t-h      : displays this help\n");
            printf("\t-i      : specifies the milliseconds sleep time that will be slept between measurements\n");
            printf("\t          (must be >= kernel tick period, currently %u ms)\n", min_msleep_time_ms);
            printf("\t-x      : prepend the timestamp in microseconds. NOT readable by xgb.py\n");
            printf("\t-c      : check system and exit\n");
            exit(0);
        case 'i':
            msleep_time = parse_int(optarg);
            break;
        case 'x':
            show_time = true;
            break;
        case 'c':
            check_system_flag = true;
            break;
        default:
            fprintf(stderr, "Unknown option %c\n", c);
            exit(-1);
        }
    }

    if (check_system_flag) {
        FILE* fd = fopen("/proc/stat", "r");
        if (fd == NULL) {
            fprintf(stderr, "Couldn't open /proc/stat\n");
            exit(1);
        }
        fclose(fd);
        exit(0);
    }

    if (msleep_time < min_msleep_time_ms) {
        fprintf(stderr, "Error - requested sampling interval (%u ms) is below the kernel's clock tick period (%u ms). Use -i %u or higher.\n", msleep_time, min_msleep_time_ms, min_msleep_time_ms);
        exit(1);
    }

    procfs_time_t previous;
    read_cpu_proc(&previous);
    while (1) {
        output_stats(&previous, show_time);
    }

    return 0;
}
