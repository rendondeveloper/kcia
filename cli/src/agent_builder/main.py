import typer

from agent_builder import VERSION
from agent_builder.terminal_title import set_agent_builder_terminal_title
from agent_builder.commands.agent import app as agent_app
from agent_builder.commands.ask import ask
from agent_builder.commands.auth import app as auth_app
from agent_builder.commands.branch import app as branch_app
from agent_builder.commands.commit import commit_command
from agent_builder.commands.cycle import app as cycle_app
from agent_builder.commands.doctor import doctor
from agent_builder.commands.init import init
from agent_builder.commands.mcp import app as mcp_app
from agent_builder.commands.profile import app as profile_app
from agent_builder.commands.session import app as session_app
from agent_builder.commands.skill import app as skill_app
from agent_builder.commands.sync import sync
from agent_builder.commands.e2e import app as e2e_app
from agent_builder.commands.work import app as work_app

ROOT_HELP = """agent_builder: control plane CLI for development agents

Common commands:

  agent_builder init
  agent_builder profile list
  agent_builder agent show
  agent_builder work "fix the overflow"
  agent_builder branch start
  agent_builder done
  agent_builder doctor
  agent_builder ask "which profiles apply to lib/main.dart?"
  agent_builder session log --title "..."
"""

app = typer.Typer(help=ROOT_HELP, no_args_is_help=True)

app.command("init", help="Initialize `.ai/` and generated adapters in the current repository.")(init)
app.add_typer(work_app, name="work")
app.add_typer(e2e_app, name="e2e")
app.add_typer(agent_app, name="agent")
app.add_typer(profile_app, name="profile")
app.add_typer(session_app, name="session")
app.add_typer(auth_app, name="auth")
app.add_typer(branch_app, name="branch")
app.add_typer(cycle_app, name="cycle")
app.add_typer(mcp_app, name="mcp")
app.add_typer(skill_app, name="skill")

app.command(
    "done",
    help="Review and write the commits that close the task; session history is saved automatically.",
)(commit_command)
app.command("doctor", help="Validate local setup and repository configuration.")(doctor)
app.command(
    "ask",
    help="Ask the planner about this repository without creating a task.",
)(ask)
app.command("sync", help="Sync the control plane and re-render adapters.")(sync)


def _version_callback(value: bool) -> None:
    if value:
        typer.echo(f"agent_builder {VERSION}")
        raise typer.Exit()


@app.callback()
def main(
    version: bool = typer.Option(
        False,
        "--version",
        "-V",
        help="Show the agent_builder version and exit.",
        callback=_version_callback,
        is_eager=True,
    ),
) -> None:
    """agent_builder control plane CLI."""
    set_agent_builder_terminal_title()
