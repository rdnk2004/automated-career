import httpx
import asyncio
import re
import base64
import logging
from dataclasses import dataclass
from typing import List, Dict, Any, Optional
from config import settings
from models.github import GithubRepo, RepoScan

logger = logging.getLogger("career_os")

SECRET_PATTERNS = [
    (r'sk-[a-zA-Z0-9]{20,}', 'OpenAI API key'),
    (r'AIza[0-9A-Za-z-_]{35}', 'Google API key'),
    (r'ghp_[0-9a-zA-Z]{36}', 'GitHub PAT'),
    (r'AKIA[0-9A-Z]{16}', 'AWS Access Key'),
    (r'(?i)password\s*=\s*["\'][^"\']{4,}["\']', 'Hardcoded password'),
    (r'(?i)secret\s*=\s*["\'][^"\']{4,}["\']', 'Hardcoded secret'),
]

STANDARD_GITIGNORE = """# Environments & Secrets
.env
.env.local
.env.*.local
*.env
*.pem
*.key

# Dependencies
node_modules/
__pycache__/
*.py[cod]
*$py.class
.venv/
env/
venv/

# Build outputs
dist/
build/
.next/
out/
*.egg-info/

# Logs & OS
*.log
.DS_Store
Thumbs.db
.vscode/
.idea/
"""

@dataclass(frozen=True)
class RepoListing:
    repositories: List[Dict[str, Any]]
    includes_collaborators: bool


class GitHubService:
    def __init__(self):
        self.base_url = "https://api.github.com"

    @property
    def headers(self):
        h = {
            "Accept": "application/vnd.github.v3+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "Career-OS-Agent/1.0"
        }
        if settings.github_pat and settings.github_pat.strip() and not settings.github_pat.startswith("ghp_your"):
            h["Authorization"] = f"Bearer {settings.github_pat.strip()}"
        return h

    @property
    def anon_headers(self):
        return {
            "Accept": "application/vnd.github.v3+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "Career-OS-Agent/1.0"
        }

    async def _get(self, client: httpx.AsyncClient, url: str, params: Optional[Dict] = None) -> httpx.Response:
        response = await client.get(url, params=params)
        response.raise_for_status()
        return response

    async def get_all_repos(self) -> RepoListing:
        """Only return a listing after every page in the chosen scope succeeds."""
        username = settings.github_username.strip()
        authenticated = "Authorization" in self.headers
        if authenticated:
            try:
                return await self._fetch_listing("/user/repos", authenticated=True)
            except httpx.HTTPStatusError as exc:
                if exc.response.status_code not in (401, 403) or exc.request.url.params.get("page") != "1":
                    raise
                logger.warning("GitHub authentication unavailable. Syncing public repositories only.")
        if not username:
            raise ValueError("Configure a GitHub username before syncing public repositories.")
        return await self._fetch_listing(f"/users/{username}/repos", authenticated=False)

    async def _fetch_listing(self, path: str, authenticated: bool) -> RepoListing:
        params = {"per_page": 100, "sort": "pushed", "direction": "desc"}
        if authenticated:
            params.update(visibility="public", affiliation="owner,collaborator,organization_member")
        else:
            params.update(type="owner")
        headers = self.headers if authenticated else self.anon_headers
        public = {}
        seen = set()
        async with httpx.AsyncClient(base_url=self.base_url, headers=headers, timeout=10.0) as client:
            page = 1
            while True:
                response = await self._get(client, path, params={**params, "page": page})
                rows = response.json()
                if not isinstance(rows, list):
                    raise ValueError("Invalid repository page received from GitHub.")
                if not rows:
                    break
                before = len(seen)
                for row in rows:
                    if (not isinstance(row, dict) or type(row.get("id")) is not int
                            or not row.get("name") or not row.get("full_name")
                            or type(row.get("private")) is not bool):
                        raise ValueError("Incomplete repository received from GitHub.")
                    seen.add(row["id"])
                    if not row["private"]:
                        public[row["id"]] = row
                if len(seen) == before:
                    raise ValueError("GitHub repeated a repository page. Retry the sync.")
                page += 1
                await asyncio.sleep(0.05)
        return RepoListing(list(public.values()), includes_collaborators=authenticated)

    async def get_repo_file_tree(self, repo_full_name: str) -> Dict[str, Any]:
        async with httpx.AsyncClient(base_url=self.base_url, headers=self.headers, timeout=10.0) as client:
            try:
                response = await self._get(client, f"/repos/{repo_full_name}/git/trees/HEAD", params={"recursive": "1"})
                return response.json()
            except httpx.HTTPStatusError as e:
                if e.response.status_code in (401, 403):
                    # Try anonymous request for public repos
                    async with httpx.AsyncClient(base_url=self.base_url, headers=self.anon_headers, timeout=10.0) as anon_client:
                        try:
                            res = await self._get(anon_client, f"/repos/{repo_full_name}/git/trees/HEAD", params={"recursive": "1"})
                            return res.json()
                        except Exception:
                            return {"tree": []}
                if e.response.status_code in (404, 409):
                    return {"tree": []}
                raise

    async def get_file_content(self, repo_full_name: str, path: str) -> Optional[str]:
        async with httpx.AsyncClient(base_url=self.base_url, headers=self.headers, timeout=10.0) as client:
            try:
                response = await self._get(client, f"/repos/{repo_full_name}/contents/{path}")
                data = response.json()
                if "content" in data and data["encoding"] == "base64":
                    return base64.b64decode(data["content"]).decode('utf-8', errors='replace')
                return None
            except httpx.HTTPStatusError as e:
                if e.response.status_code in (401, 403):
                    async with httpx.AsyncClient(base_url=self.base_url, headers=self.anon_headers, timeout=10.0) as anon_client:
                        try:
                            res = await self._get(anon_client, f"/repos/{repo_full_name}/contents/{path}")
                            data = res.json()
                            if "content" in data and data["encoding"] == "base64":
                                return base64.b64decode(data["content"]).decode('utf-8', errors='replace')
                        except Exception:
                            return None
                if e.response.status_code == 404:
                    return None
                raise

    async def get_readme(self, repo_full_name: str) -> Dict[str, Any]:
        """A confirmed 404 means missing. Other failures must not overwrite cached data."""
        path = f"/repos/{repo_full_name}/readme"
        try:
            async with httpx.AsyncClient(base_url=self.base_url, headers=self.headers, timeout=10.0) as client:
                try:
                    response = await self._get(client, path)
                except httpx.HTTPStatusError as exc:
                    if exc.response.status_code not in (401, 403) or "Authorization" not in self.headers:
                        raise
                    async with httpx.AsyncClient(base_url=self.base_url, headers=self.anon_headers, timeout=10.0) as anon:
                        response = await self._get(anon, path)
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 404:
                return {"has_readme": False, "content": None}
            raise

        data = response.json()
        if data.get("encoding") != "base64" or not isinstance(data.get("content"), str):
            raise ValueError("Incomplete README response from GitHub.")
        content = base64.b64decode("".join(data["content"].split()), validate=True)
        return {"has_readme": True, "content": content.decode("utf-8", errors="replace")}

    async def inspect_repo_code(self, repo_full_name: str) -> Dict[str, Any]:
        """
        Deep code inspector: extracts file tree, identifies architecture manifests,
        and samples primary entrypoint source code.
        """
        tree_data = await self.get_repo_file_tree(repo_full_name)
        tree = tree_data.get("tree", [])
        
        file_paths = [item.get("path", "") for item in tree if item.get("type") == "blob"]
        tree_summary = "\n".join(file_paths[:60])
        if len(file_paths) > 60:
            tree_summary += f"\n... and {len(file_paths) - 60} more files"

        # Detect README presence from file tree
        has_readme = any(
            p.lower() in ("readme.md", "readme.txt", "readme", "readme.rst", ".github/readme.md")
            or p.lower().endswith("/readme.md")
            for p in file_paths
        )

        # Key architectural and manifest files to sample
        priority_files = [
            "package.json", "requirements.txt", "pyproject.toml", "Cargo.toml",
            "go.mod", "Dockerfile", "docker-compose.yml", "main.py", "index.ts",
            "src/App.tsx", "src/main.tsx", "server.js", "src/index.js"
        ]

        sample_code_pieces = []
        detected_manifests = []

        for p_file in priority_files:
            # Check direct match or subfolder match
            matching_paths = [p for p in file_paths if p.endswith(p_file) or p == p_file]
            if matching_paths:
                target_path = matching_paths[0]
                detected_manifests.append(target_path)
                if len(sample_code_pieces) < 4:
                    content = await self.get_file_content(repo_full_name, target_path)
                    if content:
                        trimmed = content[:2500]
                        sample_code_pieces.append(f"--- File: {target_path} ---\n{trimmed}")

        return {
            "file_tree": tree_summary or "Empty repository tree",
            "sample_code": "\n\n".join(sample_code_pieces) if sample_code_pieces else "No source code available",
            "detected_manifests": detected_manifests,
            "has_readme": has_readme,
            "total_files": len(file_paths)
        }

    async def push_file(self, repo_full_name: str, path: str, content: str, message: str) -> Dict[str, Any]:
        async with httpx.AsyncClient(base_url=self.base_url, headers=self.headers, timeout=10.0) as client:
            sha = None
            try:
                get_response = await self._get(client, f"/repos/{repo_full_name}/contents/{path}")
                sha = get_response.json().get("sha")
            except httpx.HTTPStatusError as e:
                if e.response.status_code != 404:
                    raise
            
            body = {
                "message": message,
                "content": base64.b64encode(content.encode('utf-8')).decode('utf-8')
            }
            if sha:
                body["sha"] = sha

            response = await client.put(f"/repos/{repo_full_name}/contents/{path}", json=body)
            response.raise_for_status()
            return response.json()

    async def delete_file(self, repo_full_name: str, path: str, message: str) -> Dict[str, Any]:
        async with httpx.AsyncClient(base_url=self.base_url, headers=self.headers, timeout=10.0) as client:
            try:
                get_response = await self._get(client, f"/repos/{repo_full_name}/contents/{path}")
                sha = get_response.json().get("sha")
            except httpx.HTTPStatusError as e:
                if e.response.status_code == 404:
                    return {"deleted": False, "message": f"{path} does not exist"}
                raise

            body = {
                "message": message,
                "sha": sha
            }
            response = await client.request("DELETE", f"/repos/{repo_full_name}/contents/{path}", json=body)
            response.raise_for_status()
            return response.json()

    async def remediate_repo(self, repo_full_name: str, action: str) -> Dict[str, Any]:
        if action in ("add_gitignore", "fix_all"):
            push_res = await self.push_file(
                repo_full_name=repo_full_name,
                path=".gitignore",
                content=STANDARD_GITIGNORE,
                message="fix(security): add standard .gitignore with secret exclusions"
            )
            commit_sha = push_res.get("commit", {}).get("sha")
            return {
                "remediated": True,
                "action_taken": "add_gitignore",
                "commit_sha": commit_sha,
                "message": "Successfully pushed standard .gitignore to repository."
            }
        elif action == "remove_env":
            del_res = await self.delete_file(
                repo_full_name=repo_full_name,
                path=".env",
                message="fix(security): remove committed .env secret file"
            )
            commit_sha = del_res.get("commit", {}).get("sha")
            return {
                "remediated": True,
                "action_taken": "remove_env",
                "commit_sha": commit_sha,
                "message": "Successfully removed .env file from repository."
            }
        return {
            "remediated": False,
            "action_taken": action,
            "commit_sha": None,
            "message": f"Action '{action}' not recognized."
        }

    async def scan_for_secrets(self, repo_full_name: str) -> Dict[str, Any]:
        tree_data = await self.get_repo_file_tree(repo_full_name)
        tree = tree_data.get("tree", [])
        
        has_gitignore = False
        has_env_file = False
        has_readme = False
        leaked_secrets = []
        
        extensions_to_scan = ('.py', '.js', '.ts', '.json', '.yml', '.yaml', '.txt', '.md')
        ignored_path_substrings = ('node_modules/', 'venv/', '.venv/', 'dist/', 'build/', 'vendor/', 'package-lock.json', '.min.js')
        candidate_files = []
        
        for item in tree:
            if item.get("type") != "blob":
                continue
                
            path = item.get("path", "")
            
            if '/' not in path and path.lower() in ('readme.md', 'readme.txt', 'readme'):
                has_readme = True
                
            if path == ".gitignore" or path.endswith("/.gitignore"):
                has_gitignore = True
            
            if path == ".env" or path.endswith("/.env"):
                has_env_file = True

            # Skip common generated and third-party directories
            if any(ign in path for ign in ignored_path_substrings):
                continue
                
            if path.endswith(extensions_to_scan) or "config" in path.lower() or "secret" in path.lower():
                candidate_files.append(path)

        # Prioritize files likely to contain secrets (e.g. env, config, secret, settings)
        def _score_path(p: str) -> int:
            p_lower = p.lower()
            if "secret" in p_lower or "cred" in p_lower or "key" in p_lower:
                return 0
            if "config" in p_lower or "setting" in p_lower or ".env" in p_lower:
                return 1
            if "/" not in p: # root-level files
                return 2
            return 3

        candidate_files.sort(key=_score_path)
        # Cap to top 30 candidate files to preserve GitHub API quotas and avoid timeouts
        for path in candidate_files[:30]:
            content = await self.get_file_content(repo_full_name, path)
            if content:
                lines = content.split('\n')
                for line_num, line in enumerate(lines, 1):
                    for pattern, description in SECRET_PATTERNS:
                        if re.search(pattern, line):
                            leaked_secrets.append({
                                "file": path,
                                "line": line_num,
                                "pattern": description
                            })
            await asyncio.sleep(0.05)
                
        return {
            "has_gitignore": has_gitignore,
            "has_env_file": has_env_file,
            "has_readme": has_readme,
            "leaked_secrets": leaked_secrets,
            "ai_issues": []
        }

    def calculate_health_score(self, repo: GithubRepo, scan: RepoScan) -> int:
        score = 100
        if not repo.has_readme:
            score -= 20
        if not scan.has_gitignore:
            score -= 10
        if scan.has_env_file:
            score -= 30
        if scan.leaked_secrets and len(scan.leaked_secrets) > 0:
            score -= (20 * len(scan.leaked_secrets))
        if scan.ai_issues and len(scan.ai_issues) > 0:
            score -= (5 * len(scan.ai_issues))
        return max(0, score)

github_service = GitHubService()
