## Summary

- What changed and why?
- Related issue / design section (if applicable):

## Verification

- [ ] `make fmt-check`
- [ ] `make lint-c`
- [ ] `make test-unit`
- [ ] `make test` (or targeted QEMU suites covering the change)
- [ ] `make test-usertests`

## Notes

- The 5-run MLFQ vs Round-Robin benchmark runs automatically on pushes to `main` and manual dispatches. Add the **`run-benchmark`** label to this PR to run it before merge.
