# Async Python

## Concurrency

- Use `asyncio.gather()` for independent I/O-bound work in parallel.
- Wrap blocking calls with `asyncio.to_thread()` for blocking I/O; use processes for CPU-bound work (threads do not bypass the GIL for pure Python CPU work).
- Prefer `asyncio.timeout()` (or `asyncio.wait_for`) around external calls.

## HTTP and libraries

- In async code use `httpx.AsyncClient` (or the framework's async client), not blocking `requests`.
- Do not call blocking database or filesystem APIs directly in async handlers without offloading.