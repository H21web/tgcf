# lists all available targets
list:
	@sh -c "$(MAKE) -p no_targets__ | \
		awk -F':' '/^[a-zA-Z0-9][^\$$#\/\\t=]*:([^=]|$$)/ {\
			split(\$$1,A,/ /);for(i in A)print A[i]\
		}' | grep -v '__\$$' | grep -v 'make\[1\]' | grep -v 'Makefile' | sort"

# required for list
no_targets__:

VERSION=$$(python3 -c "import tomllib;print(tomllib.load(open('pyproject.toml','rb'))['project']['version'])")

clean:
	@rm -rf build dist .eggs *.egg-info
	@rm -rf .benchmarks .coverage coverage.xml htmlcov report.xml .tox
	@find . -type d -name '.mypy_cache' -exec rm -rf {} +
	@find . -type d -name '__pycache__' -exec rm -rf {} +
	@find . -type d -name '*pytest_cache*' -exec rm -rf {} +
	@find . -type f -name "*.py[co]" -exec rm -rf {} +

fmt: clean
	@python3 -m isort . || true
	@python3 -m black . || true

hard-clean: clean
	@rm -rf .venv

ver:
	@echo tgcf $(VERSION)

pypi:
	@python3 -m build && python3 -m twine upload dist/*

docker:
	@docker build -t tgcf .
	@docker tag tgcf aahnik/tgcf:latest
	@docker tag tgcf aahnik/tgcf:$(VERSION)

docker-release: docker
	@docker push -a aahnik/tgcf

docker-run:
	@docker run -d -p 8501:8501 --env-file .env aahnik/tgcf

release: pypi docker-release
