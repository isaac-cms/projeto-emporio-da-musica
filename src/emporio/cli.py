"""CLI:  python -m emporio.cli [--session NAME] [--verbose]
        python -m emporio.cli --script examples/scenarios.json   (runs scripted chats -> examples/*.md)"""
import argparse
import json
import os
import sys
from pathlib import Path

from . import config
from .agent import Agent


def chat(session: str, verbose: bool) -> None:
    agent = Agent(session)
    print(f"Empório da Música — atendimento (sessão '{session}'). Digite 'sair' para encerrar.\n")
    while True:
        try:
            text = input("Você: ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if text.lower() in {"sair", "exit", "quit"}:
            break
        if not text:
            continue
        answer = agent.reply(text)
        if verbose:
            for t in agent.trace:
                print(f"   [tool] {t['tool']}({t['args']})")
        print(f"\nMari: {answer}\n")


def run_script(path: str, outdir: str) -> None:
    """Runs scripted scenarios against the real agent and saves each as a Markdown transcript."""
    scenarios = json.loads(Path(path).read_text(encoding="utf-8"))
    out = Path(outdir)
    out.mkdir(parents=True, exist_ok=True)
    for sc in scenarios:
        if sc.get("now"):
            os.environ["NOW_OVERRIDE"] = sc["now"]
        else:
            os.environ.pop("NOW_OVERRIDE", None)
        agent = Agent(f"example-{sc['id']}", persist=False)
        lines = [f"# {sc['title']}", "", f"_Cenário: {sc['description']}_", "",
                 f"_Data/hora simulada: {config.now():%d/%m/%Y %H:%M}_", ""]
        for user_msg in sc["messages"]:
            answer = agent.reply(user_msg)
            lines += [f"**Cliente:** {user_msg}", ""]
            for t in agent.trace:
                lines.append(f"> 🔧 `{t['tool']}({t['args']})`")
            if agent.trace:
                lines.append("")
            lines += [f"**Mari:** {answer}", ""]
        (out / f"{sc['id']}.md").write_text("\n".join(lines), encoding="utf-8")
        print(f"salvo: {out / (sc['id'] + '.md')}")


def main() -> None:
    ap = argparse.ArgumentParser(description="Agente de atendimento — Empório da Música")
    ap.add_argument("--session", default="default", help="id da conversa (histórico persistido)")
    ap.add_argument("--verbose", action="store_true", help="mostra as ferramentas chamadas")
    ap.add_argument("--script", help="JSON com cenários para gerar transcrições")
    ap.add_argument("--outdir", default="examples")
    a = ap.parse_args()
    if a.script:
        run_script(a.script, a.outdir)
    else:
        chat(a.session, a.verbose)


if __name__ == "__main__":
    sys.exit(main())
