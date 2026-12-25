# Contributing to `xv6-edr-mlfq`

Thank you for your interest in contributing to **xv6-edr-mlfq**. Please follow the coding, formatting, and verification standards below before opening a pull request.

---

## Development Standards

### 1. Code Formatting

* Project-owned C and header files listed in `FMT_FILES` inside `Makefile` follow the repository `.clang-format` configuration (LLVM style, 2-space indentation, 100-column limit).
* Vendored MIT xv6 files retain their original K&R formatting style to preserve clean upstream diffs.
* Format and verify before committing:
  ```bash
  make fmt
  make fmt-check
  ```

### 2. Commit Message Conventions

Use clear, imperative commit subjects following conventional prefixes:

* `feat(edr): add lineage-based orphan containment`
* `fix(sched): account run_cycles across sched() yields`
* `test(security): verify /edr.log inode tamper resistance`
* `docs: update architecture lock hierarchy`

### 3. Required Verification Checks

Before submitting changes, confirm a clean build and zero failures across both host unit tests and QEMU regression suites:

```bash
make clean
python3 -m unittest discover -s tests -p 'test_*.py'
make test
make test-usertests
make fmt-check
make lint-c
```

---

## Pull Request Workflow

1. Fork the repository and create a topic branch from `main`.
2. Implement focused, well-tested changes with matching documentation updates if behavior or interfaces change.
3. Run `make fmt`, `make fmt-check`, `make lint-c`, `make test`, and `make test-usertests`.
4. Open a pull request against `main` summarizing the change and verification output.
5. *(Optional)* Add the `run-benchmark` label to the PR to trigger the 5-run MLFQ vs Round-Robin benchmark suite before merge (it runs automatically on pushes to `main` and manual dispatches).

For changes to packaging or delivery, follow the [release and rollback runbook](docs/RUNBOOK.md) and run the release workflow manually before tagging.
