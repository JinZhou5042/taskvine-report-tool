#!/usr/bin/env python3
"""
Setup script for TaskVine Report Tool

Traditional setup.py configuration for reliable PyPI packaging.
"""

from setuptools import Extension, setup
import os
import re

def get_version():
    """Read version from __init__.py without importing the package"""
    init_path = os.path.join(os.path.dirname(__file__), 'taskvine_report', '__init__.py')
    with open(init_path, 'r', encoding='utf-8') as f:
        content = f.read()
    version_match = re.search(r'^__version__ = [\'"]([^\'"]*)[\'"]', content, re.M)
    if version_match:
        return version_match.group(1)
    raise RuntimeError('Unable to find version string.')

with open("README.md", "r", encoding="utf-8") as fh:
    long_description = fh.read()

setup(
    name="taskvine-report-tool",
    version=get_version(),
    author="Collaborative Computing Lab (CCL), University of Notre Dame",
    author_email="jzhou24@nd.edu",
    description="Visualization and analysis tool for TaskVine execution logs",
    long_description=long_description,
    long_description_content_type="text/markdown",
    url="https://github.com/cooperative-computing-lab/taskvine-report-tool",
    project_urls={
        "Documentation": "https://ccl.cse.nd.edu/software/taskvine/",
        "Repository": "https://github.com/cooperative-computing-lab/taskvine-report-tool",
        "Bug Reports": "https://github.com/cooperative-computing-lab/taskvine-report-tool/issues",
        "CCL Homepage": "https://ccl.cse.nd.edu/",
    },
    packages=["taskvine_report", "taskvine_report.vine_parse", "taskvine_report.vine_parse.sources", "taskvine_report.vine_report", "taskvine_report.vine_report.routes", "taskvine_report.vine_export"],
    ext_modules=[
        Extension(
            "taskvine_report.vine_parse._debug_native",
            sources=["taskvine_report/vine_parse/native/debug_native.c"],
            optional=True,
            extra_compile_args=["/O2"] if os.name == "nt" else ["-O3"],
        )
    ],
    classifiers=[
        "Development Status :: 4 - Beta",
        "Intended Audience :: Developers",
        "Intended Audience :: Science/Research",
        "Operating System :: OS Independent",
        "Programming Language :: Python :: 3",
        "Programming Language :: Python :: 3.10",
        "Programming Language :: Python :: 3.11",
        "Programming Language :: Python :: 3.12",
        "Programming Language :: Python :: 3.13",
        "Topic :: Scientific/Engineering",
        "Topic :: System :: Distributed Computing",
        "Topic :: System :: Monitoring",
    ],
    python_requires=">=3.10",
    install_requires=[
        # Lower bounds are the oldest supported releases; upper bounds stop at the
        # next major. requirements.txt pins the exact tested versions.
        "flask>=3.0,<4",
        "cloudpickle>=3.0,<4",
        "tqdm>=4.60,<5",
        "bitarray>=2.8,<4",
        "pytz>=2023.3",
        "graphviz>=0.20,<1",
        "rich>=13.0,<16",
        "polars>=0.20,<3",
        "numpy>=1.24,<3",
        "pyarrow>=14,<27",
        "matplotlib>=3.7,<4",
    ],
    extras_require={
        "dev": [
            "pytest>=8,<10",
            "pytest-cov",
            "black",
            "flake8",
            "mypy",
        ],
        "test": [
            "pytest>=8,<10",
            "pytest-cov",
        ],
    },
    entry_points={
        "console_scripts": [
            "vine_parse=taskvine_report.vine_parse.parse:main",
            "vine_report=taskvine_report.vine_report.report:main",
            "vine_export=taskvine_report.vine_export.export:main",
        ],
    },
    include_package_data=True,
    package_data={
        "taskvine_report.vine_report": [
            "templates/*",
            "templates/**/*",
            "static/*",
            "static/**/*",
            "static/**/**/*",
        ],
    },
    keywords=["taskvine", "workflow", "visualization", "monitoring", "distributed-computing", "ccl", "notre-dame"],
)
