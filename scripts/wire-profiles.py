#!/usr/bin/env python3
"""Create, group, configure and wire the magnus919 Hermes profiles.

Usage: python3 wire_hermes_profiles.py [--repo ~/hermes-profiles]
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

# (provider, model), cheapest first. The third hop is FreeLLMAPI.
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
    if dst.is_symlink():
        sys.exit(f"{dst} is a symlink. Remove the link (rm, no trailing slash) and re-run.")
    if not dst.exists():
        subprocess.run(["hermes", "profile", "create", name, "--clone-from", "default"], check=True)
    for item in ("SOUL.md", "profile.yaml"):
        symlink(src / item, dst / item)
    (dst / "skills").mkdir(exist_ok=True)
    for skill in (src / "skills").iterdir():
        symlink(skill.resolve(), dst / "skills" / skill.name)


def configure(profile_dir, name, tier):
    path = profile_dir / "config.yaml"
    cfg = (yaml.safe_load(path.read_text()) if path.exists() else None) or {}
    t = TIERS[tier]
    (provider, model), (fb_provider, fb_model) = t["chain"]
    cfg["model"] = {"provider": provider, "default": model}
    cfg["providers"] = {**(cfg.get("providers") or {}), **PROVIDERS}
    cfg["fallback_providers"] = [{"provider": fb_provider, "model": fb_model},
                                 {"provider": "freellmapi", "model": t["auto"]}]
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


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--repo", default="~/hermes-profiles")
    repo = Path(ap.parse_args().repo).expanduser().resolve()
    home = Path(os.environ.get("HERMES_HOME", "~/.hermes")).expanduser()
    if not repo.exists():
        subprocess.run(["git", "clone", "https://github.com/magnus919/hermes-profiles", str(repo)], check=True)

    names = {n: g for g, members in GROUPS.items() for n in members.split()}
    found = {p.name for p in (repo / "profiles").iterdir() if p.is_dir()}
    if found != set(names):
        sys.exit(f"Group list and repo differ: {sorted(found ^ set(names))}")

    (home / "profiles").mkdir(parents=True, exist_ok=True)
    for name, group in names.items():
        tier = TIER_EXCEPTIONS.get(name, GROUP_TIER[group])
        link_profile(repo, home, name)
        configure(home / "profiles" / name, name, tier)
        set_peer(home / "profiles" / name, name, group)
        print(f"{name:28} peer={group:10} tier={tier}")


if __name__ == "__main__":
    main()
