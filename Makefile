.PHONY: install simulate lint test

install:      ## Install dependencies
	pip install -r requirements.txt

simulate:     ## Generate the synthetic customer-app data and the hidden ground truth (~15s)
	python simulator/simulate.py

lint:         ## Static checks
	ruff check .

test:         ## Run tests (run `make simulate` first)
	pytest
