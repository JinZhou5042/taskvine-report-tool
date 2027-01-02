# How to test, build and publish

## Work on the code

```bash
git clone https://github.com/cooperative-computing-lab/taskvine-report-tool.git
cd taskvine-report-tool
pip install -e ".[test]"                    # builds the C scanner in place
python -m pytest -q                         # about 10 minutes, or name one file of tests/
npm ci && npx playwright install chromium   # once, for the browser tests
npm run test:web
```

The code is laid out by ruff, which CI runs with the version that stands in `.github/workflows/ci.yml`. It is a tool for those who change the code, and the program never needs it.

```bash
pip install ruff==0.17.8
ruff format . && ruff check .
```

A log has the names of people, folders and machines in it, so the repository has only the eight small ones in `tests/fixtures/producer-logs`. For what they do not have, `tests/logs.py` writes small logs with invented names. More logs are read when a variable names their folder, and without it these tests are skipped and say so.

* `VINE_EXAMPLE_LOGS` has the logs of 18 small programs, each in a folder with the name that stands in `tests/logs.py`. `scripts/run_examples.py` makes such logs as `LABEL/some_program`, and here the folder is `upstream-some-program` or `fork-some-program`.
* `VINE_REAL_LOGS` has two large runs, in the folders `trijet` and `lpc`.

Never add a log to the repository, and no table that was made from one. `tests/test_package.py` fails when there is one. After a change of the C scanner run `pip install -e .` again. `tests/test_grammar.py` checks that the scanner in Python does the same.

`scripts/run_examples.py` runs the small programs in `examples/workloads` with a TaskVine that is installed and checks what the parser says about them. Use it when TaskVine has a new version.

## The packages that are needed

`pyproject.toml` and `conda-recipe/meta.yaml` name the same five packages, and a test compares the two. Each lower bound was found by running the tests with it, on the lowest and on the newest Python.

| Package | Lowest | What breaks before it |
|---|---|---|
| polars | 1.42 | Up to Python 3.13 the program aborts when `vine_report` is stopped while it reads a log |
| numpy | 1.22 | `nanmax` has no `initial`, so the timeline cannot be drawn |
| matplotlib | 3.6 | There is no list of the fonts, so no figure can be drawn |
| flask | 3.0 | Flask 2.2 and 2.3 do not work with Werkzeug 3 |
| waitress | 3.0.1 | Older versions work but have known holes, CVE-2024-49768 and CVE-2024-49769 |

## The part of D3 in the pages

`taskvine_report/web/vendor/d3.min.js` has only the functions of D3 that the pages use. It is in the repository, so nobody needs Node to install or build the Python package. When a page needs another function, name it in `scripts/build_d3.mjs`, make the file and its notices again with this command, and commit both.

```bash
npm ci && npm run vendor
```

The whole D3 must not come back. It has the palettes of ColorBrewer, and their Apache license does not go with GPL version 2. The script stops when a package in the file has another license than ISC, and a test looks for the palettes.

## The version

The version stands only in `taskvine_report/__init__.py`. Before a release raise it there, and write it with the date in `CHANGELOG.md` in the place of `Unreleased`. Without a new number pip leaves the package alone that a user has already.

## Build

The workflow in `.github/workflows/ci.yml` builds everything for a release, the source package and the wheels for Linux and macOS, one for each version of Python. Take the files from the run of the commit that you want to publish. They go into a folder with the name of the version, so that files of older versions never get into the upload.

```bash
VERSION=$(python -c "import taskvine_report; print(taskvine_report.__version__)")
mkdir -p dist/$VERSION
gh run download RUN_ID --pattern "package-*" --dir dist/download-$VERSION
cp dist/download-$VERSION/*/taskvine_report_tool-$VERSION* dist/$VERSION/
ls dist/$VERSION                            # one source package, five wheels for Linux and ten for macOS
```

A wheel that was built on your own machine has the name `linux` and not `manylinux`, and PyPI refuses it. To try the build use

```bash
pip install build
python -m build --outdir dist/$VERSION
```

## Publish

Install the files in a new environment first and open a run with them. An upload cannot be replaced.

```bash
pip install twine
python -m twine check --strict dist/$VERSION/*
python -m twine upload dist/$VERSION/*
```

The token for PyPI belongs in `~/.pypirc`, which only you may read.

The conda package is built for each system and each Python on a machine of that system. The second command prints the names of the files that belong to this version, and only those are uploaded.

```bash
conda create -n build -c conda-forge conda-build anaconda-client
conda activate build
for PY in 3.10 3.11 3.12 3.13 3.14; do
    conda build conda-recipe --python $PY --override-channels -c conda-forge --output-folder dist/conda-$VERSION
done
ls dist/conda-$VERSION/*/taskvine-report-tool-$VERSION-*.conda
anaconda upload dist/conda-$VERSION/*/taskvine-report-tool-$VERSION-*.conda
```
