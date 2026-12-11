"""Let the user steer Apollo's long-term memory by voice."""
from memory import MEMORY
from . import tool


@tool("Remember a fact about the user for all future conversations. Use when they say 'remember that…'.",
      {"fact": ("string", "The fact, written in third person, e.g. 'Prefers tea over coffee'")})
def remember(fact):
    return "Noted. I'll remember that." if MEMORY.add(fact, source="told") else "I already knew that."


@tool("Forget remembered facts that contain certain words. Use when they say 'forget…'.",
      {"about": ("string", "Words identifying what to forget")})
def forget(about):
    n = MEMORY.forget(about)
    return f"Forgotten ({n} item{'s' if n != 1 else ''})." if n else "I had nothing matching that."


@tool("List everything Apollo remembers about the user.")
def list_memories():
    return MEMORY.as_text()
