---
name: "test-isolation"
description: "Make the default test run unable to reach the network, real credentials or paid services, with a guard that is itself tested, scripted fakes passed in through a narrow interface, and slow tests that are marked and skip with a named reason. Use when tests are slow, flaky or cost money, when code calls an external API, or when adding the first test for code with a network dependency."
---

# Test isolation

The default test run should be fast, free and the same on every machine. That is only true
if it cannot touch the outside world, even by accident. This skill makes the isolation a
mechanism, not a habit.

## The rules

1. **Fast tests cannot open a connection.** A guard applied to every fast test makes any network call raise a clear error. Not "should not": cannot.
2. **Fast tests cannot see real credentials.** The same guard removes real keys and endpoints from the environment, so a developer's shell cannot leak into a test.
3. **The guard is tested.** One test tries to connect and expects the block. One checks a planted key is gone. A guard nobody tests gets turned off by a refactor.
4. **External services sit behind one narrow interface.** One module talks to the SDK. Everything else takes that interface as an argument.
5. **Tests pass a fake, never patch internals.** A fake is a small real object implementing the interface. No patching of module attributes, no mock library for your own code.
6. **Fakes are scripted and strict.** A fake takes the replies it will give, in order, and fails loudly when asked for one more. That proves "called exactly this many times" with no call counting.
7. **Time is injected.** Pass the sleep function and the clock in. Tests of retry and backoff record the waits and never wait.
8. **Slow tests are marked and excluded by default.** Anything that hits a real service is marked, runs only when asked for, and is the only kind allowed past the guard.
9. **A slow test with missing setup skips and says what is missing.** "skipped: API_KEY, MODEL_NAME not set", never a pass and never a crash.
10. **The adapter is tested against the real SDK with a fake transport.** Intercept at the HTTP layer so the SDK's own code runs, with no socket.

## Detect first

Find the test runner, how it marks or tags tests, where shared setup lives, and every place
the code reaches outside the process: HTTP clients, SDKs, databases, queues, the clock,
randomness, the filesystem outside a temp folder. List the environment variables that carry
real keys or endpoints.

## The guard

Apply it automatically to every test, and let only marked slow tests through. In pytest:

```python
BLOCKED_PREFIXES = ("OPENAI_", "AWS_", "STRIPE_")

class NetworkBlocked(RuntimeError): ...

def _blocked(*args, **kwargs):
    raise NetworkBlocked("fast tests may not use the network; mark the test slow")

@pytest.fixture(autouse=True)
def fast_test_isolation(request, monkeypatch):
    if request.node.get_closest_marker("slow"):
        return
    for name in list(os.environ):
        if name.startswith(BLOCKED_PREFIXES):
            monkeypatch.delenv(name)
    monkeypatch.setattr(socket.socket, "connect", _blocked)
    monkeypatch.setattr(socket.socket, "connect_ex", _blocked)
    monkeypatch.setattr(socket, "getaddrinfo", _blocked)
```

Other stacks use the same idea at their own choke point: in Node, a global setup file that
makes `fetch`, `http.request` and `net.connect` throw (or `nock.disableNetConnect()`); in Go,
a default `http.RoundTripper` in tests that fails; in Java, a test extension that installs a
failing socket factory. Patching the socket layer inside the guard is the one place patching
is right, because the guard is test infrastructure and not a stand-in for your code.

Then test the guard itself: a fast test that opens a socket and expects the block, and one
that sets a blocked variable before the guard runs and expects it gone.

## The scripted fake

```python
class FakeClient:
    def __init__(self, *replies):
        self._replies = list(replies)
        self.calls = []

    def complete(self, request):
        self.calls.append(request)
        if not self._replies:
            raise AssertionError("FakeClient was called more times than it has replies")
        reply = self._replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply
```

A reply can be a value or an exception, so one fake covers success, timeout and bad output:
`FakeClient(TimeoutError(), TimeoutError(), "ok")` is a whole retry test's setup. Read
`fake.calls` to assert on what was sent.

If production code builds its own client, change it to take the client as an argument. That
change is the point: it is what makes the code testable.

## Slow tests

- Mark them (`slow`, plus `paid` if they cost money) and exclude the mark in the default options, so plain `pytest` or `npm test` stays fast.
- Give them a recognisable name such as `test_real_*`.
- Skip at collection time when a needed variable is missing, with the missing names in the reason.
- Run them in CI too, where they all skip, with skip reasons printed. That proves they still collect and import.
- Write the expected result down before the first live run.

## Review checklist

1. Does a fast test that tries to connect fail with the guard's error? Try it.
2. Is there a test of the guard?
3. Does any test patch a module attribute, or use a mock where a small fake would do?
4. Does any fast test sleep, read the real clock, or depend on test order?
5. Is the SDK imported in exactly one module?
6. Do slow tests skip with the missing variable named, and are they excluded by default?
