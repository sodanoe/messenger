"""Reproducible local QA on isolated loopback services, never production."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import tarfile
import threading
import time
from urllib.request import build_opener, ProxyHandler, Request

from tests.local.guard import require_local_qa


ROOT = Path(__file__).resolve().parents[2]
PYTHON = sys.executable
POSTGRES_IMAGE = "messenger-postgres:19.0-r1"
REDIS_IMAGE = "messenger-redis:8.12.2-r1"
PROFILES = ("smoke", "fast", "browser", "extended", "coverage", "schema", "ops", "faults", "load", "browser-matrix", "rich-browser", "rich-browser-matrix", "upgrade", "security", "mutation", "postgres-baseline", "realtime-baseline")
COPY_ROOT_FILES = {"LICENSE", "THIRD_PARTY_NOTICES.md"}
COPY_DIRS = {"app", "alembic", "frontend", "tests", "docs", "examples", "deploy", ".github"}
OPENER = build_opener(ProxyHandler({}))


def snapshot(repo: Path, destination: Path) -> None:
    """Snapshot tracked and new source files, ignoring local environment/credentials/dependencies."""
    tracked = set(subprocess.check_output(["git", "ls-files", "-z"], cwd=repo).decode().split("\0")) - {""}
    new = set(subprocess.check_output(
        ["git", "ls-files", "--others", "--exclude-standard", "-z"], cwd=repo,
    ).decode().split("\0")) - {""}
    for name in sorted(tracked | new):
        path = Path(name)
        if path.is_absolute() or ".." in path.parts or (name in new and name not in COPY_ROOT_FILES and path.parts[0] not in COPY_DIRS):
            continue
        if any(part in {".env", ".venv", "node_modules", ".git", ".codex", ".aws"} for part in path.parts):
            continue
        if name in new and any(part.startswith(".env") for part in path.parts):
            continue
        source = repo / path
        if not source.exists():
            continue
        if source.is_symlink() or source.resolve() != source or not source.is_file():
            raise RuntimeError(f"Refusing linked/non-regular QA source: {name}")
        target = destination / path
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)


def run(command, cwd: Path, env: dict, log: Path, *, timeout: int = 1800) -> None:
    with log.open("w") as out:
        result = subprocess.run(command, cwd=cwd, env=env, stdout=out, stderr=subprocess.STDOUT, timeout=timeout)
    if result.returncode:
        # Logs contain only generated test credentials from the disposable stack.
        print("\n".join(log.read_text(errors="replace").splitlines()[-35:]), file=sys.stderr)
        raise RuntimeError(f"{Path(command[0]).name} failed ({result.returncode}); see {log}")
    print(f"PASS: {log.stem}", flush=True)
    if log.stem in {"pytest", "node-tests", "browser"}:
        print("\n".join(log.read_text(errors="replace").splitlines()[-4:]), flush=True)


def base_environment() -> dict:
    allowed = ("PATH", "HOME", "USER", "LOGNAME", "LANG", "LC_ALL", "LC_CTYPE", "TMPDIR", "TEMP",
               "XDG_RUNTIME_DIR", "SSL_CERT_FILE", "SSL_CERT_DIR", "REQUESTS_CA_BUNDLE", "PLAYWRIGHT_BROWSERS_PATH")
    env = {key: os.environ[key] for key in allowed if key in os.environ}
    env["PYTHONNOUSERSITE"] = "1"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return env


def docker_environment() -> dict:
    env = base_environment()
    cache = Path.home() / ".cache/messenger-local-qa/docker"
    if os.environ.get("DOCKER_CONFIG"):
        env["DOCKER_CONFIG"] = os.environ["DOCKER_CONFIG"]
    elif (cache / "cli-plugins/docker-compose").is_file():
        env["DOCKER_CONFIG"] = str(cache)
    # No remote Docker context, socket forwarding or inherited TCP target.
    requested = os.environ.get("DOCKER_HOST", "")
    if requested and requested not in ("unix:///var/run/docker.sock", "unix:///run/docker.sock"):
        raise RuntimeError("Local QA requires the default local Docker socket")
    env["DOCKER_HOST"] = "unix:///var/run/docker.sock"
    return env


def docker(env, *args, timeout=120) -> str:
    return subprocess.check_output(["docker", *args], env=env, timeout=timeout, text=True).strip()


def published_port(env, container, target) -> int:
    value = docker(env, "port", container, f"{target}/tcp")
    prefix = "127.0.0.1:"
    if not value.startswith(prefix) or not value[len(prefix):].isdigit():
        raise RuntimeError("Docker failed to publish a loopback-only port")
    return int(value[len(prefix):])


def wait_for(predicate, seconds=45) -> None:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(.25)
    raise RuntimeError("Disposable service did not become ready")


def stop(process) -> None:
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(15)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(5)


def new_socket():
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    sock.listen()
    return sock


def http_ready(url, process) -> bool:
    if process.poll() is not None:
        raise RuntimeError("Disposable API or browser server exited")
    try:
        with OPENER.open(url, timeout=1) as response:
            return response.status == 200
    except OSError:
        return False


@contextmanager
def stack(root: Path, source: Path, results: Path, *, coverage: bool, seed: int, faults: bool = False, realtime: bool = False, rich_write_enabled: bool = True):
    containers, processes, logs, sockets = [], [], [], []
    denv = docker_environment()
    docker(denv, "info", "--format", "{{.Name}}")
    run(["bash", "deploy/engines/build.sh", "--if-missing"], source, denv, results / "engine-build.log")
    prefix = "messenger-local-qa-" + secrets.token_hex(8)
    password = secrets.token_hex(24)
    nonce = secrets.token_hex(32)
    media = root / "media"
    media.mkdir()
    (root / ".qa-marker").write_text(nonce)
    env = base_environment()
    env.update({
        "PYTHONPATH": str(source), "ADMIN_USERNAME": "admin", "ADMIN_PASSWORD": secrets.token_hex(24),
        "JWT_SECRET": secrets.token_hex(32), "CRYPTO_KEY": secrets.token_hex(32), "COOKIE_SECURE": "false",
        "MEDIA_DIR": str(media), "OUTGOING_WEBHOOK_ALLOWED_HOSTS": "", "MESSENGER_LOCAL_QA": "1",
        "MESSENGER_LOCAL_QA_ROOT": str(root), "MESSENGER_LOCAL_QA_NONCE": nonce,
        "MESSENGER_QA_SEED": str(seed),
        "TOTP_ENROLLMENT_ENABLED": "true",  # disposable QA only
        "RICH_V1_WRITE_ENABLED": "true" if rich_write_enabled else "false",  # disposable QA only
        "WS_FACTOR_GATE_TELEMETRY": "true" if realtime or os.environ.get("MESSENGER_QA_WS_FACTOR_TELEMETRY") == "1" else "false",
    })
    for name in ("CHROMIUM_PATH",):
        if name in os.environ:
            env[name] = os.environ[name]
    if coverage:
        env["COVERAGE_FILE"] = str(results / ".coverage")
        config = results / "coverage.ini"
        config.write_text("[run]\nsigterm = true\nrelative_files = true\nsource = app\nbranch = true\n")
        env["COVERAGE_RCFILE"] = str(config)
    try:
        for name, image, port, args in (
            ("db", POSTGRES_IMAGE, 5432, ["-e", "POSTGRES_USER=messenger", "-e", "POSTGRES_DB=messenger",
                                        "-e", f"POSTGRES_PASSWORD={password}"]),
            ("redis", REDIS_IMAGE, 6379, []),
        ):
            cid = docker(denv, "run", "--rm", "-d", "--pull", "never", "--name", f"{prefix}-{name}", "--label",
                         f"org.messenger.local-qa={prefix}", "-p", f"127.0.0.1::{port}", *args, image)
            containers.append(cid)
        db_port = published_port(denv, containers[0], 5432)
        redis_port = published_port(denv, containers[1], 6379)
        env.update({
            "DATABASE_URL": f"postgresql+asyncpg://messenger:{password}@127.0.0.1:{db_port}/messenger",
            "REDIS_URL": f"redis://127.0.0.1:{redis_port}/0",
        })
        def pg_ready():
            return subprocess.run(["docker", "exec", containers[0], "pg_isready", "-U", "messenger", "-d", "messenger"],
                                  env=denv, capture_output=True, timeout=5).returncode == 0
        wait_for(pg_ready)
        def redis_ready():
            return subprocess.run(["docker", "exec", containers[1], "redis-cli", "ping"],
                                  env=denv, capture_output=True, timeout=5).returncode == 0
        wait_for(redis_ready)
        run([PYTHON, "-m", "app.scripts.bootstrap_db"], source, env, results / "bootstrap.log")
        control = None
        def add_proxy(name, upstream):
            with new_socket() as sock:
                listen_port=sock.getsockname()[1]
            body=json.dumps({"name":name,"listen":f"127.0.0.1:{listen_port}",
                             "upstream":f"127.0.0.1:{upstream}","enabled":True}).encode()
            request=Request(control+"/proxies",data=body,headers={"Content-Type":"application/json"},method="POST")
            with OPENER.open(request,timeout=5) as response:
                if response.status not in (200,201):
                    raise RuntimeError("Could not provision QA-only proxy")
            return listen_port
        if faults:
            tool=Path.home()/".cache/messenger-local-qa/bin/toxiproxy-server"
            if not tool.is_file():
                raise RuntimeError("Install the pinned toxiproxy-server with tests.local.install_tools")
            with new_socket() as sock:
                control_port=sock.getsockname()[1]
            control=f"http://127.0.0.1:{control_port}"
            log=(results/"toxiproxy.log").open("w")
            logs.append(log)
            process=subprocess.Popen([str(tool),"-host","127.0.0.1","-port",str(control_port)],
                                     cwd=source,env=env,stdout=log,stderr=subprocess.STDOUT)
            processes.append(process)
            wait_for(lambda:http_ready(control+"/version",process))
            pg_proxy=add_proxy("postgres",db_port)
            redis_proxy=add_proxy("redis",redis_port)
            env["DATABASE_URL"]=f"postgresql+asyncpg://messenger:{password}@127.0.0.1:{pg_proxy}/messenger"
            env["REDIS_URL"]=f"redis://127.0.0.1:{redis_proxy}/0"
            env["MESSENGER_QA_TOXI_URL"]=control
            if realtime:
                receiver_redis=add_proxy("redis_receiver",redis_port)
                env["MESSENGER_RT_RECEIVER_REDIS_URL"]=f"redis://127.0.0.1:{receiver_redis}/0"
        api_processes = []
        def launch_apis(code: Path, phase: str):
            env["PYTHONPATH"]=str(code)
            current_sockets=[new_socket() for _ in range(2)]
            sockets.extend(current_sockets)
            ports=[sock.getsockname()[1] for sock in current_sockets]
            env["BASE_URL"]=f"http://127.0.0.1:{ports[0]}/api/v1"
            env["SECOND_BASE_URL"]=f"http://127.0.0.1:{ports[1]}/api/v1"
            require_local_qa(env)
            for index,(sock,port) in enumerate(zip(current_sockets,ports,strict=True),1):
                log=(results/f"{phase}-api{index}.log").open("w")
                logs.append(log)
                args=[PYTHON,"-m","coverage","run","--parallel-mode","--branch","--source=app","-m"] if coverage else [PYTHON,"-m"]
                worker_env=dict(env)
                if realtime and index==2:
                    worker_env["REDIS_URL"]=env["MESSENGER_RT_RECEIVER_REDIS_URL"]
                process=subprocess.Popen([*args,"uvicorn","app.main:app","--fd",str(sock.fileno())],
                                         cwd=code,env=worker_env,stdout=log,stderr=subprocess.STDOUT,pass_fds=(sock.fileno(),))
                processes.append(process)
                api_processes.append(process)
                sock.close()
                wait_for(lambda:http_ready(f"http://127.0.0.1:{port}/health/ready",process))
            env["MESSENGER_QA_API_PIDS"]=",".join(str(process.pid) for process in api_processes)
            return ports

        ports=launch_apis(source,"initial")
        env["MESSENGER_QA_DB_CONTAINER"]=containers[0]
        env["MESSENGER_QA_REDIS_CONTAINER"]=containers[1]
        if faults:
            proxy_port=add_proxy("client_api",ports[0])
            env["MESSENGER_QA_PROXY_API_URL"]=f"http://127.0.0.1:{proxy_port}/api/v1"
            if realtime:
                receiver_port=add_proxy("receiver_api",ports[1])
                env["MESSENGER_RT_BROWSER_API_URL"]=f"http://127.0.0.1:{receiver_port}/api/v1"
        print("PASS: isolated PostgreSQL, Redis and two API workers ready",flush=True)

        def upgrade(code: Path, *, restart_only: bool = False):
            if faults or coverage:
                raise RuntimeError("The upgrade lifecycle must run separately from fault injection and coverage")
            for process in api_processes:
                stop(process)
            api_processes.clear()
            env["PYTHONPATH"]=str(code)
            if not restart_only:
                run([PYTHON,"-m","alembic","upgrade","head"],code,env,results/"upgrade-migrations.log")
            launch_apis(code,"browser-legacy" if restart_only else "upgraded")
            return env

        yield env, upgrade
    finally:
        for sock in sockets:
            sock.close()
        for process in reversed(processes):
            stop(process)
        for log in logs:
            log.close()
        for cid in reversed(containers):
            # IDs returned by this invocation only; never prune Docker.
            try:
                subprocess.run(["docker", "rm", "-fv", cid], env=denv, capture_output=True, timeout=30)
            except (OSError, subprocess.TimeoutExpired) as exc:
                print(f"WARNING: disposable container cleanup failed for {cid[:12]}: {type(exc).__name__}", file=sys.stderr)
        try:
            (root / ".qa-marker").unlink()
        except FileNotFoundError:
            pass


def require_browser_rich_mode(env: dict, expected: bool) -> None:
    require_local_qa(env)
    if env.get("RICH_V1_WRITE_ENABLED") != ("true" if expected else "false"):
        raise RuntimeError("Browser suite and isolated rich-write flag disagree")
    # Prove both actual running workers, not merely the requested environment.
    for name in ("BASE_URL", "SECOND_BASE_URL"):
        with OPENER.open(env[name].rstrip("/") + "/capabilities", timeout=5) as response:
            capability = json.load(response)
        if capability.get("rich_v1_write_enabled") is not expected:
            raise RuntimeError("Actual disposable API capability disagrees with browser suite")


def client_checks(source: Path, env: dict, results: Path, *, browser: bool = False, matrix: bool = False, rich_browser: bool = False, rich_matrix: bool = False) -> None:
    run_browser = browser or matrix or rich_browser or rich_matrix
    expected_rich = rich_browser or rich_matrix
    if run_browser:
        require_browser_rich_mode(env, expected_rich)
    web = source / "frontend"
    run(["npm", "ci", "--legacy-peer-deps", "--no-audit", "--no-fund"], web, env, results / "npm-ci.log")
    run(["node", "--experimental-vm-modules",
         "--import", "data:text/javascript,if(!Promise.withResolvers)Promise.withResolvers=function(){let resolve,reject;const promise=new Promise((a,b)=>{resolve=a;reject=b});return{promise,resolve,reject}}",
         "--test",
         *[str(p) for p in sorted((source / "tests/client").glob("*.test.mjs"))]],
        source, env, results / "node-tests.log")
    run(["npm", "run", "lint"], web, env, results / "eslint.log")
    run(["npm", "run", "build"], web, env, results / "frontend-build.log")
    if not run_browser:
        return
    with new_socket() as sock:
        port = sock.getsockname()[1]
    build_env = {**env, "VITE_PROXY_TARGET": env["BASE_URL"].removesuffix("/api/v1"),
                 "WEB_URL": f"http://127.0.0.1:{port}"}
    if run_browser:
        # The full legacy suite also exercises accessibility in dedicated UI
        # polish scenarios. Provide the same pinned axe artifact and evidence
        # directory to every browser profile, rather than inheriting host env.
        axe = Path.home()/".cache/messenger-local-qa/npm/node_modules/axe-core/axe.min.js"
        if not axe.is_file():
            raise RuntimeError("Install pinned local axe-core to run browser QA")
        build_env["QA_VISUAL_AXE"] = str(axe)
        build_env["MESSENGER_QA_RESULTS"] = str(results)
        if rich_matrix:
            build_env["QA_RICH_MATRIX"] = "1"
            local_lib = Path.home()/".cache/messenger-local-qa/webkit-libs/root/usr/lib/x86_64-linux-gnu"
            if local_lib.is_dir():
                build_env["LD_LIBRARY_PATH"] = str(local_lib)
    with (results / "web.log").open("w") as log:
        process = subprocess.Popen(["node", "node_modules/vite/bin/vite.js", "preview", "--host", "127.0.0.1",
                                    "--port", str(port), "--strictPort"], cwd=web, env=build_env,
                                   stdout=log, stderr=subprocess.STDOUT)
        try:
            wait_for(lambda: http_ready(build_env["WEB_URL"] + "/version.json", process))
            if matrix:
                browser_env={**build_env,"MESSENGER_QA_RESULTS":str(results)}
                local_lib=Path.home()/".cache/messenger-local-qa/webkit-libs/root/usr/lib/x86_64-linux-gnu"
                if local_lib.is_dir():
                    browser_env["LD_LIBRARY_PATH"]=str(local_lib)
                run([PYTHON,"-m","tests.local.browser_matrix"],source,browser_env,results/"browser-matrix.log")
            else:
                suite = "rich" if expected_rich else "all"
                log_name = "rich-browser-matrix.log" if rich_matrix else "rich-browser.log" if rich_browser else "browser.log"
                run([PYTHON, "-m", "tests.browser", "--suite", suite, "--reset-isolated-login-counters"],
                    source, build_env, results / log_name)
        finally:
            stop(process)



def realtime_client_checks(source: Path, env: dict, results: Path, *, rounds: int, healthy: int) -> None:
    """One real browser behind receiver-worker proxy; no broad client suite."""
    require_local_qa(env)
    web = source / "frontend"
    run(["npm", "ci", "--legacy-peer-deps", "--no-audit", "--no-fund"], web, env, results / "npm-ci.log")
    run(["npm", "run", "build"], web, env, results / "frontend-build.log")
    with new_socket() as sock:
        port = sock.getsockname()[1]
    build_env = {**env, "VITE_PROXY_TARGET": env["MESSENGER_RT_BROWSER_API_URL"].removesuffix("/api/v1"),
                 "WEB_URL": f"http://127.0.0.1:{port}", "MESSENGER_REALTIME_BASELINE": "1"}
    with (results / "web.log").open("w") as log:
        process = subprocess.Popen(["node", "node_modules/vite/bin/vite.js", "preview", "--host", "127.0.0.1",
                                    "--port", str(port), "--strictPort"], cwd=web, env=build_env,
                                   stdout=log, stderr=subprocess.STDOUT)
        try:
            wait_for(lambda: http_ready(build_env["WEB_URL"] + "/version.json", process))
            run([PYTHON, "-m", "tests.local.realtime_baseline", "--rounds", str(rounds),
                 "--healthy-samples", str(healthy), "--report", str(results / "realtime-baseline.json")],
                source, build_env, results / "realtime-baseline.log", timeout=900)
        finally:
            stop(process)


@contextmanager
def resource_samples(env: dict, results: Path):
    """Collect aggregate local CPU/RSS and PostgreSQL wait counts, no query text."""
    stop_event=threading.Event()
    denv=docker_environment()
    ids=[env["MESSENGER_QA_DB_CONTAINER"],env["MESSENGER_QA_REDIS_CONTAINER"]]
    pids=env.get("MESSENGER_QA_API_PIDS","")
    report=results/"resources.jsonl"
    def sample():
        with report.open("w") as out:
            while not stop_event.is_set():
                data={"epoch":time.time()}
                try:
                    output=docker(denv,"stats","--no-stream","--format","{{json .}}",*ids,timeout=8)
                    data["containers"]=[json.loads(line) for line in output.splitlines() if line.strip()]
                    if pids:
                        ps=subprocess.run(["ps","-o","pid=,%cpu=,rss=","-p",pids],capture_output=True,text=True,timeout=3)
                        data["api_processes"]=[{"pid":int(pid),"cpu_pct":float(cpu),"rss_kib":int(rss)}
                                               for pid,cpu,rss in (line.split() for line in ps.stdout.splitlines())]
                    sql="SELECT coalesce(wait_event_type,'none'), count(*) FROM pg_stat_activity WHERE datname=current_database() GROUP BY wait_event_type ORDER BY 1"
                    data["postgres_waits"]=docker(denv,"exec",ids[0],"psql","-U","messenger","-d","messenger","-Atc",sql,timeout=5).splitlines()
                except (OSError,ValueError,subprocess.SubprocessError) as exc:
                    data["sample_error"]=type(exc).__name__
                out.write(json.dumps(data)+"\n")
                out.flush()
                stop_event.wait(5)
    thread=threading.Thread(target=sample,daemon=True)
    thread.start()
    try:
        yield
    finally:
        stop_event.set()
        thread.join(timeout=20)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile", choices=PROFILES)
    parser.add_argument("--results", type=Path, default=ROOT / ".qa-results")
    parser.add_argument("--seed", type=int, default=None, help="Reproduce pytest and Hypothesis generation")
    parser.add_argument("--load-max", type=int, choices=(3,10,25,50,100), default=10)
    parser.add_argument("--load-smoke", action="store_true", help="Short load sanity check, not a performance baseline")
    parser.add_argument("--from-ref", help="Previous local Git commit/tag for the real upgrade profile")
    parser.add_argument("--scan-images",action="store_true",help="Also build and scan disposable Docker images with security profile")
    parser.add_argument("--pg-messages", type=int, choices=(1000, 10000, 100000, 500000), default=10000)
    parser.add_argument("--pg-chats", type=int, choices=(20, 100, 250, 500, 1000), default=100)
    parser.add_argument("--pg-distribution", choices=("balanced", "skewed"), default="balanced")
    parser.add_argument("--pg-samples", type=int, choices=(3, 5, 10, 15), default=10)
    parser.add_argument("--pg-query-study", action="store_true", help="Bounded prepared-plan and denied HTTP diagnosis")
    parser.add_argument("--rt-rounds", type=int, choices=(1,3,5), default=3)
    parser.add_argument("--rt-healthy-samples", type=int, choices=(3,10,15), default=10)
    args = parser.parse_args()
    if args.profile == "postgres-baseline" and args.pg_messages < args.pg_chats * 10:
        parser.error("postgres-baseline requires at least ten messages per chat")
    if args.pg_query_study and (args.profile != "postgres-baseline" or args.pg_samples not in (10,15)
                                or args.pg_messages > 100000 or args.pg_chats > 250):
        parser.error("--pg-query-study requires postgres-baseline, 10/15 samples, <=100k messages/250 chats")
    seed = args.seed if args.seed is not None else int(os.environ.get("MESSENGER_QA_SEED", secrets.randbits(64)))
    args.results.mkdir(parents=True, exist_ok=True)
    results = Path(tempfile.mkdtemp(prefix="run-", dir=args.results.resolve()))
    print(f"Local QA seed: {seed}; artifacts: {results}", flush=True)
    with tempfile.TemporaryDirectory(prefix="messenger-local-qa-") as tmp:
        root = Path(tmp)
        source = root / "source"
        source.mkdir()
        snapshot(ROOT, source)
        revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
        (results / "run.json").write_text(json.dumps({"revision": revision, "profile": args.profile, "seed": seed}, indent=2))
        if args.profile == "mutation":
            tool=Path.home()/".cache/messenger-local-qa/mutation-venv/bin/mutmut"
            if not tool.is_file():
                raise RuntimeError("Install tests/local/requirements-mutation.txt in the separate mutation venv")
            config=source/"pyproject.toml"
            # Scratch snapshot only; never mutate the user's checkout.
            if config.exists():
                raise RuntimeError("Mutation config already exists; explicitly review its scope first")
            config.write_text("""[tool.mutmut]
source_paths = ["app"]
only_mutate = ["app/core/server_roles.py"]
pytest_add_cli_args_test_selection = ["tests/unit/test_role_invariants.py"]
use_setproctitle = false
""")
            env=base_environment()
            env["PATH"]=str(tool.parent)+os.pathsep+env.get("PATH","")
            run([str(tool),"run"],source,env,results/"mutation.log",timeout=600)
            run([str(tool),"results"],source,env,results/"mutation-results.log",timeout=60)
            summary=(results/"mutation-results.log").read_text()
            print(summary,flush=True)
            survivors=[line.strip().split(": survived",1)[0] for line in summary.splitlines() if ": survived" in line]
            for index,mutant in enumerate(survivors[:10],1):
                run([str(tool),"show",mutant],source,env,results/f"mutation-survivor-{index}.log",timeout=60)
            return
        if args.profile == "security":
            from tests.local.security_scan import scan
            scan(source,ROOT,results,base_environment(),docker_environment(),images=args.scan_images)
            return
        if args.profile == "ops":
            env = {**docker_environment(), "PYTHON": PYTHON}
            docker(env, "compose", "version")
            for script in ("install_smoke.sh", "backup_restore_smoke.sh"):
                run(["bash", f"tests/ops/{script}"], source, env, results / f"{script}.log")
            return
        coverage = args.profile == "coverage"
        start_source=source
        if args.profile=="upgrade":
            if not args.from_ref:
                parser.error("upgrade requires --from-ref with a previous local Git commit")
            previous=subprocess.check_output(["git","rev-parse","--verify",args.from_ref+"^{commit}"],cwd=ROOT,text=True).strip()
            if previous==revision or subprocess.run(["git","merge-base","--is-ancestor",previous,revision],cwd=ROOT).returncode:
                raise RuntimeError("Upgrade source must be a previous ancestor commit")
            start_source=root/"previous"
            start_source.mkdir()
            archive=root/"previous.tar"
            with archive.open("wb") as stream:
                subprocess.run(["git","archive",previous],cwd=ROOT,stdout=stream,check=True)
            with tarfile.open(archive) as tar:
                tar.extractall(start_source,filter="data")
            for filename in ("requirements.txt","requirements.lock"):
                if (start_source/filename).read_bytes() != (source/filename).read_bytes():
                    raise RuntimeError("Previous release dependency lock differs; use separately built versioned images")
            if (start_source/".env").exists():
                raise RuntimeError("Refusing a previous source containing a real environment file")
            (results/"upgrade-commits.json").write_text(json.dumps({"from":previous,"to":revision}))
        with stack(root,start_source,results,coverage=coverage,seed=seed,
                   faults=args.profile in ("faults","realtime-baseline"),
                   realtime=args.profile=="realtime-baseline",
                   rich_write_enabled=args.profile!="browser-matrix") as session:
            env,upgrade=session
            if args.profile=="upgrade":
                from tests.local.upgrade import seed_previous, verify_upgraded
                fixture=seed_previous(env)
                upgraded=upgrade(source)
                verify_upgraded(upgraded,fixture)
                print("PASS: real previous-release upgrade preserves history, ACL, media and read state",flush=True)
                return
            if args.profile == "postgres-baseline":
                require_local_qa(env)
                env["MESSENGER_PG_BASELINE"] = "1"
                run([PYTHON, "-m", "tests.local.postgres_baseline",
                     "--messages", str(args.pg_messages), "--chats", str(args.pg_chats),
                     "--distribution", args.pg_distribution, "--samples", str(args.pg_samples),
                     "--report", str(results / "postgres-baseline.json"),
                     *(["--query-study"] if args.pg_query_study else [])],
                    source, env, results / "postgres-baseline.log", timeout=1800)
                print(f"PASS: PostgreSQL diagnostic baseline: {results / 'postgres-baseline.json'}", flush=True)
                return
            if args.profile == "realtime-baseline":
                realtime_client_checks(source,env,results,rounds=args.rt_rounds,healthy=args.rt_healthy_samples)
                print(f"PASS: realtime baseline: {results / 'realtime-baseline.json'}",flush=True)
                return
            if args.profile == "browser-matrix":
                client_checks(source,env,results,matrix=True)
                return
            if args.profile in ("rich-browser", "rich-browser-matrix"):
                client_checks(source,env,results,rich_browser=args.profile=="rich-browser",
                              rich_matrix=args.profile=="rich-browser-matrix")
                return
            if args.profile == "load":
                tool=Path.home()/".cache/messenger-local-qa/bin/k6"
                if not tool.is_file():
                    raise RuntimeError("Install the pinned k6 with tests.local.install_tools")
                env.update({"MESSENGER_LOAD_MAX":str(args.load_max),"MESSENGER_LOAD_SMOKE":"1" if args.load_smoke else "0"})
                require_local_qa(env)
                with resource_samples(env,results):
                    run([str(tool),"run","--no-usage-report","--summary-export",str(results/"k6-summary.json"),
                         "tests/local/highload/messenger.js"],source,env,results/"k6.log")
                print((results/"k6.log").read_text(errors="replace").split("THRESHOLDS")[-1][-3000:],flush=True)
                return
            if args.profile == "smoke":
                cases = ["tests/unit/test_api_versioning.py", "tests/integration/identity/test_auth.py"]
            elif args.profile == "schema":
                cases = ["--local-qa", f"--hypothesis-seed={seed}", "tests/local/test_schema_contracts.py"]
            elif args.profile == "extended":
                cases = ["--local-qa", f"--hypothesis-seed={seed}", "tests/local"]
            elif args.profile == "faults":
                cases = ["--local-qa", "tests/local/test_faults.py"]
            else:
                cases = ["tests"]
            command = [PYTHON, "-m", "coverage", "run", "--parallel-mode", "--branch", "--source=app",
                       "-m", "pytest"] if coverage else [PYTHON, "-m", "pytest"]
            run([*command, "-q", "--tb=short", *cases], source, env, results / "pytest.log")
            if args.profile in ("fast", "browser"):
                if args.profile == "browser":
                    # Python always proves the rich write paths ON. Restart
                    # the same disposable image with writes OFF only for the
                    # existing Markdown-specific real browser regressions.
                    env["RICH_V1_WRITE_ENABLED"] = "false"
                    upgrade(source, restart_only=True)
                client_checks(source, env, results, browser=args.profile == "browser")
        if coverage:
            env = {**base_environment(), "COVERAGE_FILE": str(results / ".coverage"),
                   "COVERAGE_RCFILE": str(results / "coverage.ini")}
            data_files = list(results.glob(".coverage.*"))
            if len(data_files) < 3:
                raise RuntimeError(f"Coverage must include pytest and both API workers; found {len(data_files)} files")
            run([PYTHON, "-m", "coverage", "combine"], source, env, results / "coverage-combine.log")
            run([PYTHON, "-m", "coverage", "report", "--show-missing"], source, env, results / "coverage-report.log")
            run([PYTHON, "-m", "coverage", "xml", "-o", str(results / "coverage.xml")],
                source, env, results / "coverage-xml.log")
    print(f"PASS: local QA {args.profile}; results: {results}")


if __name__ == "__main__":
    # SIGTERM from CI or a user stop still runs context-manager cleanup.
    signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(KeyboardInterrupt()))
    main()
