"""Read-only dependency, source, image and secret scans; reports stay local."""
import json
from pathlib import Path
import secrets
import subprocess
import sys


def report_run(command, cwd, env, output, *, timeout=900, stdout_json=False):
    """Continue other scanners after findings; distinguish tool failure in report."""
    stdout_path=output if stdout_json else output.with_suffix(output.suffix+".log")
    stderr_path=output.with_suffix(output.suffix+".stderr")
    try:
        with stdout_path.open("w") as out, stderr_path.open("w") as err:
            result=subprocess.run(command,cwd=cwd,env=env,stdout=out,stderr=err,timeout=timeout)
        code=result.returncode
    except (OSError,subprocess.TimeoutExpired):
        return {"status":"tool_error","exit":None,"report":output.name}
    try:
        value=json.loads(output.read_text())
    except (OSError,ValueError):
        return {"status":"tool_error","exit":code,"report":output.name}
    if isinstance(value,dict) and value.get("error"):
        return {"status":"tool_error","exit":code,"report":output.name}
    return {"status":"clean" if code==0 else "findings" if code==1 else "tool_error",
            "exit":code,"report":output.name}


def scan(source: Path, repo: Path, results: Path, env: dict, docker_env: dict, *, images: bool):
    tools=Path.home()/'.cache/messenger-local-qa/bin'
    for tool in ('gitleaks','trivy'):
        if not (tools/tool).is_file():
            raise RuntimeError(f"Install pinned {tool} via tests.local.install_tools")
    checks={}
    pip_report=results/'pip-audit.json'
    checks["pip-audit"]=report_run([sys.executable,'-m','pip_audit','-r','requirements.txt',
        '--format','json','--output',str(pip_report)],source,env,pip_report)
    npm_report=results/'npm-audit.json'
    checks["npm-audit"]=report_run(['npm','audit','--json'],source/'frontend',env,npm_report,stdout_json=True)
    leaks=results/'gitleaks-redacted.json'
    checks["gitleaks"]=report_run([str(tools/'gitleaks'),'git','--redact=100','--report-format','json',
        '--report-path',str(leaks),'--exit-code','1',str(repo)],source,env,leaks)
    trivy=results/'trivy-fs.json'
    trivy_cmd=[str(tools/'trivy'),'fs','--scanners','vuln,misconfig,secret','--format','json',
               '--output',str(trivy),'--exit-code','1','--timeout','10m',str(source)]
    checks["trivy-fs"]=report_run(trivy_cmd,source,env,trivy)
    typing=results/'pyright.json'
    checks["pyright"]=report_run([sys.executable,'-m','pyright','--outputjson','app'],source,env,typing,stdout_json=True)
    if images:
        for name,context,build_options in (
            ("backend",source,[]),("frontend",source/'frontend',[]),
            ("postgres",source/'deploy/engines',['--no-cache','-f','Postgres.Dockerfile']),
            ("redis",source/'deploy/engines',['--no-cache','-f','Redis.Dockerfile']),
        ):
            tag='messenger-local-qa-scan-'+name+':'+secrets.token_hex(8)
            log=results/f'build-{name}.log'
            try:
                with log.open('w') as stream:
                    subprocess.run(['docker','build','--label','org.messenger.local-qa=scan',*build_options,'-t',tag,'.'],
                                    cwd=context,env=docker_env,stdout=stream,stderr=subprocess.STDOUT,
                                    timeout=1200,check=True)
                output=results/f'trivy-image-{name}.json'
                checks[f"trivy-image-{name}"]=report_run([str(tools/'trivy'),'image','--image-src','docker',
                    '--scanners','vuln,secret','--format','json','--output',str(output),'--exit-code','1',
                    '--timeout','10m',tag],source,docker_env,output)
            except (OSError,subprocess.SubprocessError):
                checks[f"trivy-image-{name}"]={"status":"tool_error","report":log.name}
            finally:
                subprocess.run(['docker','image','rm',tag],env=docker_env,capture_output=True,timeout=30)
    (results/'security-summary.json').write_text(json.dumps(checks,indent=2))
    for name,value in checks.items():
        print(f"{name}: {value['status']} — {value['report']}",flush=True)
    if any(v["status"]=="tool_error" for v in checks.values()):
        raise RuntimeError("One or more scanners did not produce a valid report")
    if any(v["status"]=="findings" for v in checks.values()):
        raise RuntimeError("Security/type findings require review; see local reports (do not publish raw secrets)")
