.PHONY: all data analysis dashboard check clean

all: data analysis dashboard

## Regenerate the synthetic event stream from the fixed seed.
data:
	python3 python/generate_events.py --out data/events.csv --seed 20261130
	gzip -9 -k -f data/events.csv
	head -501 data/events.csv > data/events.sample.csv

## Run every query and write results/.
analysis:
	python3 python/run_analysis.py

## Rebuild the static dashboard from the same queries.
dashboard:
	python3 python/build_dashboard.py

## What CI runs: assert the committed results still reproduce.
check:
	python3 python/run_analysis.py --check

clean:
	rm -f data/events.csv
