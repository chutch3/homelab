"""Testcontainers lifecycle for disposable Authentik validation, never a Swarm deploy."""
from contextlib import ExitStack
from datetime import datetime, timedelta, timezone
import io
import json
import os
import re
from pathlib import Path
import secrets
import tarfile
import time
from uuid import uuid4

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from testcontainers.core.container import DockerContainer
from testcontainers.core.image import DockerImage
from testcontainers.core.network import Network
import yaml

from blueprint_data import load_blueprint, resolve_url


HERE = Path(__file__).resolve().parent
BLUEPRINT = HERE.parent / "blueprints/forward-auth-applications.yaml"
LABEL = "io.homelab.authentik-rehearsal"


def certificate():
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Authentik rehearsal only")])
    now = datetime.now(timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(subject).issuer_name(subject)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(minutes=1)).not_valid_after(now + timedelta(days=1))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName("*.example.test")]), critical=False)
            .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
            .sign(key, hashes.SHA256()))
    return cert.public_bytes(serialization.Encoding.PEM), key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())


def put_files(container, files):
    """Transfer bytes through Docker's API; no host paths or shared storage mounts."""
    stream = io.BytesIO()
    with tarfile.open(fileobj=stream, mode="w") as archive:
        for path, data in files.items():
            if isinstance(data, str):
                data = data.encode()
            entry = tarfile.TarInfo(path.lstrip("/"))
            entry.size = len(data)
            entry.mode = 0o600
            entry.uid = 1000
            entry.gid = 1000
            if path.endswith((".yaml", ".py", ".crt")):
                entry.mode = 0o644
            archive.addfile(entry, io.BytesIO(data))
    container.get_wrapped_container().put_archive("/", stream.getvalue())


class AuthentikLab:
    def __init__(self):
        endpoint = os.environ.get("AUTHENTIK_TEST_DOCKER_HOST")
        if not endpoint:
            raise RuntimeError("Set AUTHENTIK_TEST_DOCKER_HOST explicitly; Docker context defaults are not used")
        # Set before constructing Testcontainers clients, including its resource reaper.
        os.environ["DOCKER_HOST"] = endpoint
        os.environ.pop("DOCKER_CONTEXT", None)
        self.stack = ExitStack()
        self.run_id = uuid4().hex[:12]
        self.containers = {}
        self.secrets = []
        self.results = {}

    def start(self, role, image, *, command=None, env=None, memory="256m", aliases=(), **kwargs):
        container = DockerContainer(
            image, command=command, env=env, network=self.network,
            network_aliases=[role, *aliases], name=f"ak-rehearsal-{self.run_id}-{role}",
            labels={LABEL: self.run_id, "traefik.enable": "false"},
            mem_limit=memory, nano_cpus=1_000_000_000, **kwargs,
        )
        self.containers[role] = container
        return self.stack.enter_context(container)

    def execute(self, container, argv, environment=None, user=None):
        result = container.get_wrapped_container().exec_run(argv, environment=environment, user=user)
        text = re.sub(r"\x1b\[[0-9;]*m", "", result.output.decode(errors="replace"))
        if result.exit_code:
            # Do not propagate raw bootstrap logs or generated credentials into pytest output.
            safe_lines = [line for line in text.splitlines()
                          if re.match(r"^(?:[a-zA-Z_]+\.)*[a-zA-Z_]*(?:Error|Exception):", line)]
            if not safe_lines:
                for line in text.splitlines():
                    try:
                        event = json.loads(line)
                    except (ValueError, TypeError):
                        continue
                    if isinstance(event, dict) and "event" in event:
                        safe_lines.append(str(event["event"]))
            safe_lines = [re.sub(r"https?://\S+", "[URL omitted]", line) for line in safe_lines]
            for secret in self.secrets:
                safe_lines = [line.replace(secret, "[redacted]") for line in safe_lines]
            raise RuntimeError(f"Container command failed ({result.exit_code}): " + " ".join(safe_lines))
        return text

    def result(self, container, argv, environment=None):
        text = self.execute(container, argv, environment)
        for line in reversed(text.splitlines()):
            if line.startswith("REHEARSAL_RESULT="):
                return json.loads(line.split("=", 1)[1])
        raise RuntimeError("Container command did not return a rehearsal result")

    def manage(self, action):
        return self.result(self.server, ["ak", "shell", "-c",
            "exec(open('/tmp/manage_lab.py').read())"], {"LAB_ACTION": action})

    def client(self, action):
        result = self.result(self.browser, ["python", "/tmp/client_checks.py", action])
        self.results[action] = result
        return result

    def wait_ready(self):
        deadline = time.monotonic() + 300
        command = ["python", "-c", "import urllib.request; urllib.request.urlopen('http://server:9000/-/health/ready/', timeout=3)"]
        while time.monotonic() < deadline:
            if self.browser.get_wrapped_container().exec_run(command).exit_code == 0:
                return
            time.sleep(3)
        raise RuntimeError("Disposable Authentik server did not become ready")

    def __enter__(self):
        try:
            self.network = self.stack.enter_context(Network(docker_network_kw={
                "internal": True, "labels": {LABEL: self.run_id},
            }))
            password = secrets.token_urlsafe(32)
            secret_key = secrets.token_urlsafe(48)
            self.secrets.extend([password, secret_key])
            self.start("database", "postgres:16-alpine", memory="512m", env={
                "POSTGRES_USER": "authentik", "POSTGRES_PASSWORD": password, "POSTGRES_DB": "ak_rehearsal",
            })
            self.start("redis", "redis:7-alpine", command="redis-server --save '' --appendonly no", memory="128m")
            env = {
                "AUTHENTIK_REHEARSAL": "disposable", "REHEARSAL_PASSWORD": password,
                "AUTHENTIK_POSTGRESQL__HOST": "database", "AUTHENTIK_POSTGRESQL__NAME": "ak_rehearsal",
                "AUTHENTIK_POSTGRESQL__USER": "authentik", "AUTHENTIK_POSTGRESQL__PASSWORD": password,
                "AUTHENTIK_REDIS__HOST": "redis", "AUTHENTIK_SECRET_KEY": secret_key,
                "AUTHENTIK_ERROR_REPORTING__ENABLED": "false", "AUTHENTIK_LOG_LEVEL": "warning",
                "AUTHENTIK_DISABLE_UPDATE_CHECK": "true",
                "BASE_DOMAIN": "example.test",
            }
            self.server = self.start("server", "authentik/server:2026.5.2@sha256:3ddf09bbf69ded6a9634ecd753a01608d477f811e99bb5ffe9fc2ef7ad1c6581", command="server", env=env, memory="1536m")
            self.worker = self.start("worker", "authentik/server:2026.5.2@sha256:3ddf09bbf69ded6a9634ecd753a01608d477f811e99bb5ffe9fc2ef7ad1c6581", command="worker", env=env, memory="1536m")
            browser_image = self.stack.enter_context(DockerImage(
                path=str(HERE / "fixtures/browser"), tag=f"ak-rehearsal-browser:{self.run_id}", clean_up=True))
            self.browser = self.start("browser", str(browser_image), memory="1536m", shm_size="256m")
            self.wait_ready()
            put_files(self.server, {"/tmp/manage_lab.py": (HERE / "fixtures/manage_lab.py").read_bytes(),
                                    "/tmp/native-blueprint.yaml": BLUEPRINT.read_bytes()})
            config = self.manage("seed")
            config["human_password"] = password
            self.secrets.append(config["outpost_token"])
            self.secrets.extend(user["password"] for user in config["users"].values())
            cert, key = certificate()
            self.start("backend", "python:3.12-alpine", memory="64m", command=[
                "python", "-c", "from http.server import BaseHTTPRequestHandler,HTTPServer\n"
                "class Handler(BaseHTTPRequestHandler):\n"
                " def do_GET(self):\n"
                "  self.send_response(200); self.end_headers(); self.wfile.write(b'dashboard-rehearsal-backend')\n"
                " def log_message(self,*args): pass\n"
                "HTTPServer(('0.0.0.0',8080),Handler).serve_forever()",
            ])
            self.proxy = self.start("proxy", "authentik/proxy:2026.5.2@sha256:954fbd562282b46b6c646b0e50bf069d7e31c1139098e44f92eb7d63336c07f8", env={
                "AUTHENTIK_HOST": "http://server:9000", "AUTHENTIK_HOST_BROWSER": "https://auth.example.test",
                "AUTHENTIK_INSECURE": "true", "AUTHENTIK_TOKEN": config["outpost_token"],
            }, memory="384m", shm_size="256m")
            # Reserved test DNS names resolve ONLY to this test proxy on
            # the internal Docker network. Nothing is published to the host.
            hosts = ["auth.example.test"] + [resolve_url(entry["attrs"]["external_host"], "example.test").removeprefix("https://")
                for entry in load_blueprint(BLUEPRINT.read_text())["entries"]
                if entry["model"] == "authentik_providers_proxy.proxyprovider"]
            config["callback_hosts"] = hosts
            # Exercise the actual Compose callback rules, not a permissive test-only rule.
            compose = yaml.safe_load((HERE.parent / "docker-compose.yml").read_text())
            labels = dict(label.split("=", 1) for label in compose["services"]["proxy"]["deploy"]["labels"])
            callbacks = {}
            for name in ("authentik-outpost-callback", "authentik-outpost"):
                prefix = f"traefik.http.routers.{name}"
                assert labels[prefix + ".service"] == "authentik-outpost"
                assert prefix + ".middlewares" not in labels
                callbacks[name] = {
                    "rule": labels[prefix + ".rule"].replace("${BASE_DOMAIN}", "example.test"),
                    "priority": int(labels[prefix + ".priority"]), "service": "outpost", "tls": {},
                }
            self.traefik = self.start("traefik", "traefik:v3.6.1", memory="128m", aliases=hosts, command=[
                "--entrypoints.websecure.address=:443", "--providers.file.filename=/tmp/dynamic.yaml",
                "--log.level=WARN", "--accesslog=false",
            ])
            routing = {
                "tls": {"certificates": [{"certFile": "/tmp/rehearsal.crt", "keyFile": "/tmp/rehearsal.key"}]},
                "http": {
                    "routers": {
                        "auth": {"rule": "Host(`auth.example.test`)", "priority": 50, "service": "auth", "tls": {}},
                        **callbacks,
                        "apps": {"rule": "HostRegexp(`^[a-z0-9-]+\\.example\\.test$`)", "priority": 1,
                                 "service": "backend", "middlewares": ["authentik"], "tls": {}},
                    },
                    "middlewares": {"authentik": {"forwardAuth": {
                        "address": "http://proxy:9000/outpost.goauthentik.io/auth/traefik",
                        "trustForwardHeader": True,
                        "authResponseHeaders": ["X-authentik-username", "X-authentik-groups", "X-authentik-uid"],
                    }}},
                    "services": {name: {"loadBalancer": {"servers": [{"url": url}]}} for name, url in {
                        "auth": "http://server:9000", "outpost": "http://proxy:9000", "backend": "http://backend:8080",
                    }.items()},
                },
            }
            put_files(self.traefik, {"/tmp/dynamic.yaml": yaml.safe_dump(routing),
                                     "/tmp/rehearsal.crt": cert, "/tmp/rehearsal.key": key})
            # File provider may start before the files are transferred; restart our container only.
            self.traefik.get_wrapped_container().restart(timeout=5)
            put_files(self.browser, {"/tmp/client-config.json": json.dumps(config), "/tmp/rehearsal.crt": cert,
                                    "/tmp/client_checks.py": (HERE / "fixtures/client_checks.py").read_bytes()})
            self.client("baseline")
            self.client("callbacks")
            # File discovery happens in the worker. It gets the real, unmodified YAML.
            self.execute(self.worker, ["mkdir", "-p", "/blueprints/homelab"], user="0")
            self.execute(self.worker, ["chown", "1000:1000", "/blueprints/homelab"], user="0")
            self.execute(self.worker, ["mkdir", "-p", "/tmp/blueprints"])
            put_files(self.worker, {"/tmp/blueprints/forward-auth-applications.yaml": BLUEPRINT.read_bytes(),
                                   "/tmp/copy-blueprints.sh": (HERE.parent / "copy-blueprints.sh").read_bytes()})
            self.execute(self.worker, ["bash", "/tmp/copy-blueprints.sh", "--apply",
                                       "--destination", "/blueprints/homelab"])
            self.results["blueprint"] = self.manage("verify")
            self.results["cutover"] = self.manage("cutover")
            self.proxy.get_wrapped_container().restart(timeout=5)
            time.sleep(3)
            return self
        except BaseException:
            self.close()
            raise

    def close(self):
        # Persist only summaries/status, not raw logs that can contain OAuth codes/cookies.
        artifacts = HERE / ".artifacts"
        artifacts.mkdir(exist_ok=True)
        status = {}
        for role, container in self.containers.items():
            try:
                wrapped = container.get_wrapped_container()
                wrapped.reload()
                status[role] = {k: wrapped.attrs["State"].get(k) for k in ("Status", "ExitCode", "OOMKilled")}
            except Exception:
                status[role] = {"Status": "unavailable"}
        try:
            self.stack.close()
        finally:
            (artifacts / "latest.json").write_text(json.dumps({
                "run_id": self.run_id, "results": self.results, "container_status_before_cleanup": status,
            }, indent=2) + "\n")

    def __exit__(self, *args):
        self.close()
