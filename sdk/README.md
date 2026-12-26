# cortex-sdk

Python client for the Cortex MLOps backbone.

```bash
pip install .
```

```python
from cortex_sdk import CortexClient, CortexConfig

# Reads CORTEX_API_KEY, CORTEX_BASE_URL and the per service URL variables.
client = CortexClient(config=CortexConfig.from_env())
print(client.health_check())
```

Errors are raised as `CortexError` or one of its subclasses:
`CortexAuthError`, `CortexNotFoundError`, `CortexConflictError` and
`CortexServiceError`. The repository README has the full walkthrough.
