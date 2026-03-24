from __future__ import annotations

import re
import json
import os
import py_compile
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
import venv
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional, Tuple

from .project_builder import validate_manifest, _safe_relative_path


STRICT_EXPORT_VALIDATION = os.getenv("PHANES_EXPORT_STRICT", "1").lower() in {"1", "true", "yes"}
PYTHON_BOOT_TIMEOUT_SEC = int(os.getenv("PHANES_PYTHON_BOOT_TIMEOUT_SEC", "12"))
INSTALL_TIMEOUT_SEC = int(os.getenv("PHANES_EXPORT_INSTALL_TIMEOUT_SEC", "180"))
NODE_BUILD_TIMEOUT_SEC = int(os.getenv("PHANES_NODE_BUILD_TIMEOUT_SEC", "240"))

EXCLUDED_EXPORT_PARTS = {
    "node_modules",
    ".next",
    "dist",
    "build",
    ".venv",
    "venv",
    "__pycache__",
    ".pytest_cache",
}

@dataclass
class ExportValidationResult:
    ok: bool = True
    checks: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)

    def add_check(self, message: str) -> None:
        self.checks.append(message)

    def add_warning(self, message: str) -> None:
        self.warnings.append(message)

    def add_error(self, message: str) -> None:
        self.errors.append(message)
        self.ok = False

    def to_text(self) -> str:
        parts: List[str] = []
        parts.append(f"Overall result: {'PASS' if self.ok else 'FAIL'}")
        if self.checks:
            parts.append("Checks:")
            parts.extend(f"- {item}" for item in self.checks)
        if self.warnings:
            parts.append("Warnings:")
            parts.extend(f"- {item}" for item in self.warnings)
        if self.errors:
            parts.append("Errors:")
            parts.extend(f"- {item}" for item in self.errors)
        return "\n".join(parts).strip()

    def to_json(self) -> dict:
        return {
            "ok": self.ok,
            "checks": self.checks,
            "warnings": self.warnings,
            "errors": self.errors,
        }


class ExportValidationError(ValueError):
    def __init__(self, result: ExportValidationResult):
        self.result = result
        super().__init__(result.to_text())


def stage_project_from_manifest(manifest: dict, run_payload: dict | None = None) -> Path:
    manifest = validate_manifest(manifest)

    temp_dir = Path(tempfile.mkdtemp(prefix="phanes_export_"))
    project_root = temp_dir / manifest["project_name"]
    project_root.mkdir(parents=True, exist_ok=True)

    for file_info in manifest["files"]:
        rel_path = _safe_relative_path(file_info["path"])
        target = project_root / rel_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(file_info["content"], encoding="utf-8")

    readme_path = project_root / "README.md"
    if not readme_path.exists():
        readme_lines = [f"# {manifest['project_name']}", ""]
        if manifest.get("summary"):
            readme_lines.append(manifest["summary"])
            readme_lines.append("")
        if manifest.get("run_instructions"):
            readme_lines.append("## Run")
            readme_lines.append("")
            for step in manifest["run_instructions"]:
                readme_lines.append(f"- {step}")
        readme_path.write_text("\n".join(readme_lines).strip() + "\n", encoding="utf-8")

    manifest_path = project_root / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    if run_payload is not None:
        run_path = project_root / "run.json"
        run_path.write_text(json.dumps(run_payload, indent=2, ensure_ascii=False), encoding="utf-8")

    return project_root


def zip_project_root(project_root: Path) -> Path:
    temp_dir = project_root.parent
    zip_path = temp_dir / f"{project_root.name}.zip"

    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for path in project_root.rglob("*"):
            if not path.is_file():
                continue

            rel_to_root = path.relative_to(project_root)
            if any(part in EXCLUDED_EXPORT_PARTS for part in rel_to_root.parts):
                continue

            zf.write(path, arcname=path.relative_to(temp_dir))

    return zip_path


def _shared_project_name_prefix(paths: List[str], project_name: str) -> Optional[str]:
    if not paths:
        return None

    name = (project_name or "").strip().lower()
    prefixes = []
    for raw in paths:
        parts = Path(raw).parts
        if not parts:
            return None
        prefixes.append(parts[0].lower())

    candidate = prefixes[0]
    if candidate == name and all(p == candidate for p in prefixes):
        return candidate
    return None


def _iter_python_files(project_root: Path) -> List[Path]:
    return sorted(
        p for p in project_root.rglob("*.py")
        if ".venv" not in p.parts and "venv" not in p.parts and "__pycache__" not in p.parts
    )


def _iter_frontend_source_files(project_root: Path) -> List[Path]:
    ignored = {"node_modules", ".next", "dist", "build", "coverage", "__pycache__"}
    out: List[Path] = []

    for path in project_root.rglob("*"):
        if not path.is_file():
            continue
        if any(part in ignored for part in path.parts):
            continue
        if path.suffix.lower() in {".js", ".jsx", ".ts", ".tsx"}:
            out.append(path)

    return sorted(out)


def _find_file_containing(project_root: Path, marker: str) -> Optional[Path]:
    for path in _iter_python_files(project_root):
        try:
            text = path.read_text(encoding="utf-8")
        except Exception:
            continue
        if marker in text:
            return path
    return None


def _find_fastapi_target(project_root: Path) -> Optional[Tuple[str, str]]:
    for path in _iter_python_files(project_root):
        try:
            text = path.read_text(encoding="utf-8")
        except Exception:
            continue
        if "FastAPI(" not in text:
            continue

        app_var = "app"
        for line in text.splitlines():
            line = line.strip()
            if "= FastAPI(" in line:
                app_var = line.split("=", 1)[0].strip()
                break

        module = ".".join(path.relative_to(project_root).with_suffix("").parts)
        return module, app_var

    return None


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _run_command(args: List[str], cwd: Path, timeout: int) -> subprocess.CompletedProcess:
    return subprocess.run(
        args,
        cwd=str(cwd),
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


def _choose_python_boot_command(project_root: Path, manifest: dict) -> Optional[List[str]]:
    project_type = manifest.get("project_type", "generic").lower()

    fastapi_target = _find_fastapi_target(project_root)
    if project_type == "fastapi" and fastapi_target:
        module, app_var = fastapi_target
        port = _find_free_port()
        return [
            sys.executable,
            "-m",
            "uvicorn",
            f"{module}:{app_var}",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
        ]

    for candidate in ["app.py", "main.py", "run.py", "server.py"]:
        if (project_root / candidate).exists():
            return [sys.executable, candidate]

    flask_file = _find_file_containing(project_root, "Flask(")
    if flask_file is not None:
        return [sys.executable, str(flask_file.relative_to(project_root))]

    return None


def _http_check_root(url: str) -> bool:
    with urllib.request.urlopen(url, timeout=2) as resp:
        status = getattr(resp, "status", 200)
        return 200 <= status < 500


def _read_text_if_exists(path: Path) -> str:
    try:
        if path.exists():
            return path.read_text(encoding="utf-8")
    except Exception:
        return ""
    return ""


def _first_existing(project_root: Path, candidates: List[str]) -> Optional[Path]:
    for rel in candidates:
        p = project_root / rel
        if p.exists():
            return p
    return None


def _package_has_dependency(pkg: dict, name: str) -> bool:
    deps = pkg.get("dependencies")
    dev_deps = pkg.get("devDependencies")
    deps = deps if isinstance(deps, dict) else {}
    dev_deps = dev_deps if isinstance(dev_deps, dict) else {}
    return name in deps or name in dev_deps


def _looks_like_next_project(project_root: Path, pkg: dict) -> bool:
    return (
        _package_has_dependency(pkg, "next")
        or (project_root / "app").exists()
        or (project_root / "pages").exists()
        or (project_root / "src" / "app").exists()
        or (project_root / "src" / "pages").exists()
    )


def _looks_like_react_project(project_root: Path, pkg: dict) -> bool:
    return (
        _package_has_dependency(pkg, "react")
        or (project_root / "src").exists()
        or (project_root / "src" / "App.js").exists()
        or (project_root / "src" / "App.jsx").exists()
        or (project_root / "src" / "App.tsx").exists()
    )


def _find_vite_entry_file(project_root: Path) -> Optional[Path]:
    return _first_existing(
        project_root,
        [
            "src/main.js",
            "src/main.jsx",
            "src/main.ts",
            "src/main.tsx",
        ],
    )


def _find_cra_entry_file(project_root: Path) -> Optional[Path]:
    return _first_existing(
        project_root,
        [
            "src/index.js",
            "src/index.jsx",
            "src/index.ts",
            "src/index.tsx",
        ],
    )


def _find_react_app_file(project_root: Path) -> Optional[Path]:
    return _first_existing(
        project_root,
        [
            "src/App.js",
            "src/App.jsx",
            "src/App.tsx",
        ],
    )


def _find_root_index_html(project_root: Path) -> Optional[Path]:
    path = project_root / "index.html"
    return path if path.exists() else None


def _find_public_index_html(project_root: Path) -> Optional[Path]:
    path = project_root / "public" / "index.html"
    return path if path.exists() else None


def _find_next_home_page(project_root: Path) -> Optional[Path]:
    return _first_existing(
        project_root,
        [
            "app/page.js",
            "app/page.jsx",
            "app/page.ts",
            "app/page.tsx",
            "pages/index.js",
            "pages/index.jsx",
            "pages/index.ts",
            "pages/index.tsx",
            "src/app/page.js",
            "src/app/page.jsx",
            "src/app/page.ts",
            "src/app/page.tsx",
            "src/pages/index.js",
            "src/pages/index.jsx",
            "src/pages/index.ts",
            "src/pages/index.tsx",
        ],
    )


def _has_api_layer(project_root: Path) -> bool:
    candidates = [
        project_root / "pages" / "api",
        project_root / "app" / "api",
        project_root / "src" / "pages" / "api",
        project_root / "src" / "app" / "api",
    ]
    return any(path.exists() for path in candidates)


def _find_component_files(project_root: Path) -> List[Path]:
    return _iter_frontend_source_files(project_root)


def _read_prompt_text(project_root: Path) -> str:
    run_json = project_root / "run.json"
    raw = _read_text_if_exists(run_json)
    if not raw:
        return ""
    try:
        data = json.loads(raw)
        return str(data.get("prompt", "")).lower()
    except Exception:
        return raw.lower()


def _prompt_is_tracker_like(prompt_text: str) -> bool:
    return any(
        word in prompt_text
        for word in [
            "track",
            "tracker",
            "log",
            "journal",
            "habit",
            "expense",
            "budget",
            "inventory",
            "timesheet",
        ]
    )


def _prompt_is_calculator_like(prompt_text: str) -> bool:
    return any(
        word in prompt_text
        for word in ["calculator", "calculate", "conversion", "convert", "estimator", "quote"]
    )


def _prompt_is_dashboard_like(prompt_text: str) -> bool:
    return any(
        word in prompt_text
        for word in ["dashboard", "analytics", "metrics", "reporting", "report", "kpi", "chart"]
    )


def _prompt_is_crud_like(prompt_text: str) -> bool:
    return any(
        word in prompt_text
        for word in ["crud", "create", "read", "update", "delete", "edit", "manage"]
    )


def _prompt_requests_backend(prompt_text: str) -> bool:
    return any(
        phrase in prompt_text
        for phrase in [
            "backend",
            "api",
            "database",
            "db",
            "postgres",
            "mysql",
            "mongodb",
            "supabase",
            "firebase",
            "server",
            "fastapi",
            "express",
        ]
    )


def _prompt_explicitly_requests_next(prompt_text: str) -> bool:
    return any(
        phrase in prompt_text
        for phrase in [
            "next.js",
            "nextjs",
            "next app",
            "ssr",
            "server-side rendering",
            "server rendering",
            "app router",
            "seo",
        ]
    )


def _prompt_is_game_like(prompt_text: str) -> bool:
    return any(
        word in prompt_text
        for word in [
            "game",
            "2d",
            "3d",
            "zombie",
            "wave",
            "waves",
            "survive",
            "survival",
            "enemy",
            "enemies",
            "player",
            "boss",
            "sprite",
            "platformer",
            "shooter",
        ]
    )


def _prompt_is_canvas_like(prompt_text: str) -> bool:
    return any(
        word in prompt_text
        for word in [
            "canvas",
            "draw",
            "drawing",
            "whiteboard",
            "paint",
            "animation",
            "animated",
        ]
    )


def _infer_requested_capabilities(prompt_text: str) -> set[str]:
    text = (prompt_text or "").lower()
    capabilities: set[str] = set()

    if _prompt_is_tracker_like(text):
        capabilities.update({"entry_creation", "entry_list", "summary_metrics"})

    if _prompt_is_calculator_like(text):
        capabilities.update({"computation", "calculator_ui", "result_output"})

    if _prompt_is_dashboard_like(text):
        capabilities.update({"dashboard_view", "summary_metrics"})

    if _prompt_is_crud_like(text):
        capabilities.update({"entry_creation", "entry_list", "entry_edit", "entry_delete"})

    if _prompt_is_game_like(text) or _prompt_is_canvas_like(text):
        capabilities.update({"interactive_scene", "game_state"})

    if any(word in text for word in ["save", "persist", "localstorage", "remember", "offline", "history"]):
        capabilities.add("local_persistence")

    if any(word in text for word in ["edit", "update", "rename", "modify"]):
        capabilities.add("entry_edit")

    if any(word in text for word in ["delete", "remove", "trash", "archive"]):
        capabilities.add("entry_delete")

    if any(word in text for word in ["form", "input", "submit", "field", "filter"]):
        capabilities.add("input_controls")

    return capabilities


def _validate_readme_claims(project_root: Path, result: ExportValidationResult) -> None:
    readme_text = _read_text_if_exists(project_root / "README.md").lower()
    if not readme_text:
        return

    auth_keywords = [
        "login",
        "log in",
        "sign in",
        "signin",
        "sign up",
        "signup",
        "register",
        "authentication",
        "auth",
        "account",
    ]

    mentions_auth = any(keyword in readme_text for keyword in auth_keywords)
    if not mentions_auth:
        return

    auth_like_code_found = False
    for path in project_root.rglob("*"):
        if not path.is_file():
            continue
        if path.suffix.lower() not in {".js", ".jsx", ".tsx", ".ts", ".py", ".json", ".html"}:
            continue
        text = _read_text_if_exists(path).lower()
        name = path.name.lower()
        if (
            any(keyword in text for keyword in auth_keywords)
            or "auth" in name
            or "login" in name
            or "register" in name
            or "signup" in name
            or "signin" in name
        ):
            auth_like_code_found = True
            break

    if not auth_like_code_found:
        result.add_error(
            "README mentions login/auth/account features but the generated code does not appear to implement them."
        )


def _validate_mount_html(path: Path, result: ExportValidationResult) -> None:
    html = _read_text_if_exists(path)
    if 'id="root"' not in html and "id='root'" not in html:
        result.add_error(f"{path.name} is missing the root mount element.")
    else:
        result.add_check(f"Found HTML root mount file: {path.as_posix().split('/', 1)[-1]}")

def _extract_script_tags(html: str) -> List[tuple[str, str]]:
    matches = []
    pattern = re.compile(r"<script\b([^>]*?)\bsrc=[\"']([^\"']+)[\"']([^>]*)>", flags=re.IGNORECASE)
    for match in pattern.finditer(html):
        attrs = f"{match.group(1)} {match.group(3)}"
        src = match.group(2).strip()
        matches.append((attrs, src))
    return matches


def _script_is_module(attrs: str) -> bool:
    return re.search(r'\btype\s*=\s*["\']module["\']', attrs, flags=re.IGNORECASE) is not None


def _normalize_script_src(src: str) -> str:
    src = src.strip()
    if src.startswith("./"):
        src = src[2:]
    if src.startswith("/"):
        src = src[1:]
    return src


def _validate_vite_html_entry(
    project_root: Path,
    index_html_path: Path,
    vite_entry: Path,
    result: ExportValidationResult,
) -> None:
    html = _read_text_if_exists(index_html_path)
    expected = vite_entry.relative_to(project_root).as_posix()

    script_tags = _extract_script_tags(html)
    if not script_tags:
        result.add_error("Vite index.html is missing a <script src=...> entry for the app.")
        return

    matching_tag_found = False
    matching_module_tag_found = False
    seen_sources: List[str] = []

    for attrs, src in script_tags:
        normalized_src = _normalize_script_src(src)
        seen_sources.append(src)

        if normalized_src == expected:
            matching_tag_found = True
            if _script_is_module(attrs):
                matching_module_tag_found = True

    if not matching_tag_found:
        result.add_error(
            f"index.html does not reference the real Vite entry file '{expected}'. Found: {', '.join(seen_sources)}"
        )
        return

    if not matching_module_tag_found:
        result.add_error(
            f"index.html references '{expected}' but the script tag is missing type=\"module\"."
        )
        return

    result.add_check(f"index.html correctly references Vite entry file: {expected}")

def _validate_react_client_structure(
    project_root: Path,
    pkg: dict,
    result: ExportValidationResult,
    prompt_text: str,
) -> None:
    vite_entry = _find_vite_entry_file(project_root)
    cra_entry = _find_cra_entry_file(project_root)
    app_file = _find_react_app_file(project_root)
    root_index_html = _find_root_index_html(project_root)
    public_index_html = _find_public_index_html(project_root)

    if _looks_like_next_project(project_root, pkg) or _has_api_layer(project_root):
        result.add_error(
            "React client export mixes in Next.js or server-route structure. Use a coherent React client app without Next.js pages/app/api files."
        )

    if app_file is None:
        result.add_error("React export is missing App.js/App.jsx/App.tsx.")
    else:
        result.add_check(f"Found root app file: {app_file.relative_to(project_root).as_posix()}")

    scripts = pkg.get("scripts") or {}
    if not isinstance(scripts, dict):
        result.add_error("package.json scripts must be an object.")
        return

    start_script = str(scripts.get("start", "")).strip()
    dev_script = str(scripts.get("dev", "")).strip()
    build_script = str(scripts.get("build", "")).strip()

    if not _package_has_dependency(pkg, "react"):
        result.add_error("React export must include react as a dependency.")

    if not _package_has_dependency(pkg, "react-dom"):
        result.add_error("React export must include react-dom as a dependency.")

    if vite_entry is not None and root_index_html is not None:
        result.add_check("Detected Vite-style React structure.")

        if public_index_html is not None:
            result.add_error("Vite-style React export should not include public/index.html as the app entry.")

        if not dev_script:
            result.add_error("Vite React export must define a dev script in package.json.")

        if not build_script:
            result.add_error("Vite React export must define a build script in package.json.")

        if "vite" not in dev_script:
            result.add_error("Vite React dev script must use vite.")

        if "vite" not in build_script:
            result.add_error("Vite React build script must use vite build.")

        if not _package_has_dependency(pkg, "vite"):
            result.add_error("package.json uses Vite structure but does not include vite as a dependency.")

        _validate_mount_html(root_index_html, result)
        _validate_vite_html_entry(project_root, root_index_html, vite_entry, result)

        entry_text = _read_text_if_exists(vite_entry)
        if "createRoot(" not in entry_text and "ReactDOM.render(" not in entry_text:
            result.add_error("Vite React entry file does not appear to mount the app to the DOM.")
        else:
            result.add_check(f"Found React entry file: {vite_entry.relative_to(project_root).as_posix()}")

    elif cra_entry is not None and public_index_html is not None:
        result.add_check("Detected CRA-style React structure.")

        if root_index_html is not None:
            result.add_error("CRA-style React export should not include a root-level index.html entry file.")

        if not start_script and not dev_script:
            result.add_error("CRA React export must define a start or dev script in package.json.")

        if not build_script:
            result.add_error("CRA React export must define a build script in package.json.")

        if not _package_has_dependency(pkg, "react-scripts"):
            result.add_error("CRA React export must include react-scripts as a dependency.")

        _validate_mount_html(public_index_html, result)

        entry_text = _read_text_if_exists(cra_entry)
        if "createRoot(" not in entry_text and "ReactDOM.render(" not in entry_text:
            result.add_error("CRA React entry file does not appear to mount the app to the DOM.")
        else:
            result.add_check(f"Found React entry file: {cra_entry.relative_to(project_root).as_posix()}")

        if _prompt_is_tracker_like(prompt_text):
            result.add_warning("Simple tracker apps should usually prefer React + Vite over CRA.")

    else:
        result.add_error(
            "React export does not use a coherent client-app structure. Expected either Vite (index.html + src/main.*) or CRA (public/index.html + src/index.*)."
        )
        if root_index_html is None and public_index_html is None:
            result.add_error("React export is missing an HTML entry file.")
        if vite_entry is None and cra_entry is None:
            result.add_error("React export is missing a client entry file such as src/main.jsx or src/index.js.")

def _validate_nextjs_structure(project_root: Path, pkg: dict, result: ExportValidationResult) -> None:
    home_page = _find_next_home_page(project_root)

    if not _package_has_dependency(pkg, "next"):
        result.add_error("Next.js export must include next as a dependency.")

    if not _package_has_dependency(pkg, "react"):
        result.add_error("Next.js export must include react as a dependency.")

    if not _package_has_dependency(pkg, "react-dom"):
        result.add_error("Next.js export must include react-dom as a dependency.")

    if home_page is None:
        result.add_error(
            "Next.js export is missing a real home page. Include app/page.* or pages/index.* (including src/app/page.* or src/pages/index.*)."
        )
    else:
        result.add_check(f"Found Next.js home page: {home_page.relative_to(project_root).as_posix()}")

    if _find_public_index_html(project_root) is not None:
        result.add_warning("Next.js export includes public/index.html. It is unused by Next.js and should be removed.")

    if _find_root_index_html(project_root) is not None:
        result.add_warning("Next.js export includes a root index.html file. It is unused by Next.js and should be removed.")

    if _find_vite_entry_file(project_root) is not None or _find_cra_entry_file(project_root) is not None:
        result.add_warning("Next.js export includes leftover src/main.* or src/index.* client entry files. They should be removed.")

    scripts = pkg.get("scripts") or {}

    dev_script = str(scripts.get("dev", "")).strip().lower()
    build_script = str(scripts.get("build", "")).strip().lower()
    start_script = str(scripts.get("start", "")).strip().lower()

    if "dev" not in scripts:
        result.add_error("Next.js export must define an npm dev script.")
    elif "next dev" not in dev_script:
        result.add_error("Next.js export dev script must use next dev.")

    if "build" not in scripts:
        result.add_error("Next.js export must define an npm build script.")
    elif "next build" not in build_script:
        result.add_error("Next.js export build script must use next build.")

    if "start" not in scripts:
        result.add_error("Next.js export must define an npm start script.")
    elif "next start" not in start_script:
        result.add_error("Next.js export start script must use next start.")

def _find_feature_component_candidate(project_root: Path, prompt_text: str) -> Optional[Path]:
    common_candidates = [
        "src/components/Feature.js",
        "src/components/Feature.jsx",
        "src/components/Feature.tsx",
        "src/components/Tracker.js",
        "src/components/Tracker.jsx",
        "src/components/Tracker.tsx",
        "src/components/Dashboard.js",
        "src/components/Dashboard.jsx",
        "src/components/Dashboard.tsx",
        "src/components/Calculator.js",
        "src/components/Calculator.jsx",
        "src/components/Calculator.tsx",
        "src/components/AppShell.js",
        "src/components/AppShell.jsx",
        "src/components/AppShell.tsx",
        "components/Feature.js",
        "components/Feature.jsx",
        "components/Feature.tsx",
        "components/Tracker.js",
        "components/Tracker.jsx",
        "components/Tracker.tsx",
        "components/Dashboard.js",
        "components/Dashboard.jsx",
        "components/Dashboard.tsx",
        "components/Calculator.js",
        "components/Calculator.jsx",
        "components/Calculator.tsx",
        "src/Feature.js",
        "src/Feature.jsx",
        "src/Feature.tsx",
        "src/Tracker.js",
        "src/Tracker.jsx",
        "src/Tracker.tsx",
        "src/Dashboard.js",
        "src/Dashboard.jsx",
        "src/Dashboard.tsx",
        "src/Calculator.js",
        "src/Calculator.jsx",
        "src/Calculator.tsx",
    ]
    candidate = _first_existing(project_root, common_candidates)
    if candidate is not None:
        return candidate

    component_files = [
        p
        for p in _find_component_files(project_root)
        if p.stem.lower() not in {"app", "index", "main", "page", "layout"}
    ]

    if len(component_files) == 1:
        return component_files[0]

    capabilities = _infer_requested_capabilities(prompt_text)
    keywords: list[str] = []

    if "dashboard_view" in capabilities:
        keywords.extend(["dashboard", "analytics", "metric", "report"])
    if "computation" in capabilities:
        keywords.extend(["calculator", "compute", "result", "estimate"])
    if "entry_creation" in capabilities or "entry_list" in capabilities:
        keywords.extend(["track", "tracker", "list", "item", "record", "entry"])

    for path in component_files:
        stem = path.stem.lower()
        if any(word in stem for word in keywords):
            return path

    return None


def _validate_main_feature_is_mounted(
    project_root: Path,
    result: ExportValidationResult,
    prompt_text: str,
) -> None:
    app_file = _find_react_app_file(project_root)
    if app_file is None:
        return

    candidate = _find_feature_component_candidate(project_root, prompt_text)
    if candidate is None:
        return

    app_text = _read_text_if_exists(app_file)
    component_name = candidate.stem

    rendered = f"<{component_name}" in app_text
    if not rendered:
        result.add_error(
            f"Main app does not mount the feature component {candidate.relative_to(project_root).as_posix()}."
        )
    else:
        result.add_check(f"Main feature component is mounted: {component_name}")


def _validate_next_home_feature_is_visible(
    project_root: Path,
    result: ExportValidationResult,
    prompt_text: str,
) -> None:
    home_page = _find_next_home_page(project_root)
    if home_page is None:
        return

    candidate = _find_feature_component_candidate(project_root, prompt_text)
    home_text = _read_text_if_exists(home_page)

    if candidate is not None and candidate != home_page:
        component_name = candidate.stem
        if f"<{component_name}" not in home_text and component_name not in home_text:
            result.add_error(
                f"Next.js home page does not render the main feature component {candidate.relative_to(project_root).as_posix()}."
            )
        else:
            result.add_check(f"Next.js home page renders the main feature component: {component_name}")
        return

    capabilities = _infer_requested_capabilities(prompt_text)
    lowered = home_text.lower()
    required_tokens: set[str] = set()

    if {"entry_creation", "entry_list", "summary_metrics"} & capabilities:
        required_tokens.update({"input", "form", "button", "list", "entry", "item", "total", "summary"})
    if "dashboard_view" in capabilities:
        required_tokens.update({"dashboard", "metric", "card", "table", "chart", "summary"})
    if {"computation", "result_output"} & capabilities:
        required_tokens.update({"input", "calculate", "result", "answer", "output"})

    if required_tokens and not any(token in lowered for token in required_tokens):
        result.add_error("Next.js home page does not appear to expose the requested functionality on first load.")


def _validate_tracker_interactivity(project_root: Path, result: ExportValidationResult) -> None:
    component_files = _find_component_files(project_root)
    if not component_files:
        result.add_error("No frontend source files were found for interactivity validation.")
        return

    files_with_inputs = 0
    files_with_buttons = 0
    files_with_state = 0
    files_with_summary = 0

    for path in component_files:
        text = _read_text_if_exists(path)

        if "<input" in text or "<select" in text or "<textarea" in text or "<form" in text:
            files_with_inputs += 1

        if (
            "<button" in text
            or 'type="submit"' in text
            or "type='submit'" in text
            or "onClick=" in text
            or "onSubmit=" in text
        ):
            files_with_buttons += 1

        if "useState(" in text or "setState(" in text or "useReducer(" in text:
            files_with_state += 1

        if any(
            marker in text
            for marker in [
                "total",
                "summary",
                "entries",
                ".map(",
                "dashboard",
                "list",
                "table",
                "card",
                "result",
            ]
        ):
            files_with_summary += 1

    if files_with_inputs == 0:
        result.add_error("Tracker-style app is missing user input controls.")
    if files_with_buttons == 0:
        result.add_error("Tracker-style app is missing an add/save/submit interaction.")
    if files_with_state == 0:
        result.add_error("Tracker-style app is missing client-side state management.")
    if files_with_summary == 0:
        result.add_error("Tracker-style app is missing a rendered total, summary, dashboard, or entries list.")


def _validate_prompt_capabilities(
    project_root: Path,
    result: ExportValidationResult,
    prompt_text: str,
) -> None:
    capabilities = _infer_requested_capabilities(prompt_text)
    if not capabilities:
        return

    component_files = _find_component_files(project_root)
    combined = "\n".join(_read_text_if_exists(path).lower() for path in component_files)


    if "entry_creation" in capabilities:
        if not any(word in combined for word in ["add", "save", "submit", "create", "onsubmit", "onclick"]):
            result.add_error("App is missing a visible create/add/save action for records or entries.")

    if "entry_list" in capabilities:
        if not any(word in combined for word in [".map(", "entries", "items", "records", "list", "table"]):
            result.add_error("App does not appear to render a visible list or table of records/items.")

    if "summary_metrics" in capabilities:
        if not any(word in combined for word in ["total", "summary", "count", "stats", "metric", "metrics"]):
            result.add_error("App is missing visible totals, summary metrics, or aggregate output.")

    if "local_persistence" in capabilities and not _prompt_requests_backend(prompt_text):
        if "localstorage.setitem" not in combined:
            result.add_error("App should persist data locally but no localStorage save logic was found.")
        if "localstorage.getitem" not in combined:
            result.add_error("App should restore saved data on startup but no localStorage load logic was found.")

    if "entry_delete" in capabilities:
        if not any(word in combined for word in ["delete", "remove", "trash", "filter("]):
            result.add_warning("Prompt implies delete/remove support, but no clear delete flow was found.")

    if "entry_edit" in capabilities:
        if not any(word in combined for word in ["edit", "update", "setediting", "isediting", "editing"]):
            result.add_warning("Prompt implies edit/update support, but no clear edit flow was found.")

    if "computation" in capabilities:
        if not any(word in combined for word in ["calculate", "result", "answer", "compute", "computed", "setresult"]):
            result.add_error("Calculator-style app is missing visible computation logic or result output.")
        if "eval(" in combined:
            result.add_error("Calculator-style app should not use eval().")

    if "calculator_ui" in capabilities:
        if not any(word in combined for word in ["button", "display", "operator", "equals", "clear"]):
            result.add_error("Calculator-style app is missing expected calculator UI controls.")

    if "input_controls" in capabilities:
        if not any(word in combined for word in ["<input", "<select", "<textarea", "<form"]):
            result.add_error("Prompt implies form/input controls, but no clear input UI was found.")

    if "dashboard_view" in capabilities:
        if not any(word in combined for word in ["dashboard", "card", "chart", "table", "metric", "metrics", "summary"]):
            result.add_error("Dashboard-style app is missing visible dashboard output on the first screen.")

    if "result_output" in capabilities:
        if not any(word in combined for word in ["result", "answer", "output", "summary"]):
            result.add_error("App is missing a visible result/output section for the requested workflow.")

    if "interactive_scene" in capabilities:
        if not any(word in combined for word in ["<canvas", "canvas", "requestanimationframe", "setinterval", "gameloop"]):
            result.add_error("Game/canvas-style app is missing a visible interactive scene or render loop.")

    if "game_state" in capabilities:
        if not any(word in combined for word in ["wave", "score", "enemy", "player", "health", "lives", "zombie"]):
            result.add_warning("Game prompt implies gameplay state, but only weak game-state signals were found.")


def _strict_python_smoke_test(project_root: Path, manifest: dict, result: ExportValidationResult) -> None:
    requirements_path = project_root / "requirements.txt"
    if not requirements_path.exists():
        result.add_error("Strict Python smoke test requires requirements.txt.")
        return

    venv_dir = project_root.parent / ".export_venv"
    try:
        venv.EnvBuilder(with_pip=True, clear=True).create(venv_dir)
    except Exception as exc:
        result.add_error(f"Failed to create export test virtual environment: {exc}")
        return

    if os.name == "nt":
        py_bin = venv_dir / "Scripts" / "python.exe"
    else:
        py_bin = venv_dir / "bin" / "python"

    install_cmd = [str(py_bin), "-m", "pip", "install", "-r", "requirements.txt"]
    install_proc = _run_command(install_cmd, project_root, INSTALL_TIMEOUT_SEC)
    if install_proc.returncode != 0:
        stderr = (install_proc.stderr or install_proc.stdout or "").strip()
        result.add_error(f"Dependency install failed: {stderr[:1200]}")
        return
    result.add_check("Python dependencies installed in isolated test environment.")

    boot_cmd = _choose_python_boot_command(project_root, manifest)
    if not boot_cmd:
        result.add_warning("Could not determine an application start command for strict smoke test.")
        return

    env = os.environ.copy()
    port = None
    if "uvicorn" in boot_cmd:
        try:
            port = int(boot_cmd[-1])
        except Exception:
            port = None
    elif env.get("PORT"):
        try:
            port = int(env["PORT"])
        except Exception:
            port = None

    try:
        proc = subprocess.Popen(
            boot_cmd,
            cwd=str(project_root),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=env,
        )
    except Exception as exc:
        result.add_error(f"Failed to start generated app: {exc}")
        return

    try:
        start = time.time()
        booted = False
        while time.time() - start < PYTHON_BOOT_TIMEOUT_SEC:
            if proc.poll() is not None:
                break
            if port is not None:
                try:
                    if _http_check_root(f"http://127.0.0.1:{port}/"):
                        booted = True
                        break
                except Exception:
                    time.sleep(0.5)
                    continue
            else:
                time.sleep(2)
                if proc.poll() is None:
                    booted = True
                    break

        if not booted:
            stdout, stderr = proc.communicate(timeout=2)
            details = (stderr or stdout or "process exited or never became healthy").strip()
            result.add_error(f"Generated app failed to boot cleanly: {details[:1200]}")
            return

        result.add_check("Generated Python app booted successfully in smoke test.")
    except Exception as exc:
        result.add_error(f"Strict Python smoke test failed: {exc}")
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except Exception:
                proc.kill()


def _validate_python_project(project_root: Path, manifest: dict, result: ExportValidationResult, strict: bool) -> None:
    py_files = _iter_python_files(project_root)
    if not py_files:
        result.add_error("Python project types must include at least one .py file.")
        return

    result.add_check(f"Found {len(py_files)} Python source files.")

    if not (project_root / "requirements.txt").exists():
        result.add_error("Python exports must include requirements.txt.")

    for path in py_files:
        try:
            py_compile.compile(str(path), doraise=True)
        except py_compile.PyCompileError as exc:
            result.add_error(f"Python syntax failed for {path.relative_to(project_root).as_posix()}: {exc.msg}")

    if result.ok:
        result.add_check("All Python files compiled successfully.")

    project_type = manifest.get("project_type", "generic").lower()
    if project_type == "fastapi":
        if _find_fastapi_target(project_root) is None:
            result.add_error("FastAPI export did not contain a detectable FastAPI() app object.")
    else:
        boot_cmd = _choose_python_boot_command(project_root, manifest)
        if boot_cmd is None:
            result.add_warning("Could not infer a Python entrypoint from app.py, main.py, run.py, or server.py.")
        else:
            result.add_check(f"Detected Python entrypoint: {' '.join(boot_cmd)}")

    if strict and result.ok:
        _strict_python_smoke_test(project_root, manifest, result)
    elif not strict:
        result.add_warning(
            "Strict runtime smoke test is disabled. Set PHANES_EXPORT_STRICT=1 to install deps and boot the generated app before zipping."
        )


def _validate_node_project(project_root: Path, manifest: dict, result: ExportValidationResult, strict: bool) -> None:
    package_json = project_root / "package.json"
    if not package_json.exists():
        result.add_error("Node/React/Next.js exports must include package.json.")
        return

    try:
        pkg = json.loads(package_json.read_text(encoding="utf-8"))
    except Exception as exc:
        result.add_error(f"package.json is not valid JSON: {exc}")
        return

    scripts = pkg.get("scripts") or {}
    if not isinstance(scripts, dict):
        result.add_error("package.json must contain a scripts object.")
        return

    result.add_check("package.json parsed successfully.")
    _validate_readme_claims(project_root, result)

    project_type = manifest.get("project_type", "generic").lower()
    prompt_text = _read_prompt_text(project_root)
    tracker_like = _prompt_is_tracker_like(prompt_text)
    backend_requested = _prompt_requests_backend(prompt_text)
    next_requested = _prompt_explicitly_requests_next(prompt_text)

    if tracker_like and not backend_requested and _has_api_layer(project_root):
        result.add_error("Simple local tracker exports should not introduce API routes unless the user explicitly requested backend logic.")

    if project_type == "nextjs":
        if tracker_like and not backend_requested and not next_requested:
            result.add_warning(
                "This tracker app uses Next.js even though the prompt did not explicitly request it."
            )

        _validate_nextjs_structure(project_root, pkg, result)
        _validate_next_home_feature_is_visible(project_root, result, prompt_text)

        if tracker_like:
            _validate_tracker_interactivity(project_root, result)
        _validate_prompt_capabilities(project_root, result, prompt_text)

    elif project_type == "react" or (_looks_like_react_project(project_root, pkg) and not _looks_like_next_project(project_root, pkg)):
        _validate_react_client_structure(project_root, pkg, result, prompt_text)
        _validate_main_feature_is_mounted(project_root, result, prompt_text)

        if tracker_like:
            _validate_tracker_interactivity(project_root, result)
        _validate_prompt_capabilities(project_root, result, prompt_text)

    elif project_type == "node":
        if "start" not in scripts and "dev" not in scripts:
            result.add_warning("Node export is missing a start or dev script.")

    else:
        if _looks_like_next_project(project_root, pkg):
            _validate_nextjs_structure(project_root, pkg, result)
            _validate_next_home_feature_is_visible(project_root, result, prompt_text)
            _validate_prompt_capabilities(project_root, result, prompt_text)
        elif _looks_like_react_project(project_root, pkg):
            _validate_react_client_structure(project_root, pkg, result, prompt_text)
            _validate_main_feature_is_mounted(project_root, result, prompt_text)
            _validate_prompt_capabilities(project_root, result, prompt_text)

    if strict:
        npm = shutil.which("npm")
        if not npm:
            result.add_error("Strict Node validation is enabled but npm is not available in the export environment.")
            return

        install_proc = _run_command([npm, "install"], project_root, INSTALL_TIMEOUT_SEC)
        if install_proc.returncode != 0:
            stderr = (install_proc.stderr or install_proc.stdout or "").strip()
            result.add_error(f"npm install failed: {stderr[:1200]}")
            return

        result.add_check("npm install completed successfully.")

        if "build" not in scripts:
            result.add_error("Strict Node validation requires a build script in package.json.")
            return

        build_proc = _run_command([npm, "run", "build"], project_root, NODE_BUILD_TIMEOUT_SEC)
        if build_proc.returncode != 0:
            stderr = (build_proc.stderr or build_proc.stdout or "").strip()
            result.add_error(f"npm run build failed: {stderr[:1200]}")
            return

        result.add_check("npm run build completed successfully.")
    else:
        result.add_warning(
            "Strict Node build validation is disabled. Set PHANES_EXPORT_STRICT=1 to run npm install/build before zipping."
        )


def validate_project_export(project_root: Path, manifest: dict, strict: bool | None = None) -> ExportValidationResult:
    manifest = validate_manifest(manifest)
    strict = STRICT_EXPORT_VALIDATION if strict is None else strict

    result = ExportValidationResult(ok=True)

    file_paths = [item["path"] for item in manifest["files"]]
    nested_root = _shared_project_name_prefix(file_paths, manifest["project_name"])
    if nested_root:
        result.add_error(
            f"Manifest paths are incorrectly nested under '{nested_root}/'. File paths must be relative to the project root, not prefixed with the project_name."
        )
    else:
        result.add_check("Manifest paths are relative to the export root.")

    if not (project_root / "README.md").exists():
        result.add_error("Export is missing README.md.")
    else:
        result.add_check("README.md exists.")

    if not manifest.get("run_instructions"):
        result.add_warning("Manifest run_instructions is empty.")
    else:
        result.add_check("Manifest includes run instructions.")

    project_type = manifest.get("project_type", "generic").lower()
    if project_type in {"python", "fastapi"}:
        _validate_python_project(project_root, manifest, result, strict=strict)
    elif project_type in {"node", "react", "nextjs"}:
        _validate_node_project(project_root, manifest, result, strict=strict)
    else:
        result.add_warning(f"No project-type-specific smoke test is configured for '{project_type}'.")

    return result


def build_validated_zip_from_manifest(
    manifest: dict,
    run_payload: dict | None = None,
    strict: bool | None = None,
) -> tuple[Path, ExportValidationResult]:
    manifest = validate_manifest(manifest)
    project_root = stage_project_from_manifest(manifest, run_payload=run_payload)
    result = validate_project_export(project_root, manifest, strict=strict)
    if not result.ok:
        raise ExportValidationError(result)
    return zip_project_root(project_root), result