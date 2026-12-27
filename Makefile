PY ?= python
export PYTHONPATH := src

.PHONY: install demo run fresh app test clean

install:
	$(PY) -m pip install -r requirements.txt

# Three runs that tell a story: baseline -> first fixes -> more fixes
demo: clean
	$(PY) -m controlwatch.pipeline --fresh
	$(PY) -m controlwatch.pipeline --remediate C-01,C-02,C-07
	$(PY) -m controlwatch.pipeline --remediate C-05,C-10

run:
	$(PY) -m controlwatch.pipeline

fresh:
	$(PY) -m controlwatch.pipeline --fresh

app:
	streamlit run app/streamlit_app.py

test:
	$(PY) -m pytest -q

clean:
	rm -rf data evidence
