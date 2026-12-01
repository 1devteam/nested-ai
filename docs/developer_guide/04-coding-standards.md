# Coding Standards

OmniPath adheres to a strict set of coding standards to maintain code quality, readability, and security. These standards are enforced automatically by the CI pipeline on every commit.

## Code Formatting

All Python code in the repository is formatted using **Black**, the uncompromising code formatter. This ensures a consistent and readable style across the entire codebase.

-   **Line Length**: 100 characters.

Before committing any code, you should format your changes:

```bash
black backend/ tests/
```

## Linting

We use **Flake8** to lint our code. Flake8 checks for a wide range of style issues and common programming errors.

Our Flake8 configuration is defined in the `.flake8` file at the root of the repository. You can run the linter locally with:

```bash
flake8 backend/ tests/
```

## Type Checking

**Mypy** checks the backend for type and interface errors. Existing typing debt must be corrected; do not suppress errors simply to pass CI.

To run the type checker locally:

```bash
mypy -p backend --ignore-missing-imports --no-strict-optional --warn-unused-ignores --show-error-codes
```

## Security Scanning

We use two primary tools for automated security scanning:

1.  **Bandit**: A static analysis tool that scans for common security vulnerabilities in Python code.
2.  **pip-audit**: A noninteractive scanner of installed Python dependencies for known vulnerabilities.

These checks are run as part of the CI pipeline. You can also run them locally:

```bash
# Run Bandit
bandit -r backend/

# Audit the installed application dependencies using a separate scanner environment
python -m pip install -r requirements.txt
target_site="$(python -c 'import sysconfig; print(sysconfig.get_path("purelib"))')"
audit_env="$(mktemp -d)"
python -m venv "$audit_env"
"$audit_env/bin/python" -m pip install pip-audit==2.10.1
"$audit_env/bin/pip-audit" --strict --path "$target_site"
rm -rf "$audit_env"
```

## CI Enforcement

All of these checks—formatting, linting, type checking, and security scanning—are run as jobs in our GitHub Actions CI pipeline. A pull request cannot be merged unless all of these checks pass.

Adhering to these standards is a requirement for all contributions to the OmniPath project.
