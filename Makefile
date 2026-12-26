K=kernel
U=user

OBJS = \
  $K/entry.o \
  $K/start.o \
  $K/console.o \
  $K/printf.o \
  $K/uart.o \
  $K/kalloc.o \
  $K/spinlock.o \
  $K/string.o \
  $K/main.o \
  $K/vm.o \
  $K/proc.o \
  $K/edr.o \
  $K/sha256.o \
  $K/swtch.o \
  $K/trampoline.o \
  $K/trap.o \
  $K/syscall.o \
  $K/sysproc.o \
  $K/bio.o \
  $K/fs.o \
  $K/log.o \
  $K/sleeplock.o \
  $K/file.o \
  $K/pipe.o \
  $K/exec.o \
  $K/sysfile.o \
  $K/kernelvec.o \
  $K/plic.o \
  $K/virtio_disk.o

# Try to infer the correct TOOLPREFIX if not set
ifndef TOOLPREFIX
TOOLPREFIX := $(shell if riscv64-unknown-elf-objdump -i 2>&1 | grep -E 'elf64-(big|littleriscv)' >/dev/null 2>&1; \
	then echo 'riscv64-unknown-elf-'; \
	elif riscv64-elf-objdump -i 2>&1 | grep -E 'elf64-(big|littleriscv)' >/dev/null 2>&1; \
	then echo 'riscv64-elf-'; \
	elif riscv64-none-elf-objdump -i 2>&1 | grep -E 'elf64-(big|littleriscv)' >/dev/null 2>&1; \
	then echo 'riscv64-none-elf-'; \
	elif riscv-none-elf-objdump -i 2>&1 | grep -E 'elf64-(big|littleriscv)' >/dev/null 2>&1; \
	then echo 'riscv-none-elf-'; \
	elif riscv64-linux-gnu-objdump -i 2>&1 | grep -E 'elf64-(big|littleriscv)' >/dev/null 2>&1; \
	then echo 'riscv64-linux-gnu-'; \
	elif riscv64-unknown-linux-gnu-objdump -i 2>&1 | grep -E 'elf64-(big|littleriscv)' >/dev/null 2>&1; \
	then echo 'riscv64-unknown-linux-gnu-'; \
	else echo "***" 1>&2; \
	echo "*** Error: Couldn't find a riscv64 version of GCC/binutils." 1>&2; \
	echo "*** To turn off this error, run 'make TOOLPREFIX= ...'." 1>&2; \
	echo "***" 1>&2; exit 1; fi)
endif

QEMU = qemu-system-riscv64
MIN_QEMU_MAJOR = 7
MIN_QEMU_MINOR = 2

CC = $(TOOLPREFIX)gcc
AS = $(TOOLPREFIX)gas
LD = $(TOOLPREFIX)ld
OBJCOPY = $(TOOLPREFIX)objcopy
OBJDUMP = $(TOOLPREFIX)objdump
HOST_CC = gcc
HOST_MACHINE := $(shell $(HOST_CC) -dumpmachine 2>/dev/null)
ifneq (,$(findstring mingw,$(HOST_MACHINE)))
MKFS = mkfs/mkfs.exe
else ifneq (,$(findstring msys,$(HOST_MACHINE)))
MKFS = mkfs/mkfs.exe
else
MKFS = mkfs/mkfs
endif

# Auto-detect zicsr/zifencei ISA extension requirement (GCC 12+ vs older toolchains)
MARCH := $(shell if $(CC) -march=rv64gc_zicsr_zifencei -mabi=lp64d -E -x c /dev/null >/dev/null 2>&1; \
	then echo 'rv64gc_zicsr_zifencei'; \
	else echo 'rv64gc'; fi)

CFLAGS := -Wall -Werror -Wno-unknown-attributes -O -fno-omit-frame-pointer -ggdb -gdwarf-2
CFLAGS += -march=$(MARCH) -mabi=lp64d
CFLAGS += -MD
CFLAGS += -mcmodel=medany
CFLAGS += -ffreestanding
CFLAGS += -fno-common -nostdlib
CFLAGS += -fno-builtin-strncpy -fno-builtin-strncmp -fno-builtin-strlen -fno-builtin-memset
CFLAGS += -fno-builtin-memmove -fno-builtin-memcmp -fno-builtin-log -fno-builtin-bzero
CFLAGS += -fno-builtin-strchr -fno-builtin-exit -fno-builtin-malloc -fno-builtin-putc
CFLAGS += -fno-builtin-free
CFLAGS += -fno-builtin-memcpy -Wno-main
CFLAGS += -fno-builtin-printf -fno-builtin-fprintf -fno-builtin-vprintf
CFLAGS += -I.
CFLAGS += $(shell $(CC) -fno-stack-protector -E -x c /dev/null >/dev/null 2>&1 && echo -fno-stack-protector)

# Disable PIE when possible
ifneq ($(shell $(CC) -dumpspecs 2>/dev/null | grep -e '[^f]no-pie'),)
CFLAGS += -fno-pie -no-pie
endif
ifneq ($(shell $(CC) -dumpspecs 2>/dev/null | grep -e '[^f]nopie'),)
CFLAGS += -fno-pie -nopie
endif

LDFLAGS = -m elf64lriscv -z max-page-size=4096

$K/kernel: $(OBJS) $K/kernel.ld
	$(LD) $(LDFLAGS) -T $K/kernel.ld -o $K/kernel $(OBJS)
	$(OBJDUMP) -S $K/kernel > $K/kernel.asm
	$(OBJDUMP) -t $K/kernel | sed '1,/SYMBOL TABLE/d; s/ .* / /; /^$$/d' > $K/kernel.sym

$K/%.o: $K/%.S
	$(CC) -march=$(MARCH) -mabi=lp64d -g -c -o $@ $<

tags: $(OBJS)
	etags kernel/*.S kernel/*.c

ULIB = $U/ulib.o $U/usys.o $U/printf.o $U/umalloc.o

_%: %.o $(ULIB) $U/user.ld
	$(LD) $(LDFLAGS) -T $U/user.ld -o $@ $< $(ULIB)
	$(OBJDUMP) -S $@ > $*.asm
	$(OBJDUMP) -t $@ | sed '1,/SYMBOL TABLE/d; s/ .* / /; /^$$/d' > $*.sym

$U/usys.S : $U/usys.pl
	perl $U/usys.pl > $U/usys.S

$U/usys.o : $U/usys.S
	$(CC) $(CFLAGS) -c -o $U/usys.o $U/usys.S

$U/_forktest: $U/forktest.o $(ULIB)
	# forktest has less library code linked in - needs to be small
	# in order to be able to max out the proc table.
	$(LD) $(LDFLAGS) -N -e main -Ttext 0 -o $U/_forktest $U/forktest.o $U/ulib.o $U/usys.o
	$(OBJDUMP) -S $U/_forktest > $U/forktest.asm

$(MKFS): mkfs/mkfs.c $K/fs.h $K/param.h
	$(HOST_CC) -Wall -Werror -Wno-unknown-attributes -I. -o $(MKFS) mkfs/mkfs.c

# --- EDR hash-based whitelist (see scripts/gen-whitelist.sh) ---------------
# kernel/whitelist.h is generated from the actual built binaries and signed with
# RFC 2104 HMAC-SHA256 so the kernel verifies binary identity at exec-time.
WL_PROGS = $U/_init $U/_sh $U/_usertests $U/_forktest $U/_edr_daemon

$K/whitelist.h: $(WL_PROGS) scripts/gen-whitelist.sh
	bash scripts/gen-whitelist.sh $(WL_PROGS) > $@

$K/exec.o: $K/whitelist.h
# ---------------------------------------------------------------------------

.PRECIOUS: %.o

UPROGS=\
	$U/_cat\
	$U/_echo\
	$U/_forktest\
	$U/_grep\
	$U/_init\
	$U/_kill\
	$U/_ln\
	$U/_ls\
	$U/_mkdir\
	$U/_rm\
	$U/_sh\
	$U/_stressfs\
	$U/_usertests\
	$U/_grind\
	$U/_wc\
	$U/_zombie\
	$U/_logstress\
	$U/_forphan\
	$U/_dorphan\
	$U/_ps_monitor\
	$U/_cpuload\
	$U/_multitest\
	$U/_edr_daemon\
	$U/_unquarantine\
	$U/_bomb\
	$U/_bomb_tree\
	$U/_bomb_orphan\
	$U/_edr_log\
	$U/_pressure\
	$U/_mlfq_gamer\
	$U/_mlfq_aging\
	$U/_spoof_test\
	$U/_legit_load\
	$U/_bench_rr\
	$U/_bench_int\

README: README.md
	cp README.md README

fs.img: $(MKFS) README $(UPROGS)
	$(MKFS) fs.img README $(UPROGS)

-include kernel/*.d user/*.d

clean:
	rm -f *.tex *.dvi *.idx *.aux *.log *.ind *.ilg \
	*/*.o */*.d */*.asm */*.sym \
	$K/kernel fs.img README \
	$K/whitelist.h .sched-mode .gdbinit \
	$U/usys.S mkfs/mkfs mkfs/mkfs.exe \
	tests/test_crypto tests/test_crypto.exe tests/test_sched tests/test_sched.exe \
	test-xv6.out \
	$(UPROGS)
	rm -rf scripts/__pycache__ tests/__pycache__

# try to generate a unique GDB port
GDBPORT = $(shell expr `id -u` % 5000 + 25000)
# QEMU's gdb stub command line changed in 0.11
QEMUGDB = $(shell if $(QEMU) -help | grep -q '^-gdb'; \
	then echo "-gdb tcp::$(GDBPORT)"; \
	else echo "-s -p $(GDBPORT)"; fi)
ifndef CPUS
CPUS := 3
endif

QEMU_KERNEL ?= $K/kernel
QEMU_DISK ?= fs.img
QEMUOPTS = -machine virt -bios none -kernel "$(QEMU_KERNEL)" -m 128M -smp $(CPUS) -nographic
QEMUOPTS += -global virtio-mmio.force-legacy=false
QEMUOPTS += -drive file="$(QEMU_DISK)",if=none,format=raw,id=x0
QEMUOPTS += -device virtio-blk-device,drive=x0,bus=virtio-mmio-bus.0

# Scheduler mode: 0 = MLFQ (default), 1 = Round-Robin baseline.
SCHED_MODE ?= 0
# Only these translation units consume the scheduler flags. Keep userland
# and the rest of the kernel identical across MLFQ, RR and RR1 builds.
SCHED_OBJS := $K/main.o $K/proc.o $K/trap.o
SCHED_KEY := $(SCHED_MODE)
ifeq ($(SCHED_MODE),1)
$(SCHED_OBJS): private CFLAGS += -DSCHED_MODE=1
ifeq ($(BENCH_RR_ONE),1)
$(SCHED_OBJS): private CFLAGS += -DBENCH_RR_ONE
SCHED_KEY := rr-one
endif
endif

.PHONY: sched-force
.sched-mode: sched-force
	@if [ "$$(cat .sched-mode 2>/dev/null)" != "$(SCHED_KEY)" ]; then \
		echo "== Scheduler mode -> $(SCHED_KEY): rebuilding scheduler objects =="; \
		printf "%s" "$(SCHED_KEY)" > .sched-mode; \
	fi

$(SCHED_OBJS): .sched-mode

qemu: check-qemu-version $K/kernel fs.img
	$(QEMU) $(QEMUOPTS)

# No build prerequisites here. Tests boot the unpacked release, never a local rebuild.
.PHONY: qemu-prebuilt
qemu-prebuilt: check-qemu-version
	@test -f "$(QEMU_KERNEL)" && test -f "$(QEMU_DISK)"
	$(QEMU) $(QEMUOPTS)

qemu-rr:
	$(MAKE) qemu SCHED_MODE=1

.gdbinit: .gdbinit.tmpl-riscv
	sed "s/:1234/:$(GDBPORT)/" < $^ > $@

qemu-gdb: $K/kernel .gdbinit fs.img
	@echo "*** Now run 'gdb' in another window." 1>&2
	$(QEMU) $(QEMUOPTS) -S $(QEMUGDB)

print-gdbport:
	@echo $(GDBPORT)

check-qemu-version:
	@if ! $(QEMU) --version | awk 'BEGIN { min_maj = $(MIN_QEMU_MAJOR) + 0; min_min = $(MIN_QEMU_MINOR) + 0; ok = 0 } \
		match($$0, /version [0-9]+\.[0-9]+/) { \
			s = substr($$0, RSTART + 8, RLENGTH - 8); \
			split(s, parts, "."); \
			maj = parts[1] + 0; min = parts[2] + 0; \
			if (maj > min_maj || (maj == min_maj && min >= min_min)) { ok = 1 } \
			else { printf "ERROR: Need qemu version >= %d.%d (found: %s)\n", min_maj, min_min, s; exit 1 } \
		} \
		END { if (!ok) { print "ERROR: Unable to parse qemu version"; exit 1 } }'; then \
		exit 1; \
	fi

# ==============================================================================
# Helper & DevX Targets
# ==============================================================================

.PHONY: help test test-unit test-usertests test-edr test-evasion test-security \
        test-mlfq test-benchmark benchmark-profile ci-compare test-false-positive test-unquarantine \
        test-global-pressure test-persistent-log fmt fmt-check lint-c docker-build docker-test

help:
	@echo "xv6-edr-mlfq Build & Verification Targets"
	@echo "Usage:"
	@echo "  make qemu                 Build and boot xv6 with MLFQ Scheduler (-smp $(CPUS))"
	@echo "  make qemu-rr              Build and boot xv6 with Round-Robin Baseline"
	@echo "  make test                 Run host unit tests + full QEMU suite"
	@echo "  make test-unit            Run scheduler and crypto unit tests"
	@echo "  make test-usertests       Run quick core xv6 usertests"
	@echo "  make test-edr             Run EDR fork-bomb detection & quarantine test"
	@echo "  make test-evasion         Run binary-tree & orphan fork-bomb evasion tests"
	@echo "  make test-security        Run privilege, daemon, log-tamper & spoof tests"
	@echo "  make test-mlfq            Run MLFQ demotion, anti-gaming, and aging tests"
	@echo "  make test-false-positive  Run legitimate workload false-positive tests"
	@echo "  make test-unquarantine    Run hold-mode + admin release flow tests"
	@echo "  make test-global-pressure Run global PID-pressure limiter tests"
	@echo "  make test-persistent-log  Run persistent /edr.log + reboot survival tests"
	@echo "  make test-benchmark       Run MLFQ vs Round-Robin benchmark (5 runs/cell)"
	@echo "  make benchmark-profile    Extended MLFQ/RR/RR1 profile, set CPUS and RUNS"
	@echo "  make ci-compare           Compare serial and parallel tests on PREBUILT"
	@echo "  make fmt                  Format project-owned C/H sources"
	@echo "  make fmt-check            Verify formatting of project-owned sources"
	@echo "  make lint-c               Run cppcheck static analysis on project-owned C/H sources"
	@echo "  make docker-build         Build Docker environment locally"
	@echo "  make docker-test          Run unit + QEMU test suite inside Docker"
	@echo "  make clean                Remove build artifacts"

test-unit:
	$(HOST_CC) -Wall -Werror -O2 -I. -o tests/test_crypto tests/test_crypto.c kernel/sha256.c
	./tests/test_crypto
	$(HOST_CC) -Wall -Werror -O2 -I. -o tests/test_sched tests/test_sched.c
	./tests/test_sched
	$(HOST_CC) -Wall -Werror -O2 -I. -DSCHED_MODE=1 -o tests/test_sched tests/test_sched.c
	./tests/test_sched

test: test-unit
	python3 scripts/test-xv6.py all

test-usertests:
	python3 scripts/test-xv6.py -q usertests

test-edr:
	python3 scripts/test-xv6.py edr

test-evasion:
	python3 scripts/test-xv6.py edr_evasion

test-security:
	python3 scripts/test-xv6.py security

test-mlfq:
	python3 scripts/test-xv6.py mlfq

test-benchmark:
	python3 scripts/test-xv6.py benchmark

RUNS ?= 20
PREBUILT ?= prebuilt
benchmark-profile:
	bash scripts/profile.sh $(CPUS) $(RUNS)

ci-compare:
	python3 scripts/compare_ci.py --prebuilt "$(PREBUILT)"

test-false-positive:
	python3 scripts/test-xv6.py false_positive

test-unquarantine:
	python3 scripts/test-xv6.py unquarantine

test-global-pressure:
	python3 scripts/test-xv6.py global_pressure

test-persistent-log:
	python3 scripts/test-xv6.py persistent_log

# All project-owned C/H files (vendored xv6 files retain original K&R style).
FMT_FILES = \
	kernel/edr.c \
	kernel/sha256.c \
	kernel/sha256.h \
	kernel/pstat.h \
	user/edr_daemon.c \
	user/ps_monitor.c \
	user/unquarantine.c \
	user/edr_log.c \
	user/bomb.c \
	user/bomb_tree.c \
	user/bomb_orphan.c \
	user/mlfq_gamer.c \
	user/mlfq_aging.c \
	user/spoof_test.c \
	user/legit_load.c \
	user/pressure.c \
	user/cpuload.c \
	user/multitest.c \
	user/bench_rr.c \
	user/bench_int.c \
	tests/test_crypto.c \
	kernel/sched.h \
	tests/test_sched.c

fmt:
	clang-format -i $(FMT_FILES)

fmt-check:
	clang-format --dry-run --Werror $(FMT_FILES)

lint-c:
	cppcheck --platform=unix64 -U_WIN32 --enable=warning,performance,portability \
		--error-exitcode=1 --inline-suppr --suppress=missingIncludeSystem -I. $(FMT_FILES)

docker-build:
	docker compose -f docker/docker-compose.yml build

docker-test:
	docker compose -f docker/docker-compose.yml run --rm xv6-test
