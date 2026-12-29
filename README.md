# Governed Text-to-SQL

Deterministic-first natural-language access to relational data. Approved query templates handle known questions; optional LLM generation handles other requests using a policy-filtered schema. SQLite enforces read-only execution and explicit table and column permissions independently of model instructions.

## Architecture

```mermaid
flowchart TD
    A[Question] --> B{Approved template?}
    B -->|Yes| C[Deterministic SQL]
    B -->|No| D[Allowed schema catalog]
    D --> E[SQL generator on demand]
    C --> F[Optional SQLGlot AST validation]
    E --> F
    F --> G[SQLite read-only connection]
    G --> H[Native authorizer and resource limits]
    H -->|Allowed| I[Bounded query result]
    H -->|Denied| J[Query rejected]
```

LangGraph optionally orchestrates the template, generation and AST-validation nodes. The core service can run without LangGraph or SQLGlot; both paths share the native SQLite authorization boundary.

## Implemented capabilities

- Designed a deterministic-first, LLM-on-demand query architecture.
- Implemented explicit table and column policies and a filtered schema catalog for generation.
- Integrated an optional OpenAI-compatible SQL generator and LangGraph planning workflow with SQLGlot AST checks.
- Developed read-only SQLite execution with native authorizer checks, function allowlists, single-statement execution and resource limits.
- Added bounded results, execution outcome logging, policy regression tests and CI validation.

## Advantages and trade-offs

| Design | Advantage |
| --- | --- |
| Approved query templates | Known questions bypass model inference |
| Filtered schema | Generation sees permitted tables and columns only |
| Native database authorizer | Enforces permissions on resolved references, including nested queries and filters |
| Read-only connection | Adds an independent write-protection layer |
| VM and row limits | Bounds query execution work and returned rows |

An LLM is a reasoning component, not a replacement for every task. SQL generation is not an authorization decision. Never rely on a prompt or parser alone as a security boundary.

## Installation and usage

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e '.[dev]'
python -m pytest -q
python -m examples.benchmark
```

```python
from governed_sql import Policy, ReadOnlyExecutor, Service

# Use an existing SQLite file containing the approved sales columns.
executor = ReadOnlyExecutor('sales.db', Policy({'sales': frozenset({'region', 'amount'})}))
service = Service(executor, {'total sales': 'SELECT sum(amount) FROM sales'})
print(service.ask('total sales').rows)
```

For LLM generation, install `.[openai,graph]` and configure an approved model endpoint using the OpenAI client. Pass `OpenAISQLGenerator(client, model_name)` from `governed_sql.model` as the third argument to `Service`. The generator receives the question and permitted schema; configure provider timeouts and avoid sending sensitive questions to unauthorized endpoints.

```python
from governed_sql.graph import build_graph, ask_graph

# service can also be configured with an optional SQL generator.
graph = build_graph(service)
print(ask_graph(service, graph, 'total sales').rows)
```

The graph accepts one SELECT AST, then passes the original statement to the same native executor. Templates are trusted configuration; the executor also accepts bound parameters for direct queries.

## Repository structure

- `governed_sql/engine.py` — policy, schema catalog, query routing and SQLite execution.
- `governed_sql/graph.py` — optional LangGraph and SQLGlot integration.
- `governed_sql/model.py` — OpenAI-compatible generation adapter.
- `tests/` — execution, policy and integration tests.
- `examples/benchmark.py` — synthetic sales workload and policy rejection checks.
- `.github/workflows/ci.yml` — Python 3.11–3.13 validation including graph extras.

## Testing and benchmarks

The synthetic workload exercises two valid requests and seven policy rejection cases, including prohibited columns, tables, views, functions and multiple statements. The generator is a deterministic stand-in. Run `pip install -e '.[dev,graph]'` to include the optional graph integration test. Tests cover row truncation, resource limits and the generator adapter contract.

## Technical constraints

The executor targets trusted, ordinary SQLite tables; it does not implement row-level security, tenant isolation, disclosure control or cross-database dialect support. Approved columns may still disclose sensitive information through aggregates or joins. Configure policies server-side per identity and use trusted database files and filesystem permissions. The VM progress handler is a cooperative resource limit, not a guaranteed wall-clock deadline. Row limits are not a total response-byte limit. Outcome logs are not an immutable audit trail. Model output correctness and live provider performance require application-specific evaluation. The synthetic policy cases are not a comprehensive security assessment.
