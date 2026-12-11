.PHONY: install simulate seed dbt pipeline lint test

DBT = dbt --no-use-colors
DBT_ARGS = --project-dir dbt --profiles-dir dbt

install:      ## Install dependencies
	pip install -r requirements.txt

simulate:     ## Generate the synthetic customer-app data and the hidden ground truth (~15s)
	python simulator/simulate.py

seed:         ## Copy experiment dates from config/experiments.yml into the dbt seed
	python config/export_seed.py

dbt: seed     ## Build and test all dbt models (staging -> intermediate -> product + experiment marts)
	$(DBT) build $(DBT_ARGS)

pipeline: simulate dbt   ## Everything, from raw data to marts

lint:         ## Static checks
	ruff check .

test:         ## Run tests (run `make pipeline` first)
	pytest
