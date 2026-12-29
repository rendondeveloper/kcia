# Python security

## Secrets

- Never commit API keys, tokens, or passwords; load them from environment or a secret store.
- Do not log secrets or full authentication headers.

## Input and output

- Validate and normalize untrusted input at boundaries before it reaches domain logic.
- Use parameterized queries or an ORM; never interpolate user input into SQL strings.

## Dangerous APIs

- Never use `eval()` or `exec()` on untrusted strings.
- Never use `pickle` with untrusted data.
- Use `yaml.safe_load()`; never `yaml.load()` without a safe loader on untrusted YAML.
- Avoid `subprocess` with `shell=True` when arguments include user-controlled values.