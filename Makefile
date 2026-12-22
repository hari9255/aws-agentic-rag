.PHONY: install test lint synth deploy destroy
install:
	pip install -r requirements-dev.txt
test:
	pytest -q
lint:
	ruff check .
synth:
	cd infra && cdk synth
deploy:
	cd infra && cdk deploy --require-approval never
destroy:
	cd infra && cdk destroy
