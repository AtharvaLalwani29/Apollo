"""Skill registry. Add a skill by decorating a function with @tool — that's all.

    @tool("What it does, for the AI.", {"city": ("string", "City name")}, optional=("city",))
    def my_skill(city=None):
        return "result text the AI will read"
"""
import inspect
import json
import subprocess

_TOOLS = {}


def tool(description, params=None, optional=()):
    params = params or {}

    def deco(fn):
        props = {n: {"type": t, "description": d} for n, (t, d) in params.items()}
        _TOOLS[fn.__name__] = {
            "fn": fn,
            "schema": {"type": "function", "function": {
                "name": fn.__name__,
                "description": description,
                "parameters": {"type": "object", "properties": props,
                               "required": [n for n in params if n not in optional]},
            }},
        }
        return fn
    return deco


def schemas(names=None):
    if names is None:
        return [t["schema"] for t in _TOOLS.values()]
    return [_TOOLS[n]["schema"] for n in names if n in _TOOLS]


def names():
    return sorted(_TOOLS)


def run(name, args):
    t = _TOOLS.get(name)
    if not t:
        return f"Error: there is no tool called {name}."
    if isinstance(args, str):
        try:
            args = json.loads(args) if args.strip() else {}
        except json.JSONDecodeError:
            args = {}
    accepted = inspect.signature(t["fn"]).parameters
    args = {k: v for k, v in (args or {}).items() if k in accepted and v not in (None, "")}
    try:
        out = t["fn"](**args)
    except TypeError as e:
        return f"Error: wrong arguments for {name}: {e}"
    except Exception as e:
        return f"Error while running {name}: {e}"
    return "Done." if out is None else str(out)


# ── AppleScript helpers ──────────────────────────────────────────────
def osascript(script, timeout=30):
    r = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=timeout)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip() or "AppleScript failed")
    return r.stdout.strip()


def as_str(s):
    """Turn a Python string into an AppleScript string expression (handles quotes and new lines)."""
    s = str(s).replace("\\", "\\\\").replace('"', '\\"').replace("\r", "")
    return '("' + s.replace("\n", '" & linefeed & "') + '")'


def as_bool(v):
    return str(v).strip().lower() in ("true", "1", "yes", "on")


# ── approval for risky actions: a macOS dialog with Allow / Deny ─────
def _dialog_confirm(question):
    script = (f"display dialog {as_str(question)} with title \"APOLLO needs your OK\" "
              "buttons {\"Deny\", \"Allow\"} default button \"Deny\" cancel button \"Deny\" "
              "with icon caution giving up after 120")
    try:
        r = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=130)
        return r.returncode == 0 and "button returned:Allow" in r.stdout
    except FileNotFoundError:          # not on a Mac (testing): fall back to the terminal
        try:
            return input(f"\n⚠️  {question} [y/N] ").strip().lower() in ("y", "yes")
        except EOFError:
            return False
    except subprocess.TimeoutExpired:
        return False


confirm = _dialog_confirm


def ask_confirm(question):
    return confirm(question)


def load_all():
    from . import mac, info, productivity, mail, builder, memory_tools, apple_apps  # noqa: F401
