"""'Help me build': Apollo writes code into ~/ApolloProjects, runs it (with your OK) and opens it."""
import shutil
import subprocess

import config
from . import tool, ask_confirm

SKIP = {".git", ".venv", "venv", "node_modules", "__pycache__", ".DS_Store", "build", "dist"}


def _safe(rel):
    """Resolve a path and make sure it stays inside the workspace."""
    root = config.WORKSPACE.resolve()
    p = (root / (rel or "")).resolve()
    if p != root and root not in p.parents:
        raise ValueError("paths must stay inside ~/ApolloProjects")
    return p


@tool("Create or overwrite a file inside the user's projects folder (~/ApolloProjects). "
      "Use this to build apps and scripts. Write the COMPLETE file content.",
      {"path": ("string", "Relative path including the project folder, e.g. 'expense-tracker/app.py'"),
       "content": ("string", "Full file content")})
def write_file(path, content):
    p = _safe(path)
    existed = p.exists()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content)
    return f"{'Updated' if existed else 'Created'} {path} ({len(content.splitlines())} lines)."


@tool("Read a file from the projects folder.", {"path": ("string", "Relative path, e.g. 'expense-tracker/app.py'")})
def read_file(path):
    p = _safe(path)
    if not p.is_file():
        return f"{path} doesn't exist."
    text = p.read_text(errors="replace")
    return text if len(text) <= 8000 else text[:8000] + f"\n…(truncated, {len(text)} chars total)"


@tool("List projects, or the files inside one project.",
      {"project": ("string", "Project folder name; omit to list all projects")}, optional=("project",))
def list_project_files(project=None):
    root = _safe(project)
    if not root.exists():
        return f"No project called {project}."
    if not project:
        names = sorted(p.name for p in root.iterdir() if p.is_dir() and p.name not in SKIP)
        return "Projects: " + ", ".join(names) if names else "No projects yet."
    files = [str(p.relative_to(root)) for p in sorted(root.rglob("*"))
             if p.is_file() and not SKIP.intersection(p.parts)]
    return "\n".join(files[:100]) or "The project is empty."


@tool("Run a terminal command inside a project folder (install packages, run the app, run tests). "
      "The user is asked to approve every command first.",
      {"command": ("string", "Shell command, e.g. 'python3 app.py'"),
       "project": ("string", "Project folder to run it in")}, optional=("project",))
def run_command(command, project=None):
    cwd = _safe(project)
    if not cwd.is_dir():
        return f"No project folder called {project}."
    if not ask_confirm(f"Apollo wants to run:  {command}\n    in {cwd}\n    Allow?"):
        return "The user declined to run that command."
    try:
        r = subprocess.run(command, shell=True, cwd=cwd, capture_output=True, text=True, timeout=180)
    except subprocess.TimeoutExpired:
        return "The command was still running after 3 minutes, so I stopped it."
    out = (r.stdout + ("\n" + r.stderr if r.stderr else "")).strip()
    return f"Exit code {r.returncode}.\n{out[-3000:] or '(no output)'}"


@tool("Open a project in the code editor (VS Code if installed, otherwise Finder).",
      {"project": ("string", "Project folder name")})
def open_project(project):
    p = _safe(project)
    if not p.exists():
        return f"No project called {project}."
    if shutil.which("code"):
        subprocess.run(["code", str(p)])
        return f"Opened {project} in VS Code."
    r = subprocess.run(["open", "-a", "Visual Studio Code", str(p)], capture_output=True)
    if r.returncode != 0:
        subprocess.run(["open", str(p)])
        return f"Opened {project} in Finder."
    return f"Opened {project} in VS Code."
