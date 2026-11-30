# data/

| File | What it is |
|---|---|
| `events.csv.gz` | The full synthetic event stream, 168,347 events. Gunzip before running the analysis. |
| `events.sample.csv` | First 500 events, uncompressed, for eyeballing the shape without decompressing 26 MB. |

Both are **generated and committed**, so the repository is self-contained and
the numbers in `results/` can be checked without running anything. They
regenerate exactly from a fixed seed:

```bash
python python/generate_events.py --out data/events.csv --seed 20261130
```

The data is synthetic. See
[`../python/generate_events.py`](../python/generate_events.py) for what that
does and does not establish.
