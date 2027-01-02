#!/usr/bin/env python3
"""Create, group, configure and wire the wintegr/hermes-profiles (a Magnus919 original)

Usage: python3 wire-profiles.py [--repo DIR] [--free-first] [--keep-symlinks]
                                [--copy-env | --no-copy-env]
                                [--copy-memory] [--copy-user]
                                [--no-share-skills] [-y]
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
MESSAGING = re.compile(r"\s*(export\s+)?(TELEGRAM|DISCORD|SLACK|WHATSAPP|SIGNAL|MATRIX|MATTERMOST|"
                       r"SMS|TWILIO|EMAIL|WEIXIN|QQ|GATEWAY)_")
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


def copy_default_env(home, dst):
    """Copy the default .env without messaging settings (two gateways must not share a bot)."""
    source = home / ".env"
    if not source.exists():
        return
    lines = source.read_text().splitlines(keepends=True)
    kept = [line for line in lines if not MESSAGING.match(line)]
    (dst / ".env").write_text("".join(kept))
    (dst / ".env").chmod(0o600)


def copy_memory_files(home, dst, files):
    """Copy the default profile's memory files; a file the profile already has is kept."""
    for filename in files:
        source, target = home / "memories" / filename, dst / "memories" / filename
        if source.is_file() and not target.exists():
            target.parent.mkdir(exist_ok=True)
            shutil.copy2(source, target)


def link_profile(repo, home, name, copy_env):
    src, dst = repo / "profiles" / name, home / "profiles" / name
    # The profile folder must be real: Hermes resolves symlinks, and a folder that
    # resolves outside ~/.hermes/profiles is treated as "custom" (default Honcho peer).
    if not dst.exists():
        # A bare profile (bundled skills only): nothing else is taken from "default".
        subprocess.run(["hermes", "profile", "create", name], check=True)
        (dst / "SOUL.md").unlink(missing_ok=True)  # replaced by the repo's
        if copy_env:
            copy_default_env(home, dst)
    if not (dst / "plugins" / "honcho").exists():
        shutil.copytree(home / "plugins" / "honcho", dst / "plugins" / "honcho", symlinks=True)
    for item in ("SOUL.md", "profile.yaml"):
        symlink(src / item, dst / item)
    (dst / "skills").mkdir(exist_ok=True)
    for skill in (src / "skills").iterdir():
        symlink(skill.resolve(), dst / "skills" / skill.name)


def share_skills(cfg, shared_dir, enabled):
    """Add or remove the default profile's skills folder in skills.external_dirs."""
    skills = cfg.get("skills") or {}
    dirs = skills.get("external_dirs") or []
    dirs = [dirs] if isinstance(dirs, str) else list(dirs)
    ours = [d for d in dirs if Path(os.path.expandvars(d)).expanduser() == shared_dir]
    if enabled and not ours:
        dirs.append(str(shared_dir))
    elif not enabled:
        dirs = [d for d in dirs if d not in ours]
    if dirs or "external_dirs" in skills:
        skills["external_dirs"] = dirs
        cfg["skills"] = skills


def configure(profile_dir, tier, free_first, shared_dir, share):
    path = profile_dir / "config.yaml"
    cfg = (yaml.safe_load(path.read_text()) if path.exists() else None) or {}
    t = TIERS[tier]
    cfg.setdefault("memory", {})["provider"] = "honcho"
    plugins = cfg.setdefault("plugins", {})
    plugins["enabled"] = sorted(set(plugins.get("enabled") or []) | {"honcho"})
    free = ("freellmapi", t["auto"])
    chain = [free, *t["chain"]] if free_first else [*t["chain"], free]
    cfg["model"] = {"provider": chain[0][0], "default": chain[0][1]}
    cfg["providers"] = {**(cfg.get("providers") or {}), **PROVIDERS}
    cfg["fallback_providers"] = [{"provider": p, "model": m} for p, m in chain[1:]]
    cfg.pop("fallback_model", None)
    cfg.setdefault("agent", {})["reasoning_effort"] = t["effort"]
    cfg.setdefault("provider_routing", {})["sort"] = "price"
    share_skills(cfg, shared_dir, share)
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


def confirm(args, repo, home, env_note):
    state = lambda on: "COPY from default" if on else "do not copy"
    """On the first run, list what will happen and ask before doing it."""
    marker = home / ".wire_hermes_profiles"
    if marker.exists() or args.yes:
        return marker
    links = "KEEP them and skip those profiles" if args.keep_symlinks else "REMOVE them (targets are not deleted)"
    order = "FreeLLMAPI first, then paid" if args.free_first else "paid first, then FreeLLMAPI"
    print(f"""This will:
  1. Use the repo in {repo}, cloning it if missing       [--repo DIR]
  2. Existing profile symlinks in {home / "profiles"}: {links}   [--keep-symlinks]
  3. Create missing profiles bare (no clone), add the Honcho plugin, run "hermes honcho sync"
     {env_note}   [--copy-env | --no-copy-env]
  4. MEMORY.md: {state(args.copy_memory)}   [--copy-memory]
     USER.md:   {state(args.copy_user)}   [--copy-user]
  5. Symlink SOUL.md, profile.yaml and skills from the repo, renaming clashing files to *.bak
  6. Set each profile's Honcho aiPeer to its group
  7. Overwrite each profile's model settings: {order}   [--free-first]
  8. Default's skills ({home / "skills"}): {"NOT shared" if args.no_share_skills else "shared with every profile"}   [--no-share-skills]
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
    env = ap.add_mutually_exclusive_group()
    env.add_argument("--copy-env", action="store_true",
                     help="give new profiles a .env copy even if the managed .env exists")
    env.add_argument("--no-copy-env", action="store_true",
                     help="no .env copy even if there is no managed .env")
    ap.add_argument("--copy-memory", action="store_true", help="copy default's MEMORY.md into profiles")
    ap.add_argument("--copy-user", action="store_true", help="copy default's USER.md into profiles")
    ap.add_argument("--no-share-skills", action="store_true",
                    help="don't let profiles see the default profile's skills (removes earlier sharing)")
    ap.add_argument("-y", "--yes", action="store_true", help="don't ask for confirmation")
    args = ap.parse_args()
    repo = Path(args.repo).expanduser().resolve()
    home = Path(os.environ.get("HERMES_HOME", "~/.hermes")).expanduser()
    managed = Path(os.environ.get("HERMES_MANAGED_DIR") or "/etc/hermes") / ".env"
    found_managed = managed.is_file()
    if found_managed and not os.access(managed, os.R_OK):
        sys.exit(f"{managed} exists but this user can't read it. Fix its permissions and re-run.")
    copy_env = args.copy_env or (not found_managed and not args.no_copy_env)
    env_note = f"{managed} {'found' if found_managed else 'NOT found'}: new profiles " + (
        "get a copy of the default .env (without messaging settings)" if copy_env
        else "get no copy of the default .env")
    if not copy_env and not found_managed:
        env_note += ", so API keys must come from your shell environment"
    marker = confirm(args, repo, home, env_note)
    print(env_note)
    print(f"Default skills shared with profiles: {'no' if args.no_share_skills else 'yes'}")
    memory_files = [f for f, on in (("MEMORY.md", args.copy_memory), ("USER.md", args.copy_user)) if on]
    print(f"Memory files copied from default: {', '.join(memory_files) or 'none'}")
    if not repo.exists():
        subprocess.run(["git", "clone", "https://github.com/wintegr/hermes-profiles", str(repo)], check=True)

    names = {n: g for g, members in GROUPS.items() for n in members.split()}
    found = {p.name for p in (repo / "profiles").iterdir() if p.is_dir()}
    if found != set(names):
        sys.exit(f"Group list and repo differ: {sorted(found ^ set(names))}")

    # A profile folder that was symlinked before has runtime files inside the clone.
    dirty = [n for n in names if (repo / "profiles" / n / "config.yaml").exists()]
    if dirty:
        sys.exit(f"{repo} holds Hermes runtime files ({', '.join(dirty[:3])}...). "
                 "Use a fresh clone (--repo DIR).")
    if not (home / "plugins" / "honcho").is_dir():
        sys.exit(f"No Honcho plugin in {home / 'plugins'}. Set up Honcho on the default profile first.")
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
        link_profile(repo, home, name, copy_env)
        configure(home / "profiles" / name, tier, args.free_first,
                  home / "skills", not args.no_share_skills)
        copy_memory_files(home, home / "profiles" / name, memory_files)
        print(f"{name:28} peer={group:10} tier={tier}")

    # One Hermes command writes every missing Honcho block (your peer and pin are inherited,
    # aiPeer = profile name); then move each aiPeer to its group.
    subprocess.run(["hermes", "honcho", "sync"], check=True, env={**os.environ, "HERMES_HOME": str(home)})
    for name, group in names.items():
        if name not in kept:
            set_peer(home / "profiles" / name, name, group)


if __name__ == "__main__":
    main()
