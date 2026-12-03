# The attacks

30 attempts, in 11 groups, to get past the checks in GENESIS. They go through the app's public API, the way a real attacker would.

They run against a throwaway copy with made-up genomes, its own database (`genesis_test`) and its own keys. Your real data isn't touched.

Run them as tests. Every one has to be blocked:

```powershell
python -m pytest security_testing
```

Run them and write [the before-and-after report](reports/RESULTS.md):

```powershell
python -m security_testing.report
```

Compare your real vault with the original genome file:

```powershell
python -m security_testing.check_data
```

## How a result is decided

- Each attack first sends a normal request that has to work. If it doesn't, the run stops. A broken setup can't look like a good defence.
- **Blocked** means GENESIS said no on purpose. A crash counts as unclear, never as blocked.
- Where it matters, the attack also checks that nothing was counted, logged or shared by mistake.

## Files

| File | What it is |
|---|---|
| `attacks.py` | the attacks |
| `lab.py` | the throwaway copy, and a pretend browser that signs its requests |
| `test_attacks.py` | the attacks as tests |
| `report.py` | the before-and-after report |
| `check_data.py` | the check of the real data |
| `reports/before/` | the results for the first version. The code for those, with its live demo page, is on the `member4-security-testing` branch. |
