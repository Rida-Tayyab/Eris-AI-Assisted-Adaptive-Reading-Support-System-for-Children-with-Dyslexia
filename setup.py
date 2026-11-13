"""
Setup script for ERIS package.

Install in development mode:
    pip install -e .

Install for production:
    pip install .
"""
from setuptools import setup, find_packages
from pathlib import Path

# Read README for long description
readme_path = Path(__file__).parent / "README.md"
long_description = readme_path.read_text(encoding="utf-8") if readme_path.exists() else ""

# Read requirements
requirements_path = Path(__file__).parent / "requirements.txt"
requirements = []
if requirements_path.exists():
    with open(requirements_path, encoding="utf-8") as f:
        requirements = [
            line.strip()
            for line in f
            if line.strip() and not line.startswith("#")
        ]

setup(
    name="eris-reading-assessment",
    version="0.1.0",
    author="ERIS Team",
    description="AI-Assisted Adaptive Reading Support System for Children with Dyslexia",
    long_description=long_description,
    long_description_content_type="text/markdown",
    url="https://github.com/yourusername/eris",
    packages=find_packages(exclude=["notebooks", "tests"]),
    classifiers=[
        "Development Status :: 3 - Alpha",
        "Intended Audience :: Science/Research",
        "Intended Audience :: Education",
        "Topic :: Scientific/Engineering :: Artificial Intelligence",
        "Topic :: Education",
        "Programming Language :: Python :: 3",
        "Programming Language :: Python :: 3.8",
        "Programming Language :: Python :: 3.9",
        "Programming Language :: Python :: 3.10",
        "License :: OSI Approved :: MIT License",
    ],
    python_requires=">=3.8",
    install_requires=requirements,
    # NOTE: Base install (pip install .) runs in phone-only mode.
    # For full word+phone analysis, install the [full] extra:
    #   pip install -e ".[full]"
    # The assess() API automatically falls back to phone-only if NeMo is missing.
    extras_require={
        "dev": [
            "pytest>=7.0.0",
            "black>=22.0.0",
            "flake8>=4.0.0",
            "mypy>=0.950",
        ],
        "notebooks": [
            "jupyter>=1.0.0",
            "ipykernel>=6.0.0",
            "matplotlib>=3.5.0",
        ],
        "full": [
            # NOTE: No validated version pin found in repo/notebooks/environment
            # Using unpinned nemo_toolkit[asr] to match requirements.txt note
            "nemo_toolkit[asr]",
        ],
    },
)
