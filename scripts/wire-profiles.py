#!/usr/bin/env python3
"""Create, group, configure and wire the magnus919 Hermes profiles.

Usage: python3 wire_profiles.py [--repo DIR] [--free-first] [--keep-symlinks] [-y]
Safe to re-run. Needs PyYAML, git and `hermes` on PATH (Linux).
"""
import argparse, json, os, re, shutil, subprocess, sys
from pathlib import Path
import yaml

GROUPS = {
    "exec": "ceo cto cfo coo cpo cmo clo chro chief-of-staff orchestrator",
    "design": "technical-architect data-architect spec-driven-development "
              "implementation-planner product-manager kanban-strategist",
    "build": "backend-engineer frontend-engineer data-engineer ml-engineer platform-engineer "
             "site-reliability-engineer debugger oss-contributor",
    "gate": "reviewer verifier qa-engineer security-engineer",
    "content": "writer editor copy-editor technical-writer seo-specialist brand-designer ux-designer",
    "discovery": "researcher data-scientist wonderer curator",
}
GROUP_TIER = {"exec": "strong", "design": "strong", "build": "mid",
              "gate": "strong", "content": "mid", "discovery": "mid"}
TIER_EXCEPTIONS = {"debugger": "strong", "copy-editor": "fast", "seo-specialist": "fast"}

FREELLMAPI_URL = os.environ.get("FREELLMAPI_URL", "http://127.0.0.1:3001/v1")

# "chain": paid (provider, model), cheapest first. "auto": FreeLLMAPI model, used
# after the paid chain, or before it with --free-first.
TIERS = {
    "strong": {"effort": "xhigh", "auto": "auto:smart", "chain": [
        ("openrouter", "google/gemini-helium"), ("venice", "gemini-helium")]},
    "mid": {"effort": "max", "auto": "auto:balanced", "chain": [
        ("venice", "kimi-k3-2-flash"), ("openrouter", "moonshotai/kimi-k3.2-flash")]},
    "fast": {"effort": "max", "auto": "auto:fast", "chain": [
        ("openrouter", "deepseek/deepseek-v4.1-flash-1214"), ("venice", "deepseek-v4-1-flash-1214")]},
}
PROVIDERS = {
    "venice": {"base_url": "https://api.venice.ai/api/v1", "key_env": "VENICE_API_KEY"},
    "freellmapi": {"base_url": FREELLMAPI_URL, "key_env": "FREELLMAPI_KEY"},
}


def symlink(target, link):
    """Point link at target, keeping a .bak of any real file or folder in the way."""
    if link.is_symlink():
        link.unlink()
    elif link.exists():
        backup = link.parent.parent / f"{link.name}.bak" if link.parent.name == "skills" \
            else link.with_name(link.name + ".bak")
        link.rename(backup)
    link.symlink_to(target)


def link_profile(repo, home, name):
    src, dst = repo / "profiles" / name, home / "profiles" / name
    # The profile folder must be real: Hermes resolves symlinks, and a folder that
    # resolves outside ~/.hermes/profiles is treated as "custom" (default Honcho peer).
    if not dst.exists():
        subprocess.run(["hermes", "profile", "create", name, "--clone-from", "default"], check=True)
    elif not (dst / "config.yaml").exists():
        sys.exit(f"{dst} looks half-created (no config.yaml). Check it, move it away and re-run.")
    for item in ("SOUL.md", "profile.yaml"):
        symlink(src / item, dst / item)
    (dst / "skills").mkdir(exist_ok=True)
    for skill in (src / "skills").iterdir():
        symlink(skill.resolve(), dst / "skills" / skill.name)


def configure(profile_dir, tier, free_first):
    path = profile_dir / "config.yaml"
    cfg = (yaml.safe_load(path.read_text()) if path.exists() else None) or {}
    t = TIERS[tier]
    free = ("freellmapi", t["auto"])
    chain = [free, *t["chain"]] if free_first else [*t["chain"], free]
    cfg["model"] = {"provider": chain[0][0], "default": chain[0][1]}
    cfg["providers"] = {**(cfg.get("providers") or {}), **PROVIDERS}
    cfg["fallback_providers"] = [{"provider": p, "model": m} for p, m in chain[1:]]
    cfg.pop("fallback_model", None)
    cfg.setdefault("agent", {})["reasoning_effort"] = t["effort"]
    cfg.setdefault("provider_routing", {})["sort"] = "price"
    path.write_text(yaml.safe_dump(cfg, sort_keys=False))


def set_peer(profile_dir, name, group):
    path = profile_dir / "honcho.json"
    data = json.loads(path.read_text()) if path.exists() else {}
    block = data.get("hosts", {}).get(f"hermes_{name}")
    if block is None:
        print(f"WARNING {name}: no Honcho host block, aiPeer not set")
        return
    block["aiPeer"] = group
    path.write_text(json.dumps(data, indent=2) + "\n")
    path.chmod(0o600)


def confirm(args, repo, home):
    """On the first run, list what will happen and ask before doing it."""
    marker = home / ".wire_hermes_profiles"
    if marker.exists() or args.yes:
        return marker
    links = "KEEP them and skip those profiles" if args.keep_symlinks else "REMOVE them (targets are not deleted)"
    order = "FreeLLMAPI first, then paid" if args.free_first else "paid first, then FreeLLMAPI"
    print(f"""This will:
  1. Use the repo in {repo}, cloning it if missing       [--repo DIR]
  2. Existing profile symlinks in {home / "profiles"}: {links}   [--keep-symlinks]
  3. Create missing profiles as clones of "default"
  4. Symlink SOUL.md, profile.yaml and skills from the repo, renaming clashing files to *.bak
  5. Set each profile's Honcho aiPeer to its group
  6. Overwrite each profile's model settings: {order}   [--free-first]
This list is shown until you accept it once. -y skips it.""")
    try:
        answer = input("Continue? (y/n) ")
    except EOFError:
        answer = "n"
    if answer.strip().lower() not in ("y", "yes"):
        sys.exit("Aborted, nothing changed.")
    return marker


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--repo", default="~/hermes-profiles")
    ap.add_argument("--free-first", action="store_true",
                    help="try FreeLLMAPI before the paid providers (re-run without it to undo)")
    ap.add_argument("--keep-symlinks", action="store_true",
                    help="leave symlinked profiles alone instead of replacing them")
    ap.add_argument("-y", "--yes", action="store_true", help="don't ask for confirmation")
    args = ap.parse_args()
    repo = Path(args.repo).expanduser().resolve()
    home = Path(os.environ.get("HERMES_HOME", "~/.hermes")).expanduser()
    marker = confirm(args, repo, home)
    if not repo.exists():
        subprocess.run(["git", "clone", "https://github.com/magnus919/hermes-profiles", str(repo)], check=True)

    names = {n: g for g, members in GROUPS.items() for n in members.split()}
    found = {p.name for p in (repo / "profiles").iterdir() if p.is_dir()}
    if found != set(names):
        sys.exit(f"Group list and repo differ: {sorted(found ^ set(names))}")

    # A profile folder that was symlinked before has runtime files inside the clone.
    dirty = [n for n in names if (repo / "profiles" / n / "config.yaml").exists()]
    if dirty:
        sys.exit(f"{repo} holds Hermes runtime files ({', '.join(dirty[:3])}...). "
                 "Use a fresh clone (--repo DIR).")
    (home / "profiles").mkdir(parents=True, exist_ok=True)
    marker.touch()
    # Remove every old link before the first "profile create": Hermes scans all profiles.
    kept = set()
    for name in names:
        dst = home / "profiles" / name
        if dst.is_symlink():
            if args.keep_symlinks:
                kept.add(name)
            else:
                dst.unlink()
    for name, group in names.items():
        tier = TIER_EXCEPTIONS.get(name, GROUP_TIER[group])
        if name in kept:
            print(f"{name:28} skipped (symlink kept)")
            continue
        link_profile(repo, home, name)
        configure(home / "profiles" / name, tier, args.free_first)
        set_peer(home / "profiles" / name, name, group)
        print(f"{name:28} peer={group:10} tier={tier}")


if __name__ == "__main__":
    main()
