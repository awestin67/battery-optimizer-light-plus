# Battery Optimizer Light
# Copyright (C) 2026 @awestin67
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program.  If not, see <https://www.gnu.org/licenses/>.

import argparse
import json
import subprocess
import sys
import os
import shutil
import time
from collections import OrderedDict
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

def get_project_python() -> Path:
    """Tries to find the python executable in the local .venv"""
    project_root = Path(__file__).resolve().parent
    venv_path_win = project_root / ".venv" / "Scripts" / "python.exe"
    venv_path_nix = project_root / ".venv" / "bin" / "python"

    if venv_path_win.exists():
        return venv_path_win
    elif venv_path_nix.exists():
        return venv_path_nix
    return Path(sys.executable)

python_exe = get_project_python()

# Förhindra att skriptet körs utanför den lokala virtuella miljön
if os.path.normcase(os.path.abspath(sys.executable)) != os.path.normcase(os.path.abspath(python_exe)):
    print("❌ Varning: Skriptet verkar köras utanför den virtuella miljön!")
    print(f"👉 Vänligen aktivera din .venv och kör skriptet igen (t.ex: '{python_exe} release.py')")
    sys.exit(1)

try:
    import requests
    # Kontrollera att det är rätt requests-bibliotek och inte en lokal mapp
    if not hasattr(requests, "post"):
        print("❌ FEL: Det finns en lokal mapp som heter 'requests' i projektet som skuggar biblioteket.")
        print("   Detta gör att Python laddar din mapp istället för 'requests'-paketet.")
        print("   👉 Lösning: Ta bort mapparna 'requests', 'Lib' och 'site-packages' från projektroten.")
        sys.exit(1)
except ImportError:
    sys.exit("❌ Modulen 'requests' saknas. Installera den med: pip install requests")

# Försök ladda .env om python-dotenv finns
try:
    from dotenv import load_dotenv
    load_dotenv(override=True)
except ImportError:
    pass

# --- INSTÄLLNINGAR ---
# Korrekt sökväg baserat på ditt domännamn
BASE_DIR = Path(__file__).resolve().parent
MANIFEST_PATH = BASE_DIR / "custom_components" / "battery_optimizer_light_plus" / "manifest.json"
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-4-hydrogen")

IGNORED_DIRS = {
    ".venv", "venv", "env", "__pycache__", ".git", ".pytest_cache",
    "requests", "Lib", "site-packages", "build", "dist", "htmlcov",
    "scripts",
}

def run_command(command, capture_output=False, exit_on_error=True):
    """Hjälpfunktion för att köra terminalkommandon enhetligt."""
    try:
        if capture_output:
            return subprocess.check_output(command, stderr=subprocess.DEVNULL, shell=False).decode('utf-8').strip()
        subprocess.run(command, check=True, shell=False)
        return ""
    except subprocess.CalledProcessError as e:
        if exit_on_error:
            cmd_str = ' '.join(command) if isinstance(command, list) else command
            print(f"❌ Fel vid kommando: {cmd_str}")
            sys.exit(1)
        raise e

def get_current_version(file_path: Path):
    try:
        with file_path.open("r", encoding="utf-8") as f:
            data = json.load(f)
            return data.get("version", "0.0.0")
    except FileNotFoundError:
        print(f"❌ Hittade inte filen: {file_path}")
        print("👉 Kontrollera att mappen 'custom_components/battery_optimizer_light_plus' finns.")
        sys.exit(1)
    except json.JSONDecodeError:
        print(f"❌ Filen {file_path} innehåller ogiltig JSON.")
        sys.exit(1)

def bump_version(version, part):
    major, minor, patch = map(int, version.split('.'))
    if part == "major":
        major += 1
        minor = 0
        patch = 0
    elif part == "minor":
        minor += 1
        patch = 0
    elif part == "patch":
        patch += 1
    return f"{major}.{minor}.{patch}"

def update_manifest(file_path: Path, new_version):
    with file_path.open("r", encoding="utf-8") as f:
        data = json.load(f)

    data["version"] = new_version

    with file_path.open("w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
        f.write("\n")

def check_for_updates():
    print("\n--- 🔍 KOLLAR EFTER UPPDATERINGAR (SSH) ---")
    try:
        print("Hämtar status från GitHub...")
        run_command(["git", "fetch", "origin"])

        incoming = run_command(
            ["git", "log", "HEAD..origin/HEAD", "--oneline"], capture_output=True, exit_on_error=False
        )

        if incoming:
            print("\n⚠️  GitHub har ändringar som du saknar lokalt (t.ex. en nyss mergad PR):")
            print(incoming)
            status = run_command(["git", "status", "--porcelain"], capture_output=True, exit_on_error=False)
            if not status.strip():
                if input("Vill du köra 'git pull' nu? (j/n, default: j): ").strip().lower() != "n":
                    run_command(["git", "pull"])
                    print("✅ Synkad med servern efter git pull.")
                    return
            print("❌ STOPP! Kör 'git pull' först och starta sedan om release.py.")
            sys.exit(1)
        print("✅ Synkad med servern.")

    except Exception:
        print("⚠️  Kunde inte nå GitHub. Fortsätter ändå...")

def check_branch():
    """Varnar om man inte står på main-branchen"""
    try:
        branch = run_command(["git", "rev-parse", "--abbrev-ref", "HEAD"], capture_output=True, exit_on_error=False)
        if branch != "main":
            print(f"⚠️  Du står på branch '{branch}'. Rekommenderat är 'main'.")
            confirm = input("Vill du fortsätta ändå? (j/n): ")
            if confirm.lower() != 'j':
                sys.exit(1)
    except Exception:
        pass

def run_tests(exit_on_error: bool = True) -> bool:
    print("\n--- 🧪 KÖR TESTER ---")
    try:
        test_dir = BASE_DIR / "tests"
        if not test_dir.exists() or not any(test_dir.iterdir()):
            print("⚠️  Inga tester hittades i 'tests/'. Hoppar över.")
            return True

        subprocess.run([
            "pytest",
            "-v",
            "--cov=custom_components.battery_optimizer_light_plus",
            "--cov-report=term",
            "--cov-report=html",
            str(test_dir)
        ], check=True, shell=False)
        print("✅ Alla tester godkända.")
        return True
    except FileNotFoundError:
        print("⚠️  Kunde inte hitta 'pytest'.")
        print("👉 Kör: pip install -r requirements.txt")
        if exit_on_error:
            sys.exit(1)
        return False
    except subprocess.CalledProcessError:
        print("\n❌ Testerna misslyckades! Åtgärda felen innan release/merge.")
        if exit_on_error:
            sys.exit(1)
        return False

def run_lint(exit_on_error: bool = True) -> bool:
    print("\n--- 🧹 KÖR LINT (Ruff) ---")
    try:
        # Kör ruff i BASE_DIR
        subprocess.run(["ruff", "check", "."], cwd=str(BASE_DIR), check=True, shell=False)
        print("✅ Linting godkänd.")
        return True
    except FileNotFoundError:
        print("⚠️  Kunde inte hitta 'ruff'. Installera det med 'pip install ruff' för att köra kodgranskning.")
        return True
    except subprocess.CalledProcessError:
        print("\n❌ Linting misslyckades! Åtgärda felen innan release/merge.")
        if exit_on_error:
            sys.exit(1)
        return False

def run_pip_audit(exit_on_error: bool = True) -> bool:
    print("\n--- 🔒 KÖR SÄKERHETSGRANSKNING (pip-audit) ---")
    try:
        subprocess.run(
            [sys.executable, "-m", "pip_audit", "--skip-editable"],
            cwd=str(BASE_DIR),
            check=True,
            shell=False,
        )
        print("✅ Säkerhetsgranskning godkänd (inga kända sårbarheter).")
        return True
    except FileNotFoundError:
        print("⚠️  Kunde inte hitta Python för att köra pip-audit.")
        if exit_on_error:
            sys.exit(1)
        return False
    except subprocess.CalledProcessError as e:
        print(f"\n❌ pip-audit returnerade ett fel (kod {e.returncode}).")
        print("   Kontrollera att pip-audit är installerat ('pip install pip-audit')")
        print("   och åtgärda eventuella säkerhetssårbarheter innan release/merge.")
        if exit_on_error:
            sys.exit(1)
        return False

def check_license_headers(exit_on_error: bool = True) -> bool:
    """Kontrollerar att alla python-filer har rätt licens-header."""
    print("\n--- 📄 KONTROLLERAR LICENS-HEADERS ---")

    short_header = "Copyright (C) 2026 @awestin67"
    # Del av den långa GPL-texten för verifiering
    long_header_part = "This program is free software: you can redistribute it"

    missing_short = []
    missing_long = []

    for file_path in BASE_DIR.rglob("*.py"):
        # Ignorera mappar i IGNORED_DIRS och lokala live-testfiler
        if any(part in IGNORED_DIRS for part in file_path.parts) or file_path.name.endswith("_live.py"):
            continue

        rel_path = file_path.relative_to(BASE_DIR)
        try:
            content = file_path.read_text(encoding="utf-8")

            # 1. Alla filer ska ha Copyright-raden
            if short_header not in content:
                missing_short.append(str(rel_path))
                continue

            # 2. Filer under custom_components ska ha lång header
            if "custom_components" in file_path.parts:
                if long_header_part not in content:
                    missing_long.append(str(rel_path))

        except Exception as e:
            print(f"⚠️  Kunde inte läsa {file_path}: {e}")

    failed = False
    if missing_short:
        print("❌ Följande filer saknar Copyright-header:")
        for f in missing_short:
            print(f"   - {f}")
        failed = True

    if missing_long:
        print("❌ Följande filer under custom_components saknar fullständig GPL-licenstext:")
        for f in missing_long:
            print(f"   - {f}")
        failed = True

    if failed:
        if exit_on_error:
            sys.exit(1)
        return False

    print("✅ Alla Python-filer har korrekt licens-header.")
    return True

def check_inverter_contracts(
    pull: bool = False,
    skip_github: bool = False,
    strict: bool = False,
    exit_on_error: bool = True,
) -> bool:
    """Kontrollerar kontrakt och kompatibilitet för alla externa växelriktare."""
    print("\n--- 🔌 KONTROLLERAR VÄXELRIKTAR-KONTRAKT ---")
    script_path = BASE_DIR / "scripts" / "check_inverters.py"
    if not script_path.exists():
        print("⚠️  scripts/check_inverters.py saknas. Hoppar över.")
        return True

    cmd = [str(python_exe), str(script_path)]
    if pull:
        cmd.append("--pull")
    if skip_github:
        cmd.append("--skip-github")
    if strict:
        cmd.append("--strict")

    try:
        subprocess.run(cmd, cwd=str(BASE_DIR), check=True, shell=False)
        print("✅ Alla växelriktarkontrakt godkända!")
        return True
    except subprocess.CalledProcessError:
        print("\n❌ Kontraktsvalidering mot externa växelriktare misslyckades!")
        if not exit_on_error:
            return False
        choice = input("   Vill du avbryta för att åtgärda felen? (j/n, default: j): ").lower()
        if choice != "n":
            sys.exit(1)
        return False

def get_inverter_compatibility_notes(fetch_github: bool = True) -> str:
    """Hämtar markdown-tabell för verifierade växelriktare."""
    script_path = BASE_DIR / "scripts" / "check_inverters.py"
    if not script_path.exists():
        return ""
    try:
        scripts_dir = str((BASE_DIR / "scripts").resolve())
        sys_path_added = False
        if scripts_dir not in sys.path:
            sys.path.insert(0, scripts_dir)
            sys_path_added = True
        try:
            from check_inverters import get_inverter_compatibility_markdown
            return get_inverter_compatibility_markdown(fetch_github=fetch_github)
        finally:
            if sys_path_added and scripts_dir in sys.path:
                sys.path.remove(scripts_dir)
    except Exception as e:
        print(f"⚠️ Kunde inte generera växelriktartabell för release: {e}")
        return ""

def sort_manifest_keys(file_path: Path, check_only: bool = False) -> bool:
    """Sorterar (eller kontrollerar) nycklar i manifest.json enligt Hassfest-krav: domain, name, sedan alfabetiskt."""
    header = f"KONTROLLERAR SORTERING I {file_path.name}" if check_only else f"FIXAR SORTERING I {file_path.name}"
    print(f"\n--- 🔧 {header} ---")
    try:
        with file_path.open("r", encoding="utf-8") as f:
            data = json.load(f)

        original_keys = list(data.keys())

        # Spara undan domain och name
        domain = data.pop("domain", None)
        name = data.pop("name", None)

        # Skapa en ny OrderedDict
        new_data = OrderedDict()
        if domain:
            new_data["domain"] = domain
        if name:
            new_data["name"] = name

        # Lägg till resten sorterat
        for key in sorted(data.keys()):
            new_data[key] = data[key]

        expected_keys = list(new_data.keys())
        if check_only:
            if original_keys == expected_keys:
                print("✅ Manifest är sorterat korrekt.")
                return True
            print("❌ Nycklarna i manifest.json är inte sorterade enligt Hassfest (domain, name, sedan alfabetiskt).")
            return False

        with file_path.open("w", encoding="utf-8") as f:
            json.dump(new_data, f, indent=2, ensure_ascii=False)
            f.write("\n")  # Lägg till nyrad på slutet

        print("✅ Manifest sorterat korrekt.")
        return True
    except Exception as e:
        print(f"⚠️  Kunde inte hantera manifest: {e}")
        return False

def run_hassfest_local(exit_on_error: bool = True) -> bool:
    """Försöker köra hassfest via Docker om det finns tillgängligt."""
    print("\n--- 🏠 KÖR HASSFEST (Docker) ---")

    if not shutil.which("docker"):
        print("⚠️  Docker hittades inte i PATH. Hoppar över lokal Hassfest-validering.")
        print("   (Installera Docker Desktop för att köra detta lokalt)")
        return True

    # Kolla om Docker daemon faktiskt svarar (är igång)
    try:
        run_command(["docker", "info"], capture_output=True, exit_on_error=False)
    except Exception:
        print("⚠️  Docker är installerat men verkar inte vara igång (Starta Docker Desktop!).")
        print("   Hoppar över lokal Hassfest-validering.")
        return True

    try:
        cmd = [
            "docker", "run", "--rm", "-v", f"{BASE_DIR}:/github/workspace",
            "ghcr.io/home-assistant/hassfest:latest"
        ]
        run_command(cmd, exit_on_error=False)
        print("✅ Hassfest (Local) godkänd!")
        return True
    except subprocess.CalledProcessError:
        print("\n❌ Hassfest (eller Docker) returnerade ett fel.")
        if not exit_on_error:
            return False
        print("   Om Docker inte är igång kan du ignorera detta (GitHub Actions kör kollen sen).")
        if input("   Vill du fortsätta ändå? (j/n): ").lower() != 'j':
            sys.exit(1)
        return False

def run_hacs_validation_local(exit_on_error: bool = True) -> bool:
    """Validerar specifika HACS-krav lokalt (filer och manifest-data)."""
    print("\n--- 📦 HACS VALIDERING (Lokal) ---")

    # 1. Krav på informationsfil
    readme = BASE_DIR / "README.md"
    info = BASE_DIR / "info.md"

    if not readme.exists() and not info.exists():
        print("❌ HACS kräver att antingen 'README.md' eller 'info.md' finns i roten.")
        if exit_on_error:
            sys.exit(1)
        return False

    # 2. hacs.json (Valfritt men måste vara giltigt om det finns)
    hacs_path = BASE_DIR / "hacs.json"
    if hacs_path.exists():
        try:
            with hacs_path.open("r", encoding="utf-8") as f:
                json.load(f)
            print("✅ hacs.json är giltig.")
        except json.JSONDecodeError:
            print("❌ hacs.json innehåller ogiltig JSON.")
            if exit_on_error:
                sys.exit(1)
            return False

    # 3. Manifest-koll för länkar (HACS rekommendationer/krav)
    try:
        with MANIFEST_PATH.open("r", encoding="utf-8") as f:
            data = json.load(f)

        missing_keys = [k for k in ["documentation", "issue_tracker"] if k not in data]
        if missing_keys:
            print(f"⚠️  Manifest saknar fält som HACS rekommenderar: {', '.join(missing_keys)}")
        else:
            print("✅ Manifest innehåller dokumentationslänkar.")

    except Exception as e:
        print(f"⚠️  Kunde inte läsa manifest för HACS-koll: {e}")
        return False

    return True

def check_images():
    """Kollar att bilder finns för HA UI."""
    print("\n--- 🖼️  KOLLAR BILDER ---")
    comp_dir = BASE_DIR / "custom_components" / "battery_optimizer_light_plus"
    brand_dir = comp_dir / "brand"

    # Skapa brand-mappen om den saknas
    brand_dir.mkdir(exist_ok=True)

    logo_path = brand_dir / "logo.png"
    icon_path = brand_dir / "icon.png"
    icon_2x_path = brand_dir / "icon@2x.png"

    if icon_path.exists() and icon_path.stat().st_size > 0:
        print(f"✅ brand/icon.png finns ({icon_path.stat().st_size // 1024} KB).")
    else:
        print("⚠️  brand/icon.png saknas eller är tom.")

    if icon_2x_path.exists() and icon_2x_path.stat().st_size > 0:
        print(f"✅ brand/icon@2x.png finns ({icon_2x_path.stat().st_size // 1024} KB).")
    else:
        print("⚠️  brand/icon@2x.png saknas eller är tom.")

    if logo_path.exists() and logo_path.stat().st_size > 0:
        print(f"✅ brand/logo.png finns ({logo_path.stat().st_size // 1024} KB).")
    else:
        print("⚠️  brand/logo.png saknas eller är tom.")

def get_github_repo_slug():
    """Hämtar 'user/repo' från git config."""
    try:
        remote_url = run_command(
            ["git", "config", "--get", "remote.origin.url"], capture_output=True, exit_on_error=False
        )
        if "github.com" in remote_url:
            slug = remote_url.split("github.com")[-1].replace(":", "/").lstrip("/")
            if slug.endswith(".git"):
                slug = slug[:-4]
            return slug
    except Exception:
        pass
    return None

def check_github_metadata(repo_slug, token):
    """Kontrollerar och uppdaterar GitHub-metadata (Beskrivning & Ämnen)."""
    if not repo_slug:
        return

    print("\n--- 🏷️  GITHUB METADATA ---")

    if not token:
        print("⚠️  Ingen GITHUB_TOKEN hittad. Hoppar över automatisk kontroll av metadata.")
        print("   👉 Du måste manuellt ange Beskrivning och Topics på GitHub för att HACS-valideringen ska passera.")
        return

    headers = {
        "Authorization": f"token {token}",
        "Accept": "application/vnd.github.v3+json"
    }
    url = f"https://api.github.com/repos/{repo_slug}"

    try:
        resp = requests.get(url, headers=headers, timeout=10)
        if resp.status_code != 200:
            print(f"⚠️  Kunde inte hämta metadata: {resp.status_code}")
            return

        data = resp.json()
        description = data.get("description")
        topics = data.get("topics", [])

        needs_update = False
        new_description = description
        new_topics = topics

        if not description:
            print("❌ Repository saknar beskrivning (Krävs av HACS).")
            new_description = input("Ange beskrivning: ").strip()
            if new_description:
                needs_update = True

        if not topics:
            print("❌ Repository saknar ämnen/topics (Krävs av HACS).")
            print("Förslag: home-assistant, integration, hacs, sonnen, battery")
            topics_str = input("Ange topics (komma-separerad): ").strip()
            if topics_str:
                new_topics = [t.strip() for t in topics_str.split(",") if t.strip()]
                needs_update = True

        if needs_update:
            print("Uppdaterar GitHub...")
            patch_data = {}
            if new_description:
                patch_data["description"] = new_description
            if new_topics:
                patch_data["topics"] = new_topics

            p_resp = requests.patch(url, json=patch_data, headers=headers, timeout=10)
            if p_resp.status_code == 200:
                print("✅ GitHub-metadata uppdaterad!")
            else:
                print(f"❌ Misslyckades uppdatera: {p_resp.status_code}")
        else:
            print("✅ Metadata OK.")

    except Exception as e:
        print(f"⚠️  Fel vid metadatakontroll: {e}")

def call_gemini_with_retry(prompt: str, api_key: str, max_retries: int = 3) -> str | None:
    """Anropar Google Gemini API med retry-logik, utökad timeout och tydlig felutskrift."""
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent?key={api_key}"
    headers = {"Content-Type": "application/json"}
    payload = {"contents": [{"parts": [{"text": prompt}]}]}

    for attempt in range(1, max_retries + 1):
        try:
            resp = requests.post(url, json=payload, headers=headers, timeout=(10, 45))
            if resp.status_code == 200:
                data = resp.json()
                candidates = data.get("candidates", [])
                if not candidates:
                    reason = data.get("promptFeedback", {}).get("blockReason", "okänd")
                    print(f"⚠️ Gemini returnerade inget svar (blockReason: {reason})")
                    return None
                parts = candidates[0].get("content", {}).get("parts", [])
                if parts:
                    text = parts[0].get("text", "").strip()
                    if text:
                        print("✅ AI-förslag skapat!")
                        return text
                return None
            elif resp.status_code in (429, 500, 502, 503, 504):
                print(
                    f"⚠️ Gemini API svarade {resp.status_code} "
                    f"(försök {attempt}/{max_retries}): {resp.text[:200]}"
                )
                if attempt < max_retries:
                    wait_s = 2 * attempt
                    print(f"⏳ Försöker igen om {wait_s}s...")
                    time.sleep(wait_s)
            else:
                print(f"❌ Gemini API fel: {resp.status_code} - {resp.text}")
                return None
        except (requests.exceptions.Timeout, requests.exceptions.ConnectionError) as te:
            if attempt < max_retries:
                wait_s = 2 * attempt
                print(
                    f"⚠️ Gemini API {type(te).__name__} (försök {attempt}/{max_retries}), "
                    f"försöker igen om {wait_s}s... ({te})"
                )
                time.sleep(wait_s)
            else:
                print(f"❌ Fel vid anrop till Gemini efter {max_retries} försök: {te}")
                return None
        except Exception as e:
            print(f"❌ Fel vid anrop till Gemini: {e}")
            return None

    return None

def create_github_release(version, repo_slug=None, diff_uncommitted=""):
    print("\n--- 🚀 SKAPA GITHUB RELEASE ---")

    # Hitta repo-namn från git config
    repo_part = repo_slug
    if not repo_part:
        repo_part = get_github_repo_slug()

    token = os.getenv("GITHUB_TOKEN")
    if not token:
        print("\n⚠️  Ingen GITHUB_TOKEN hittad.")
        print("   (GitHub kräver token för att skapa releaser via API, även för publika repon)")
        print("   (Tips: Lägg GITHUB_TOKEN i .env och kör 'pip install python-dotenv')")

        url = f"https://github.com/{repo_part}/releases/new?tag=v{version}" if repo_part else f"https://github.com/awestin67/battery-optimizer-light-plus/releases/new?tag=v{version}"
        print(f"👉 Skapa release manuellt här: {url}")
        return

    if not repo_part:
        print("⚠️  Kunde inte identifiera GitHub-repo (ingen github.com i remote).")
        return

    if input("Vill du skapa en GitHub Release nu? (j/n): ").lower() != 'j':
        print(f"👉 Du kan skapa releasen manuellt här: https://github.com/{repo_part}/releases/new?tag=v{version}")
        return

    # Försök hämta commits sedan förra taggen
    commits = ""
    try:
        tags_str = run_command(["git", "tag", "--sort=-creatordate"], capture_output=True, exit_on_error=False)
        tags = tags_str.splitlines() if tags_str else []

        if len(tags) >= 2:
            prev_tag = tags[1]
            commits_out = run_command(
                ["git", "log", f"{prev_tag}..HEAD", "--pretty=format:- %s"],
                capture_output=True,
                exit_on_error=False,
            )
        else:
            # Om det inte finns någon tidigare tagg, ta de 20 senaste commitarna
            commits_out = run_command(
                ["git", "log", "-n", "20", "--pretty=format:- %s"],
                capture_output=True,
                exit_on_error=False,
            )

        # Filtrera bort release-commiten
        lines = [
            line for line in commits_out.splitlines()
            if f"Release {version}" not in line and f"Release v{version}" not in line
        ]
        commits = "\n".join(lines)
    except Exception:
        pass

    diff = ""
    if diff_uncommitted:
        # Trunkera diffen till max 20 000 tecken ifall den skulle bli gigantisk
        if len(diff_uncommitted) > 20000:
            diff = diff_uncommitted[:20000] + "\n... [diff trunkerad]"
        else:
            diff = diff_uncommitted

    suggested_notes = ""
    api_key = os.getenv("GEMINI_API_KEY")

    if api_key and (commits or diff):
        print("\n🤖 Ber Gemini AI att summera release notes...")
        prompt = "Skapa kortfattade och sakliga release notes på engelska.\n"
        prompt += "Inkludera inte versionsnummer eller onödig introduktionstext.\n"
        prompt += "Kategorisera ändringarna med emojis (t.ex. 🚀 Features, 🐛 Fixes, 🔧 Refactoring).\n\n"

        if commits:
            prompt += f"Här är commit-historiken:\n{commits}\n\n"

        if diff:
            prompt += f"Här är osparade kodändringar (diff):\n{diff}\n\n"

        ai_text = call_gemini_with_retry(prompt, api_key)
        if ai_text:
            suggested_notes = ai_text

    # Fallback om vi inte har AI eller det misslyckades
    if not suggested_notes and commits:
        suggested_notes = commits

    compat_table = get_inverter_compatibility_notes()
    if compat_table:
        if suggested_notes:
            suggested_notes = f"{suggested_notes}\n\n{compat_table}".strip()
        else:
            suggested_notes = compat_table

    if suggested_notes:
        print("\n📝 Föreslagna release notes:")
        print("-" * 40)
        print(suggested_notes)
        print("-" * 40)
        print("Tryck ENTER för att använda dessa, eller skriv egna nedan.")
        print("(Avsluta inmatningen genom att trycka ENTER på en tom rad)")
    else:
        print("Skriv in release notes.")
        print("(Avsluta inmatningen genom att trycka ENTER på en tom rad)")

    notes = ""
    lines = []
    first_line = True
    try:
        while True:
            line = input("> ")
            if first_line and not line and suggested_notes:
                notes = suggested_notes
                break

            if not line:
                break
            lines.append(line)
            first_line = False
    except KeyboardInterrupt:
        print("\n⚠️  Avbröt inmatning. Hoppar över GitHub Release.")
        return

    if lines:
        notes = "\n".join(lines).strip()

    if not notes:
        notes = f"Release v{version}"

    if compat_table and compat_table not in notes:
        notes = f"{notes}\n\n{compat_table}".strip()

    # Fråga om det är en pre-release
    is_prerelease_input = input("Är detta en pre-release? (j/n, default: n): ").lower()
    is_prerelease = is_prerelease_input == 'j'

    release_type = "Pre-release" if is_prerelease else "Full release"
    print(f"🚀 Skapar GitHub {release_type} på {repo_part}...")

    url = f"https://api.github.com/repos/{repo_part}/releases"
    payload = {
        "tag_name": f"v{version}",
        "name": f"v{version}",
        "body": notes,
        "draft": False,
        "prerelease": is_prerelease
    }
    headers = {
        "Authorization": f"token {token}",
        "Accept": "application/vnd.github.v3+json"
    }

    try:
        resp = requests.post(url, json=payload, headers=headers, timeout=10)
        if resp.status_code == 201:
            print(f"✅ Release v{version} skapad på GitHub!")
            print(f"🔗 Länk: {resp.json().get('html_url')}")
        else:
            print(f"❌ Misslyckades skapa release: {resp.status_code}")
            print(resp.text)
    except Exception as e:
        print(f"❌ Fel vid API-anrop: {e}")

def list_open_pull_requests(repo_slug: str | None, token: str | None) -> list[dict] | None:
    """Hämtar öppna Pull Requests från GitHub API. Returnerar None om anropet misslyckas."""
    if not repo_slug:
        return None

    headers = {"Accept": "application/vnd.github.v3+json"}
    if token:
        headers["Authorization"] = f"token {token}"

    url = f"https://api.github.com/repos/{repo_slug}/pulls?state=open&per_page=20"
    try:
        resp = requests.get(url, headers=headers, timeout=10)
        if resp.status_code == 200:
            return resp.json()
        print(f"⚠️  Kunde inte hämta öppna PR:ar från GitHub (HTTP {resp.status_code}).")
    except Exception as e:
        print(f"⚠️  Kunde inte nå GitHub för att lista PR:ar: {e}")
    return None


def validate_pr(pr_number: str | None = None):
    """Hämtar (valfritt) en Pull Request och kör alla kontroller utan att committa, tagga eller pusha."""
    print("\n--- 🔎 VALIDERA PULL REQUEST (Read-only) ---")

    if pr_number is None:
        repo_slug = get_github_repo_slug()
        open_prs = list_open_pull_requests(repo_slug, os.getenv("GITHUB_TOKEN"))

        if open_prs:
            print("\n📋 Öppna Pull Requests på GitHub:")
            for pr in open_prs:
                num = pr.get("number")
                title = pr.get("title", "(utan titel)")
                author = (pr.get("user") or {}).get("login", "okänd")
                draft_tag = " [DRAFT]" if pr.get("draft") else ""
                print(f"   #{num} - {title} (av @{author}){draft_tag}")
            print()

            if len(open_prs) == 1:
                only_num = str(open_prs[0]["number"])
                pr_input = input(
                    f"Tryck ENTER för att välja #{only_num}, skriv ett annat PR-nummer, "
                    "eller skriv 'lokal' för nuvarande branch: "
                ).strip()
                if not pr_input:
                    pr_number = only_num
                elif pr_input.lower() == "lokal":
                    pr_number = None
                else:
                    pr_number = pr_input.lstrip("#")
            else:
                pr_input = input(
                    "Ange PR-nummer från listan ovan "
                    "(eller tryck ENTER för att validera nuvarande branch): "
                ).strip()
                pr_number = pr_input.lstrip("#") if pr_input else None
        else:
            if open_prs is not None:
                print("ℹ️  Inga öppna Pull Requests hittades på GitHub.")
            pr_input = input(
                "Ange PR-nummer från GitHub för att checka ut "
                "(eller tryck ENTER för att validera nuvarande branch): "
            ).strip()
            pr_number = pr_input.lstrip("#") if pr_input else None
    else:
        pr_number = pr_number.lstrip("#").strip() or None

    original_branch = None
    pr_branch = None

    try:
        original_branch = run_command(
            ["git", "rev-parse", "--abbrev-ref", "HEAD"],
            capture_output=True,
            exit_on_error=False,
        )
    except Exception:
        original_branch = None

    if pr_number:
        if not pr_number.isdigit():
            print(f"❌ Ogiltigt PR-nummer: '{pr_number}'. Ange endast siffror (t.ex. 12).")
            sys.exit(1)

        status = run_command(["git", "status", "--porcelain"], capture_output=True, exit_on_error=False)
        if status.strip():
            print("❌ Du har osparade lokala ändringar. Committa eller kör 'git stash' innan du checkar ut en PR.")
            sys.exit(1)

        pr_branch = f"pr-{pr_number}"
        print(f"📥 Hämtar PR #{pr_number} från GitHub...")
        run_command(["git", "fetch", "origin", f"pull/{pr_number}/head"])
        run_command(["git", "checkout", "-B", pr_branch, "FETCH_HEAD"])
        print(f"✅ Utcheckad på lokal branch '{pr_branch}'.")

    # Försök uppdatera origin/main för korrekt diff-jämförelse
    try:
        run_command(["git", "fetch", "origin", "main"], capture_output=True, exit_on_error=False)
    except Exception:
        pass

    # Visa översikt av PR-ändringarna mot origin/main
    print("\n--- 📄 ÄNDRINGAR I PR (jämfört med origin/main) ---")
    try:
        commits_out = run_command(
            ["git", "log", "origin/main..HEAD", "--oneline"],
            capture_output=True,
            exit_on_error=False,
        )
        if commits_out:
            print("Commits:")
            print(commits_out)

        diff_stat = run_command(
            ["git", "diff", "--stat", "origin/main...HEAD"],
            capture_output=True,
            exit_on_error=False,
        )
        if diff_stat:
            print("\nÄndrade filer:")
            print(diff_stat)

        changed_files_raw = run_command(
            ["git", "diff", "--name-only", "origin/main...HEAD"],
            capture_output=True,
            exit_on_error=False,
        )
        changed_files = changed_files_raw.splitlines() if changed_files_raw else []
    except Exception:
        changed_files = []

    # Säkerhets- och PR-specifika varningar
    sensitive_files = [
        f for f in changed_files
        if f.startswith(".github/workflows/") or f in ("release.py", "pyproject.toml")
    ]
    if sensitive_files:
        print("\n⚠️  OBS! PR:en ändrar känsliga bygg-/workflow-filer:")
        for sf in sensitive_files:
            print(f"   - {sf}")
        print("   Granska dessa noggrant på GitHub innan du kör kod lokalt eller godkänner CI!")

    # Kolla om PR:en har bumpat version i manifest.json
    try:
        main_manifest_raw = run_command(
            ["git", "show", "origin/main:custom_components/battery_optimizer_light_plus/manifest.json"],
            capture_output=True,
            exit_on_error=False,
        )
        main_ver = json.loads(main_manifest_raw).get("version")
        pr_ver = get_current_version(MANIFEST_PATH)
        if main_ver and pr_ver != main_ver:
            print(
                f"\n⚠️  OBS! PR:en har ändrat version i manifest.json ({main_ver} -> {pr_ver}). "
                "Normalt bör version endast bumpas av release.py efter merge."
            )
    except Exception:
        pass

    if pr_number:
        proceed = input("\nVill du köra alla lokala tester och kontroller på denna PR? (j/n, default: j): ").strip()
        if proceed.lower() == "n":
            print("Avbryter körning av tester.")
            _cleanup_pr_branch(original_branch, pr_branch)
            return

    # Kör alla kontroller i read-only-läge och samla resultatet
    results = [
        ("Tester (pytest)", run_tests(exit_on_error=False)),
        ("Linting (ruff)", run_lint(exit_on_error=False)),
        ("Säkerhet (pip-audit)", run_pip_audit(exit_on_error=False)),
        ("Licens-headers", check_license_headers(exit_on_error=False)),
        (
            "Växelriktarkontrakt",
            check_inverter_contracts(pull=False, skip_github=False, exit_on_error=False),
        ),
        ("Manifest-sortering", sort_manifest_keys(MANIFEST_PATH, check_only=True)),
        ("Hassfest (Docker)", run_hassfest_local(exit_on_error=False)),
        ("HACS-validering", run_hacs_validation_local(exit_on_error=False)),
    ]
    check_images()

    print("\n" + "=" * 45)
    print("📋 SAMMANFATTNING AV PR-VALIDERING")
    print("=" * 45)
    all_passed = True
    for label, passed in results:
        icon = "✅" if passed else "❌"
        print(f"  {icon} {label}")
        if not passed:
            all_passed = False
    print("=" * 45)

    if all_passed:
        print("🎉 Alla kontroller godkända! PR:en ser redo ut att godkännas och mergas på GitHub.")
    else:
        print("⚠️  En eller flera kontroller misslyckades. Se detaljerna ovan innan du godkänner PR:en.")

    _cleanup_pr_branch(original_branch, pr_branch)

    if not all_passed:
        sys.exit(1)


def _cleanup_pr_branch(original_branch: str | None, pr_branch: str | None):
    """Erbjuder att byta tillbaka till ursprunglig branch och städa bort temporär PR-branch."""
    if not pr_branch or not original_branch or original_branch == pr_branch:
        return

    back = input(f"\nVill du byta tillbaka till '{original_branch}' nu? (j/n, default: j): ").strip().lower()
    if back != "n":
        run_command(["git", "checkout", original_branch])
        print(f"✅ Tillbaka på '{original_branch}'.")
        delete_pr = input(
            f"Vill du ta bort den lokala test-branchen '{pr_branch}'? (j/n, default: n): "
        ).strip().lower()
        if delete_pr == "j":
            run_command(["git", "branch", "-D", pr_branch])
            print(f"🗑️  Tog bort lokal branch '{pr_branch}'.")


def parse_args():
    parser = argparse.ArgumentParser(description="Release- och PR-valideringsverktyg för Battery Optimizer Light.")
    parser.add_argument(
        "--pr",
        nargs="?",
        const="",
        default=None,
        metavar="NUMMER",
        help="Validera en Pull Request utan att committa/pusha (ange PR-nummer eller utelämna för nuvarande branch).",
    )
    return parser.parse_args()


def main():
    args = parse_args()
    if args.pr is not None:
        validate_pr(pr_number=args.pr if args.pr else None)
        return

    print("\nVad vill du göra?")
    print("1. Gör endast en lokal git commit (Kör tester och linting först)")
    print("2. Gör en full release (Bumpar manifest, committar, pushar och taggar)")
    print("3. Validera / granska en Pull Request (Kör alla kontroller utan commit/push)")
    print("4. Avbryt")
    action_choice = input("Val (1/2/3/4): ").strip()

    if action_choice == '4':
        print("Avbryter.")
        return
    elif action_choice == '3':
        validate_pr()
        return
    elif action_choice not in ('1', '2'):
        print("Ogiltigt val. Avbryter.")
        return

    # 1. Säkerhetskollar
    if action_choice == '2':
        check_branch()
    repo_slug = get_github_repo_slug()

    # Testerna körs ALLTID först. Om de misslyckas avbryts skriptet direkt
    # via sys.exit(1) och ingen commit kommer att skapas!
    run_tests()
    run_lint()
    run_pip_audit()
    check_license_headers()
    skip_gh = (action_choice == '1')
    check_inverter_contracts(pull=True, skip_github=skip_gh)
    sort_manifest_keys(MANIFEST_PATH)
    run_hassfest_local()

    current_ver = get_current_version(MANIFEST_PATH)
    new_ver = current_ver

    if action_choice == '2':
        run_hacs_validation_local()
        check_images()
        check_for_updates()
        check_github_metadata(repo_slug, os.getenv("GITHUB_TOKEN"))

        print(f"\n🔹 Nuvarande HA-version: {current_ver}")
        print("\nVilken typ av uppdatering?")
        print("1. Patch (Bugfix) -> x.x.+1")
        print("2. Minor (Feature) -> x.+1.0")
        print("3. Major (Breaking) -> +1.0.0")
        choice = input("Val: ")

        type_map = {"1": "patch", "2": "minor", "3": "major"}
        if choice not in type_map:
            print("❌ Ogiltigt val. Avbryter.")
            return

        new_ver = bump_version(current_ver, type_map[choice])
        print(f"➡️  Ny version blir: {new_ver}")

    # Lägg till alla filer (även nya) i git innan diffen skapas så AI:n ser allt
    run_command(["git", "add", "."])

    # Hämta osparade ändringar (diff) INNAN vi committar dem
    try:
        uncommitted_diff = run_command(["git", "diff", "HEAD"], capture_output=True, exit_on_error=False)
    except Exception:
        uncommitted_diff = ""

    if action_choice == '1' and not uncommitted_diff.strip():
        print("\nℹ️  Inga nya osparade ändringar att committa – allt är redan sparat i en lokal commit!")
        print("👉 Kör 'python release.py' och välj alternativ 2 (Full Release) om du vill publicera till GitHub.")
        return

    # Vid Full Release (val 2): inkludera både opushade lokala commits och osparade ändringar.
    # Om en PR nyss mergats på GitHub och hämtats med 'git pull' är origin/HEAD == HEAD;
    # fall då tillbaka till diffen mot senaste tagg så att AI:n fortfarande ser PR-ändringarna.
    release_diff = uncommitted_diff
    if action_choice == '2':
        try:
            full_diff = run_command(["git", "diff", "origin/HEAD"], capture_output=True, exit_on_error=False)
            if full_diff.strip():
                release_diff = full_diff
            elif not release_diff.strip():
                tags_str = run_command(
                    ["git", "tag", "--sort=-creatordate"],
                    capture_output=True,
                    exit_on_error=False,
                )
                tags = tags_str.splitlines() if tags_str else []
                if tags:
                    tag_diff = run_command(
                        ["git", "diff", f"{tags[0]}..HEAD"],
                        capture_output=True,
                        exit_on_error=False,
                    )
                    if tag_diff.strip():
                        release_diff = tag_diff
        except Exception:
            pass

    api_key = os.getenv("GEMINI_API_KEY")
    suggested_commit_msg = f"Release {new_ver}" if action_choice == '2' else "Update"

    if api_key and release_diff:
        print("\n🤖 Ber Gemini AI att generera ett commit-meddelande baserat på dina ändringar...")
        prompt = (
            "Generate a concise, professional git commit message in English for the following diff. "
            "Do NOT wrap it in quotes or markdown blocks. Just return the raw text.\n\n"
            "Diff:\n"
        )
        diff_trunc = release_diff[:20000] if len(release_diff) > 20000 else release_diff
        prompt += diff_trunc

        ai_text = call_gemini_with_retry(prompt, api_key)
        if ai_text:
            cleaned_text = ai_text.strip().strip("`")
            if cleaned_text.startswith("text\n"):
                cleaned_text = cleaned_text[5:]
            elif cleaned_text.startswith("plaintext\n"):
                cleaned_text = cleaned_text[10:]

            if action_choice == '2':
                suggested_commit_msg = f"Release {new_ver} - {cleaned_text.strip()}"
            else:
                suggested_commit_msg = cleaned_text.strip()

    print("\n📝 Föreslaget commit-meddelande:")
    print("-" * 40)
    print(suggested_commit_msg)
    print("-" * 40)
    print("Tryck ENTER för att använda detta, skriv ett eget, eller skriv 'avbryt' för att avbryta.")

    user_msg = input("> ").strip()
    if user_msg.lower() == 'avbryt':
        print("Avbryter. (Filer har indexerats av git add, men ingen commit har skapats).")
        return

    final_commit_msg = user_msg if user_msg else suggested_commit_msg

    if action_choice == '1':
        print("\n--- 💾 SPARAR LOKAL COMMIT ---")
        run_command(["git", "commit", "-m", final_commit_msg])
        print("✅ Ändringarna sparades lokalt. Du kan fortsätta jobba.")
        return

    # Fortsätt med Full Release (action_choice == 2)
    update_manifest(MANIFEST_PATH, new_ver)
    print(f"\n✅ {MANIFEST_PATH} uppdaterad.")

    print("\n--- 💾 SPARAR TILL GITHUB ---")

    # VIKTIGT: Lägg till alla ändringar (inklusive om du ändrade länken manuellt nyss)
    run_command(["git", "add", "."])

    run_command(["git", "commit", "-m", final_commit_msg])

    # Skapa tagg för HACS
    tag_name = f"v{new_ver}"
    print(f"🏷️  Skapar tagg: {tag_name}")
    run_command(["git", "tag", tag_name])

    print("☁️  Pushar commit och taggar...")
    run_command(["git", "push"])
    run_command(["git", "push", "--tags"])

    create_github_release(new_ver, repo_slug, release_diff)

    print(f"\n✨ KLART! Version {new_ver} är publicerad.")

if __name__ == "__main__":
    main()
