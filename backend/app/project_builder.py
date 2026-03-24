import json
import re
import tempfile
import zipfile
from pathlib import Path


PROJECT_MANIFEST_HINT = """
{
  "project_name": "my-project",
  "project_type": "python|fastapi|nextjs|react|node|generic",
  "summary": "short summary",
  "run_instructions": [
    "step 1",
    "step 2"
  ],
  "files": [
    {
      "path": "README.md",
      "content": "# My Project\\n\\nHow to run it..."
    },
    {
      "path": "src/main.py",
      "content": "print('hello')"
    }
  ]
}
""".strip()


VITE_ENTRY_CANDIDATES = {
    "src/main.js",
    "src/main.jsx",
    "src/main.ts",
    "src/main.tsx",
}

REACT_APP_CANDIDATES = {
    "src/App.js",
    "src/App.jsx",
    "src/App.ts",
    "src/App.tsx",
}

NEXT_HOME_CANDIDATES = {
    "app/page.js",
    "app/page.jsx",
    "app/page.ts",
    "app/page.tsx",
    "src/app/page.js",
    "src/app/page.jsx",
    "src/app/page.ts",
    "src/app/page.tsx",
    "pages/index.js",
    "pages/index.jsx",
    "pages/index.ts",
    "pages/index.tsx",
    "src/pages/index.js",
    "src/pages/index.jsx",
    "src/pages/index.ts",
    "src/pages/index.tsx",
}

NEXT_LAYOUT_CANDIDATES = {
    "app/layout.js",
    "app/layout.jsx",
    "app/layout.ts",
    "app/layout.tsx",
    "src/app/layout.js",
    "src/app/layout.jsx",
    "src/app/layout.ts",
    "src/app/layout.tsx",
    "pages/_app.js",
    "pages/_app.jsx",
    "pages/_app.ts",
    "pages/_app.tsx",
    "src/pages/_app.js",
    "src/pages/_app.jsx",
    "src/pages/_app.ts",
    "src/pages/_app.tsx",
}

NEXT_STRAY_CLIENT_ENTRY_FILES = {
    "index.html",
    "public/index.html",
    "src/index.js",
    "src/index.jsx",
    "src/index.ts",
    "src/index.tsx",
    "src/main.js",
    "src/main.jsx",
    "src/main.ts",
    "src/main.tsx",
}


def wants_project_bundle(text: str) -> bool:
    text = (text or "").lower()
    keywords = [
        "build a project",
        "build an app",
        "create an app",
        "create a project",
        "website",
        "web app",
        "next.js",
        "nextjs",
        "react app",
        "vite",
        "fastapi",
        "script",
        "tool",
        "starter",
        "scaffold",
        "full project",
        "folder structure",
        "zip",
        "downloadable",
        "runnable",
        "tracker",
        "dashboard",
        "calculator",
        "crud",
        "game",
        "2d",
        "canvas",
    ]
    return any(keyword in text for keyword in keywords)


def _sanitize_project_name(name: str) -> str:
    name = (name or "phanes_project").strip().lower()
    name = re.sub(r"[^a-z0-9._-]+", "-", name)
    name = re.sub(r"-+", "-", name).strip("-")
    return name or "phanes_project"


def _safe_relative_path(path_str: str) -> Path:
    if not path_str or not path_str.strip():
        raise ValueError("A file path in the manifest was empty.")

    p = Path(path_str.strip())

    if p.is_absolute():
        raise ValueError(f"Absolute paths are not allowed: {path_str}")

    if ".." in p.parts:
        raise ValueError(f"Parent directory segments are not allowed: {path_str}")

    return p


def _extract_balanced_json_objects(text: str) -> list[str]:
    candidates: list[str] = []
    start_idx = None
    depth = 0
    in_string = False
    escape = False

    for i, ch in enumerate(text):
        if start_idx is None:
            if ch == "{":
                start_idx = i
                depth = 1
                in_string = False
                escape = False
            continue

        if in_string:
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                in_string = False
            continue

        if ch == '"':
            in_string = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                candidates.append(text[start_idx : i + 1].strip())
                start_idx = None

    return candidates


def _unwrap_manifest_root(data):
    if not isinstance(data, dict):
        return data

    if "files" in data:
        return data

    for key in ("manifest", "project", "result", "output", "data"):
        child = data.get(key)
        if isinstance(child, dict) and "files" in child:
            return child

    return data


def _normalize_files(files) -> list[dict]:
    if isinstance(files, dict):
        normalized = []
        for path, content in files.items():
            normalized.append(
                {
                    "path": str(path),
                    "content": content if isinstance(content, str) else json.dumps(content, ensure_ascii=False, indent=2),
                }
            )
        return normalized

    if not isinstance(files, list):
        raise ValueError("files must be a non-empty JSON array.")

    normalized = []
    for item in files:
        if isinstance(item, dict):
            path = item.get("path") or item.get("file_path") or item.get("filename") or item.get("name")
            content = (
                item.get("content")
                if "content" in item
                else item.get("contents")
                if "contents" in item
                else item.get("code")
                if "code" in item
                else item.get("text")
                if "text" in item
                else item.get("body")
            )

            if path is None:
                raise ValueError("A file entry was missing its path.")
            if content is None:
                content = ""

            normalized.append(
                {
                    "path": str(path),
                    "content": content if isinstance(content, str) else json.dumps(content, ensure_ascii=False, indent=2),
                }
            )
            continue

        if isinstance(item, (list, tuple)) and len(item) >= 2:
            path, content = item[0], item[1]
            normalized.append(
                {
                    "path": str(path),
                    "content": content if isinstance(content, str) else json.dumps(content, ensure_ascii=False, indent=2),
                }
            )
            continue

        raise ValueError("Each file entry must be an object, or a [path, content] pair.")

    return normalized


def _find_file_index(files: list[dict], rel_path: str) -> int | None:
    for idx, item in enumerate(files):
        if str(item.get("path", "")).replace("\\", "/") == rel_path:
            return idx
    return None


def _read_file_content(files: list[dict], rel_path: str) -> str:
    idx = _find_file_index(files, rel_path)
    if idx is None:
        return ""
    return str(files[idx].get("content", ""))


def _upsert_file(files: list[dict], rel_path: str, content: str) -> None:
    idx = _find_file_index(files, rel_path)
    payload = {"path": rel_path, "content": content}
    if idx is None:
        files.append(payload)
    else:
        files[idx] = payload


def _remove_files(files: list[dict], rel_paths: set[str]) -> list[dict]:
    return [item for item in files if str(item.get("path", "")).replace("\\", "/") not in rel_paths]


def _package_dict_has_dependency(pkg: dict, name: str) -> bool:
    deps = pkg.get("dependencies") if isinstance(pkg.get("dependencies"), dict) else {}
    dev_deps = pkg.get("devDependencies") if isinstance(pkg.get("devDependencies"), dict) else {}
    return name in deps or name in dev_deps


def _looks_like_vite_react_manifest(project_type: str, files: list[dict]) -> bool:
    paths = {str(item.get("path", "")).replace("\\", "/") for item in files}

    has_package_json = "package.json" in paths
    has_root_index = "index.html" in paths
    has_vite_entry = any(path in paths for path in VITE_ENTRY_CANDIDATES)
    has_react_app = any(path in paths for path in REACT_APP_CANDIDATES)

    if not (has_package_json and has_root_index and has_vite_entry):
        return False

    if project_type == "react":
        return True

    if has_react_app:
        return True

    package_text = _read_file_content(files, "package.json")
    try:
        pkg = json.loads(package_text)
    except Exception:
        return False

    if not isinstance(pkg, dict):
        return False

    return _package_dict_has_dependency(pkg, "react") or _package_dict_has_dependency(pkg, "vite")


def _looks_like_nextjs_manifest(project_type: str, files: list[dict]) -> bool:
    paths = {str(item.get("path", "")).replace("\\", "/") for item in files}

    if project_type == "nextjs":
        return True

    if any(path in paths for path in NEXT_HOME_CANDIDATES):
        return True

    if any(path in paths for path in NEXT_LAYOUT_CANDIDATES):
        return True

    package_text = _read_file_content(files, "package.json")
    try:
        pkg = json.loads(package_text)
    except Exception:
        return False

    if not isinstance(pkg, dict):
        return False

    return _package_dict_has_dependency(pkg, "next")


def _normalize_vite_package_json(project_name: str, files: list[dict]) -> None:
    package_index = _find_file_index(files, "package.json")
    if package_index is None:
        pkg = {
            "name": _sanitize_project_name(project_name),
            "private": True,
            "version": "0.0.0",
            "scripts": {
                "dev": "vite",
                "build": "vite build",
                "preview": "vite preview",
            },
            "dependencies": {
                "react": "^18.3.1",
                "react-dom": "^18.3.1",
            },
            "devDependencies": {
                "vite": "^5.4.0",
            },
        }
        _upsert_file(files, "package.json", json.dumps(pkg, ensure_ascii=False, indent=2) + "\n")
        return

    package_text = str(files[package_index].get("content", ""))
    try:
        pkg = json.loads(package_text)
    except Exception:
        return

    if not isinstance(pkg, dict):
        return

    changed = False

    if not isinstance(pkg.get("name"), str) or not pkg.get("name", "").strip():
        pkg["name"] = _sanitize_project_name(project_name)
        changed = True

    if "private" not in pkg:
        pkg["private"] = True
        changed = True

    scripts = pkg.get("scripts") if isinstance(pkg.get("scripts"), dict) else {}
    if not isinstance(pkg.get("scripts"), dict):
        changed = True

    dev_script = str(scripts.get("dev", "")).strip().lower()
    build_script = str(scripts.get("build", "")).strip().lower()
    preview_script = str(scripts.get("preview", "")).strip().lower()

    if not dev_script or "vite" not in dev_script:
        scripts["dev"] = "vite"
        changed = True

    if build_script != "vite build":
        scripts["build"] = "vite build"
        changed = True

    if not preview_script:
        scripts["preview"] = "vite preview"
        changed = True

    pkg["scripts"] = scripts

    dependencies = pkg.get("dependencies") if isinstance(pkg.get("dependencies"), dict) else {}
    dev_dependencies = pkg.get("devDependencies") if isinstance(pkg.get("devDependencies"), dict) else {}

    if "react" not in dependencies:
        dependencies["react"] = "^18.3.1"
        changed = True

    if "react-dom" not in dependencies:
        dependencies["react-dom"] = "^18.3.1"
        changed = True

    if not _package_dict_has_dependency(pkg, "vite"):
        dev_dependencies["vite"] = "^5.4.0"
        changed = True

    pkg["dependencies"] = dependencies
    pkg["devDependencies"] = dev_dependencies

    if changed:
        files[package_index]["content"] = json.dumps(pkg, ensure_ascii=False, indent=2) + "\n"


def _normalize_next_package_json(project_name: str, files: list[dict]) -> None:
    package_index = _find_file_index(files, "package.json")
    if package_index is None:
        pkg = {
            "name": _sanitize_project_name(project_name),
            "private": True,
            "version": "0.0.0",
            "scripts": {
                "dev": "next dev",
                "build": "next build",
                "start": "next start",
            },
            "dependencies": {
                "next": "^14.2.0",
                "react": "^18.3.1",
                "react-dom": "^18.3.1",
            },
        }
        _upsert_file(files, "package.json", json.dumps(pkg, ensure_ascii=False, indent=2) + "\n")
        return

    package_text = str(files[package_index].get("content", ""))
    try:
        pkg = json.loads(package_text)
    except Exception:
        return

    if not isinstance(pkg, dict):
        return

    changed = False

    if not isinstance(pkg.get("name"), str) or not pkg.get("name", "").strip():
        pkg["name"] = _sanitize_project_name(project_name)
        changed = True

    if "private" not in pkg:
        pkg["private"] = True
        changed = True

    scripts = pkg.get("scripts") if isinstance(pkg.get("scripts"), dict) else {}
    if str(scripts.get("dev", "")).strip().lower() != "next dev":
        scripts["dev"] = "next dev"
        changed = True
    if str(scripts.get("build", "")).strip().lower() != "next build":
        scripts["build"] = "next build"
        changed = True
    if str(scripts.get("start", "")).strip().lower() != "next start":
        scripts["start"] = "next start"
        changed = True
    pkg["scripts"] = scripts

    dependencies = pkg.get("dependencies") if isinstance(pkg.get("dependencies"), dict) else {}
    if "next" not in dependencies:
        dependencies["next"] = "^14.2.0"
        changed = True
    if "react" not in dependencies:
        dependencies["react"] = "^18.3.1"
        changed = True
    if "react-dom" not in dependencies:
        dependencies["react-dom"] = "^18.3.1"
        changed = True
    pkg["dependencies"] = dependencies

    if changed:
        files[package_index]["content"] = json.dumps(pkg, ensure_ascii=False, indent=2) + "\n"


def _normalize_run_instructions_for_vite(run_instructions: list[str]) -> list[str]:
    cleaned = [str(step).strip() for step in run_instructions if str(step).strip()]
    lower_steps = [step.lower() for step in cleaned]

    if not any("npm install" in step or step.strip() == "npm i" for step in lower_steps):
        cleaned.insert(0, "npm install")

    if not any("npm run dev" in step for step in lower_steps):
        cleaned.append("npm run dev")

    return cleaned


def _normalize_run_instructions_for_next(run_instructions: list[str]) -> list[str]:
    cleaned = [str(step).strip() for step in run_instructions if str(step).strip()]
    lower_steps = [step.lower() for step in cleaned]

    if not any("npm install" in step or step.strip() == "npm i" for step in lower_steps):
        cleaned.insert(0, "npm install")

    if not any("npm run dev" in step for step in lower_steps):
        cleaned.append("npm run dev")

    return cleaned


def _postprocess_manifest(*, project_name: str, project_type: str, run_instructions: list[str], files: list[dict]) -> tuple[str, list[str], list[dict]]:
    if _looks_like_nextjs_manifest(project_type, files):
        files = _remove_files(files, NEXT_STRAY_CLIENT_ENTRY_FILES)
        _normalize_next_package_json(project_name, files)
        run_instructions = _normalize_run_instructions_for_next(run_instructions)
        return "nextjs", run_instructions, files

    if _looks_like_vite_react_manifest(project_type, files):
        _normalize_vite_package_json(project_name, files)
        run_instructions = _normalize_run_instructions_for_vite(run_instructions)
        return "react", run_instructions, files

    return project_type, run_instructions, files


def extract_manifest_from_text(text: str) -> dict:
    text = (text or "").strip()
    if not text:
        raise ValueError("Generator returned empty text; no project manifest found.")

    candidates: list[str] = []
    fenced = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, flags=re.DOTALL)
    if fenced:
        candidates.append(fenced.group(1).strip())

    if text.startswith("{") and text.endswith("}"):
        candidates.append(text)

    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end != -1 and end > start:
        candidates.append(text[start : end + 1])

    candidates.extend(_extract_balanced_json_objects(text))

    seen = set()
    unique_candidates = []
    for candidate in candidates:
        if candidate and candidate not in seen:
            unique_candidates.append(candidate)
            seen.add(candidate)

    last_error = None
    for candidate in unique_candidates:
        try:
            data = json.loads(candidate)
            data = _unwrap_manifest_root(data)
            return validate_manifest(data)
        except Exception as exc:
            last_error = exc

    raise ValueError(f"Could not parse project manifest JSON. Last error: {last_error}")


def validate_manifest(data: dict) -> dict:
    data = _unwrap_manifest_root(data)
    if not isinstance(data, dict):
        raise ValueError("Project manifest must be a JSON object.")

    project_name = _sanitize_project_name(data.get("project_name") or data.get("name") or data.get("project") or "phanes_project")
    project_type = str(data.get("project_type") or data.get("type") or "generic").strip().lower() or "generic"
    summary = str(data.get("summary") or data.get("description") or "").strip()
    run_instructions = data.get("run_instructions", data.get("instructions", []))
    files = data.get("files", [])

    if isinstance(run_instructions, str):
        run_instructions = [run_instructions]
    if not isinstance(run_instructions, list):
        raise ValueError("run_instructions must be a JSON array.")

    files = _normalize_files(files)
    if not files:
        raise ValueError("files must be a non-empty JSON array.")

    validated_files = []
    seen_paths = set()
    for item in files:
        rel_path = _safe_relative_path(str(item.get("path", "")))
        rel_path_str = rel_path.as_posix()
        if rel_path_str in seen_paths:
            raise ValueError(f"Duplicate file path found: {rel_path_str}")
        seen_paths.add(rel_path_str)

        content = item.get("content", "")
        if not isinstance(content, str):
            content = json.dumps(content, ensure_ascii=False, indent=2)

        validated_files.append({"path": rel_path_str, "content": content})

    cleaned_run_instructions = [str(step).strip() for step in run_instructions if str(step).strip()]
    project_type, cleaned_run_instructions, validated_files = _postprocess_manifest(project_name=project_name, project_type=project_type, run_instructions=cleaned_run_instructions, files=validated_files)

    return {
        "project_name": project_name,
        "project_type": project_type,
        "summary": summary,
        "run_instructions": cleaned_run_instructions,
        "files": validated_files,
    }


def build_zip_from_manifest(manifest: dict, run_payload: dict | None = None) -> Path:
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
        if manifest["summary"]:
            readme_lines.extend([manifest["summary"], ""])
        if manifest["run_instructions"]:
            readme_lines.extend(["## Run", ""])
            for step in manifest["run_instructions"]:
                readme_lines.append(f"- {step}")
        readme_path.write_text("\n".join(readme_lines).strip() + "\n", encoding="utf-8")

    (project_root / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    if run_payload is not None:
        (project_root / "run.json").write_text(json.dumps(run_payload, indent=2, ensure_ascii=False), encoding="utf-8")

    zip_path = temp_dir / f"{manifest['project_name']}.zip"
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for path in project_root.rglob("*"):
            if path.is_file():
                zf.write(path, arcname=path.relative_to(temp_dir))

    return zip_path


def extract_latest_generator_output(result: dict) -> str:
    results = result.get("results", [])
    generator_outputs = [item.get("output", "") for item in results if item.get("agent") == "generator" and item.get("status") == "ok" and item.get("output")]
    if not generator_outputs:
        raise ValueError("No successful generator output was found in the run result.")
    return generator_outputs[-1]


def build_project_zip_from_result(result: dict) -> Path:
    generator_text = extract_latest_generator_output(result)
    manifest = extract_manifest_from_text(generator_text)
    return build_zip_from_manifest(manifest, run_payload=result)
