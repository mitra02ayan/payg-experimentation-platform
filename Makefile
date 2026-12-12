.PHONY: install simulate seed dbt analyze grade trust readout pipeline dashboard lint test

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

analyze:      ## Estimate every experiment's effects (SRM, delta method, CUPED, Holm)
	python experiments/analyze.py

grade:        ## Compare the estimates with the simulator's true effects
	python experiments/grade.py

trust:        ## A/A tests, peeking, sequential testing, power (writes reports/trust/)
	python experiments/trust.py

readout:      ## Decision-ready readout per experiment (writes reports/readouts/)
	python experiments/readout.py

pipeline: simulate dbt analyze grade trust readout   ## Everything, from raw data to ship/no-ship decisions

dashboard:    ## Interactive dashboard at http://localhost:8501 (run `make pipeline` first)
	streamlit run app/streamlit_app.py

lint:         ## Static checks
	ruff check .

test:         ## Run tests (run `make pipeline` first)
	pytest
