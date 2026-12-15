# Builds the demo reporter for the OS you are on:
#   macOS: cpu-utilization-macos
# `make docker-linux` builds the static binaries for both Linux architectures (needs Docker with emulation)
UNAME_S := $(shell uname -s)
UNAME_M := $(shell uname -m)
ARCH := $(if $(filter x86_64 amd64,$(UNAME_M)),amd64,$(if $(filter aarch64 arm64,$(UNAME_M)),arm64,$(UNAME_M)))
CFLAGS ?= -O2 -Wall -Werror

ifeq ($(UNAME_S),Darwin)
TARGET := cpu-utilization-macos
SOURCE := cpu-utilization_mac.c
LDFLAGS :=
else
TARGET := cpu-utilization-linux-$(ARCH)
SOURCE := cpu-utilization.c
endif

.PHONY: all docker-linux clean

all: $(TARGET)

$(TARGET): $(SOURCE)
	$(CC) $(CFLAGS) $(LDFLAGS) -o $@ $<

docker-linux:
	for arch in amd64 arm64; do \
		docker run --rm --platform linux/$$arch -v $(CURDIR):/src -w /src gcc:latest \
			gcc $(CFLAGS) -o cpu-utilization-linux-$$arch cpu-utilization.c || exit 1; \
	done

clean:
	rm -f cpu-utilization-macos a.out cpu-utilization-linux-arm64 cpu-utilization-linux-amd64
